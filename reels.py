#!/usr/bin/env python3
"""Reels Extractor: saca la info de reels guardados o compartidos en chats de Instagram.

Flujo:
  1. python reels.py import <carpeta_export | archivo.json | links.txt>
  2. python reels.py fetch [--cookies-from-browser firefox] [--transcribe]
  3. python reels.py report      -> genera report.html + reels.csv

Solo usa la libreria estandar de Python + yt-dlp (+ faster-whisper opcional).
"""
import argparse
import csv
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "reels.db"
URL_RE = re.compile(r"https?://(?:www\.)?instagram\.com/(?:[\w.]+/)?(reels?|p|tv)/([\w-]+)", re.I)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS reels (
            code TEXT PRIMARY KEY, url TEXT, source TEXT, chat TEXT, sender TEXT,
            saved_at TEXT, note TEXT,
            uploader TEXT, caption TEXT, duration REAL, posted TEXT, likes INTEGER,
            hashtags TEXT, transcript TEXT, status TEXT DEFAULT 'pending', error TEXT
        )"""
    )
    cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
    if "category" not in cols:
        con.execute("ALTER TABLE reels ADD COLUMN category TEXT DEFAULT ''")
    return con


# ---------------- Clasificacion por reglas ----------------
# Edita libremente: categoria -> palabras clave (sin acentos, minusculas). Una palabra que
# termina en * es prefijo (ej. "entren*" casa con entrena, entrenamiento, entrenar).
CATEGORIES = {
    "Comida": ["receta*", "recipe*", "cocin*", "cook*", "ingrediente*", "ingredient*", "hornear", "bake",
               "baking", "airfryer", "air fryer", "desayuno", "almuerzo", "cena", "dinner", "breakfast",
               "meal prep", "postre*", "dessert*", "foodie", "restaurant*", "pasta", "pizza", "salsa"],
    "Fitness": ["gym", "gimnasio", "entren*", "workout", "rutina", "routine", "ejercicio*", "exercise*",
                "musculo*", "muscle*", "proteina", "protein", "cardio", "abs", "squat", "sentadilla*",
                "hipertrofia", "fitness", "dieta", "calorias", "calories", "bodybuilding", "running"],
    "Viajes": ["viaj*", "travel*", "turismo", "tourist*", "hotel*", "vuelo*", "flight*", "itinerario",
               "itinerary", "destino*", "playa", "beach", "mochilero", "backpack*", "trip", "wanderlust",
               "airbnb", "visa", "pasaporte", "passport"],
    "Dinero/Negocios": ["dinero", "money", "invert*", "invest*", "negocio*", "business", "emprend*",
                        "entrepreneur*", "ingresos", "income", "ahorr*", "saving*", "crypto*", "bitcoin",
                        "bolsa", "stock*", "side hustle", "marketing", "ventas", "sales", "dropshipping",
                        "freelance*", "pasivo", "passive income", "finanzas", "finance"],
    "Coches": ["coche*", "carro*", "auto", "car", "cars", "motor", "turbo", "drift", "tuning", "jdm",
               "mecanic*", "mechanic*", "supercar*", "f1", "formula 1", "moto", "porsche", "bmw", "ferrari",
               "lamborghini", "mustang", "engine", "horsepower"],
    "Gaming": ["gaming", "gamer", "videojuego*", "video game*", "steam", "playstation", "ps5", "xbox",
               "nintendo", "switch", "fortnite", "minecraft", "roblox", "valorant", "cs2", "indie game*",
               "gameplay", "speedrun*", "twitch", "devlog", "unity", "unreal", "godot"],
    "Diseno/Video": ["diseno", "design*", "dise" + "\u00f1o", "ui", "ux", "figma", "photoshop", "illustrator",
                     "logo*", "tipografia", "typography", "branding", "edicion", "editing", "premiere",
                     "after effects", "capcut", "davinci", "blender", "motion graphics", "filmmaking",
                     "camara", "camera", "lightroom", "fotografia", "photography", "3d", "animacion"],
    "Humor": ["humor", "funny", "meme*", "chiste*", "joke*", "gracioso", "lol", "jaja*", "comedy",
              "comedia", "sketch", "parodia", "relatable", "fail", "prank*", "broma*"],
    "Aprendizaje": ["aprend*", "learn*", "tutorial", "como hacer", "como se hace", "how to", "tips", "consejo*", "truco*",
                    "hack*", "curso*", "course*", "idioma*", "language*", "ingles", "english", "estudi*",
                    "study", "productividad", "productivity", "habit*", "libro*", "book*", "ia ", "ai ",
                    "chatgpt", "claude", "programacion", "coding", "python", "excel"],
}


def _norm(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _compile():
    out = {}
    for cat, words in CATEGORIES.items():
        pats = []
        for w in words:
            w = _norm(w)
            if not w.strip():
                continue
            pre = w.endswith("*")
            w = w.rstrip("*").strip()
            pats.append(r"(?<!\w)" + re.escape(w) + (r"\w*" if pre else r"(?!\w)"))
        out[cat] = re.compile("|".join(pats))
    return out


_CAT_RE = None


def classify(hashtags="", caption="", transcript="", note="", chat=""):
    """Devuelve la categoria con mas puntos. Hashtags valen x3, descripcion x2, resto x1."""
    global _CAT_RE
    if _CAT_RE is None:
        _CAT_RE = _compile()
    parts = [(_norm(hashtags.replace("#", " ")), 3), (_norm(caption), 2),
             (_norm(transcript), 1), (_norm(note), 1), (_norm(chat), 1)]
    best, best_score = "Otros", 0
    for cat, rx in _CAT_RE.items():
        score = sum(len(rx.findall(t)) * wgt for t, wgt in parts if t)
        if score > best_score:
            best, best_score = cat, score
    return best if best_score >= 2 else "Otros"


def cmd_classify(args):
    con = db()
    n = 0
    for r in con.execute("SELECT * FROM reels").fetchall():
        cat = classify(r["hashtags"] or "", r["caption"] or "", r["transcript"] or "",
                       r["note"] or "", r["chat"] or "")
        con.execute("UPDATE reels SET category=? WHERE code=?", (cat, r["code"]))
        n += 1
    con.commit()
    print(f"Clasificados {n} reels.")
    for cat, c in con.execute("SELECT category, COUNT(*) FROM reels GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {cat}: {c}")


def fix_text(s):
    """El export de Instagram guarda UTF-8 como latin-1 (mojibake). Lo arregla."""
    if not isinstance(s, str):
        return s
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def ts_to_str(ts):
    if not ts:
        return ""
    ts = float(ts)
    if ts > 1e11:  # milisegundos
        ts /= 1000
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def canonical(kind, code):
    kind = "reel" if kind.lower() in ("reel", "reels") else kind.lower()
    return f"https://www.instagram.com/{kind}/{code}/"


def walk(node, ctx, out):
    """Recorre el JSON buscando URLs de Instagram y guardando el contexto (chat, remitente, fecha)."""
    if isinstance(node, dict):
        ctx = dict(ctx)
        if "participants" in node and "title" in node:
            ctx["chat"] = fix_text(node["title"])
        if "sender_name" in node:
            ctx["sender"] = fix_text(node["sender_name"])
        if "timestamp_ms" in node:
            ctx["saved_at"] = ts_to_str(node["timestamp_ms"])
        if "timestamp" in node and "saved_at" not in ctx:
            ctx["saved_at"] = ts_to_str(node["timestamp"])
        # Mensajes de chat: un 'share' trae link y texto
        if isinstance(node.get("share"), dict):
            ctx["note"] = fix_text(node["share"].get("share_text") or "")
        for k, v in node.items():
            if k == "participants":
                continue
            walk(v, ctx, out)
    elif isinstance(node, list):
        for v in node:
            walk(v, ctx, out)
    elif isinstance(node, str):
        for m in URL_RE.finditer(node):
            out.append((canonical(m.group(1), m.group(2)), dict(ctx)))


def collect(path, solo_chat=None, chats_seen=None):
    """solo_chat: si se da, los chats que no coincidan (por carpeta o titulo) se descartan sin guardar nada."""
    results = []
    p = Path(path)
    query = _norm(solo_chat).strip() if solo_chat else None
    files = [p] if p.is_file() else sorted(p.rglob("*.json")) + sorted(p.rglob("*.txt"))
    for f in files:
        name = f.as_posix().lower()
        if f.suffix == ".json":
            relevant = "saved" in name or "messages" in name or "inbox" in name or p.is_file()
            if not relevant:
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception as e:
                print(f"  (salto {f.name}: {e})")
                continue
            source = "chat" if ("messages" in name or "inbox" in name) else "guardados"
            if source == "chat" and query:
                title = fix_text(data.get("title", "")) if isinstance(data, dict) else ""
                if chats_seen is not None:
                    chats_seen.add(title or f.parent.name)
                if query not in _norm(title) and query not in _norm(f.parent.name):
                    continue  # chat de otra persona: se ignora por completo
            found = []
            walk(data, {}, found)
            for url, ctx in found:
                ctx["source"] = source
                results.append((url, ctx))
        else:
            for m in URL_RE.finditer(f.read_text(encoding="utf-8", errors="ignore")):
                results.append((canonical(m.group(1), m.group(2)), {"source": "lista"}))
    return results


def cmd_import(args):
    con = db()
    new = 0
    seen = set()
    solo = getattr(args, "solo_chat", None)
    chats_seen = set()
    for url, ctx in collect(args.path, solo, chats_seen):
        code = URL_RE.search(url).group(2)
        if code in seen:
            continue
        seen.add(code)
        cur = con.execute(
            "INSERT OR IGNORE INTO reels (code,url,source,chat,sender,saved_at,note) VALUES (?,?,?,?,?,?,?)",
            (code, url, ctx.get("source", ""), ctx.get("chat", ""), ctx.get("sender", ""),
             ctx.get("saved_at", ""), ctx.get("note", "")),
        )
        new += cur.rowcount
    con.commit()
    total = con.execute("SELECT COUNT(*) FROM reels").fetchone()[0]
    print(f"Enlaces unicos encontrados: {len(seen)} | nuevos: {new} | total en base: {total}")
    if solo:
        matched = [c for c in chats_seen if _norm(solo).strip() in _norm(c)]
        if not matched and chats_seen:
            print(f"AVISO: ningun chat coincide con '{solo}'. Chats encontrados (primeros 15):")
            for c in sorted(chats_seen)[:15]:
                print("   -", c)
        elif not chats_seen:
            print("AVISO: no encontre ningun chat en esa ruta (¿elegiste Mensajes en el export?).")


def yt_dlp_base(args):
    cmd = [sys.executable, "-m", "yt_dlp"] if args.use_module else ["yt-dlp"]
    if args.cookies_from_browser:
        cmd += ["--cookies-from-browser", args.cookies_from_browser]
    if args.cookies:
        cmd += ["--cookies", args.cookies]
    return cmd


def run_cmd(cmd, timeout):
    """subprocess.run con timeout y UTF-8 forzado (Windows usa cp1252 por defecto)."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", f"timeout: yt-dlp tardo mas de {timeout}s")


_whisper = None


def transcribe(url, args):
    global _whisper
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise RuntimeError("Falta faster-whisper: pip install faster-whisper")
    if _whisper is None:
        _whisper = WhisperModel(args.whisper_model, compute_type="int8")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "a.%(ext)s"
        cmd = yt_dlp_base(args) + ["-x", "--audio-format", "mp3", "-o", str(out), "--no-warnings", url]
        r = run_cmd(cmd, timeout=300)
        files = list(Path(tmp).glob("a.*"))
        if r.returncode != 0 or not files:
            raise RuntimeError("no pude bajar el audio: " + r.stderr.strip()[-200:])
        segments, _ = _whisper.transcribe(str(files[0]))
        return " ".join(s.text.strip() for s in segments)


def cmd_fetch(args):
    con = db()
    q = "SELECT * FROM reels WHERE status != 'ok'" if not args.retry_all else "SELECT * FROM reels"
    rows = con.execute(q + (f" LIMIT {args.limit}" if args.limit else "")).fetchall()
    print(f"Procesando {len(rows)} reels...")
    for i, row in enumerate(rows, 1):
        print(f"[{i}/{len(rows)}] {row['url']}", end=" ", flush=True)
        cmd = yt_dlp_base(args) + ["--dump-json", "--skip-download", "--no-warnings", row["url"]]
        r = run_cmd(cmd, timeout=120)
        if r.returncode != 0:
            err = r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "error desconocido"
            con.execute("UPDATE reels SET status='error', error=? WHERE code=?", (err[:300], row["code"]))
            con.commit()
            print("-> ERROR:", err[:100])
            continue
        info = json.loads(r.stdout.splitlines()[0])
        caption = info.get("description") or info.get("title") or ""
        tags = " ".join(sorted(set(re.findall(r"#\w+", caption))))
        transcript = row["transcript"]
        if args.transcribe and not transcript:
            try:
                transcript = transcribe(row["url"], args)
            except Exception as e:
                transcript = ""
                print(f"(sin transcripcion: {e})", end=" ")
        con.execute(
            """UPDATE reels SET uploader=?, caption=?, duration=?, posted=?, likes=?, hashtags=?,
               transcript=?, status='ok', error='', category=? WHERE code=?""",
            (info.get("uploader") or info.get("channel") or "", caption, info.get("duration"),
             info.get("upload_date") or "", info.get("like_count"), tags, transcript,
             classify(tags, caption, transcript or "", row["note"] or "", row["chat"] or ""), row["code"]),
        )
        con.commit()
        print("-> ok")


def cmd_report(args):
    con = db()
    rows = [dict(r) for r in con.execute("SELECT * FROM reels ORDER BY saved_at DESC")]
    cols = ["url", "category", "source", "chat", "sender", "saved_at", "uploader", "caption", "hashtags",
            "duration", "likes", "posted", "transcript", "note", "status"]
    with open(HERE / "reels.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    cards = []
    for r in rows:
        body = r["caption"] or r["note"] or r["error"] or "(sin datos todavia)"
        meta = " · ".join(x for x in [r["category"], r["source"], r["chat"], r["sender"], r["saved_at"], r["uploader"]] if x)
        tr = f"<details><summary>Transcripcion</summary><p>{html.escape(r['transcript'])}</p></details>" if r["transcript"] else ""
        text = " ".join(str(r.get(k) or "") for k in ("caption", "uploader", "transcript", "chat", "note", "hashtags"))
        cards.append(
            f'<div class="card" data-s="{html.escape(text.lower())}" data-src="{html.escape(r["source"] or "")}" data-cat="{html.escape(r["category"] or "")}">'
            f'<a href="{html.escape(r["url"])}" target="_blank">{html.escape(r["url"])}</a>'
            f'<div class="meta">{html.escape(meta)}</div>'
            f'<p>{html.escape(body)}</p><div class="tags">{html.escape(r["hashtags"] or "")}</div>{tr}</div>'
        )
    cat_opts = ''.join(f'<option>{html.escape(c)}</option>' for c in sorted({r['category'] for r in rows if r['category']}))
    page = f"""<!DOCTYPE html><html lang="es"><meta charset="utf-8"><title>Mis reels</title>
<style>body{{font:15px system-ui;max-width:820px;margin:2rem auto;padding:0 1rem;background:#fafafa}}
input,select{{padding:.6rem;font-size:1rem;margin-bottom:1rem}}input{{width:65%}}
.card{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:1rem;margin-bottom:.8rem}}
.meta{{color:#666;font-size:.85rem;margin:.3rem 0}}.tags{{color:#0a58ca;font-size:.85rem}}
p{{white-space:pre-wrap;margin:.4rem 0}}</style>
<h1>Mis reels ({len(rows)})</h1>
<input id="q" placeholder="Buscar en descripcion, transcripcion, chat..." oninput="f()">
<select id="src" onchange="f()"><option value="">Todo</option><option>guardados</option><option>chat</option><option>lista</option></select>
<select id="cat" onchange="f()"><option value="">Todas las categorias</option>{cat_opts}</select>
<div id="c">{''.join(cards)}</div>
<script>function f(){{const q=document.getElementById('q').value.toLowerCase(),s=document.getElementById('src').value,k=document.getElementById('cat').value;
document.querySelectorAll('.card').forEach(c=>c.style.display=(c.dataset.s.includes(q)&&(!s||c.dataset.src===s)&&(!k||c.dataset.cat===k))?'':'none')}}</script></html>"""
    (HERE / "report.html").write_text(page, encoding="utf-8")
    print(f"Listo: {HERE / 'report.html'} y {HERE / 'reels.csv'} ({len(rows)} reels)")


def cmd_doctor(args):
    """Informe de salud: versiones de las herramientas y si todo lo necesario esta listo."""
    import importlib.util
    import shutil
    print(f"Python        : {sys.version.split()[0]}")
    ytd = shutil.which("yt-dlp")
    if ytd:
        v = run_cmd([ytd, "--version"], 20).stdout.strip()
        print(f"yt-dlp        : {v}")
        try:
            y, m, d = (int(x) for x in v.split(".")[:3])
            if (y, m, d) < (2026, 8, 19):
                print("  AVISO: version anterior a 2026.08.19; Instagram cambio y puede fallar. Ejecuta: yt-dlp -U")
        except ValueError:
            print("  (no pude interpretar la version)")
    else:
        print("yt-dlp        : NO ENCONTRADO (pip install yt-dlp)")
    ff = shutil.which("ffmpeg")
    print(f"ffmpeg        : {'ok' if ff else 'NO ENCONTRADO (hace falta para transcribir)'}")
    prof = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox" / "Profiles"
    has_ff = prof.is_dir() and any(prof.iterdir())
    print(f"Perfil Firefox: {'ok' if has_ff else 'no encontrado (recomendado para las cookies de Instagram)'}")
    print(f"faster-whisper: {'ok' if importlib.util.find_spec('faster_whisper') else 'no instalado (solo si usas --transcribe)'}")
    n = db().execute("SELECT COUNT(*) FROM reels").fetchone()[0]
    print(f"Base de datos : {DB_PATH} ({n} reels)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("import", help="leer export de Instagram (carpeta/json) o un .txt con links")
    p.add_argument("path")
    p.add_argument("--solo-chat", metavar="NOMBRE",
                   help="de los chats, importar SOLO el que contenga este texto en su nombre o carpeta "
                        "(ej. tu usuario para el chat contigo mismo). Los guardados se importan igual.")
    p.set_defaults(fn=cmd_import)

    p = sub.add_parser("fetch", help="bajar caption/metadata (y transcribir) de cada reel")
    p.add_argument("--cookies-from-browser", help="firefox (recomendado: en Windows chrome suele fallar), edge... Instagram suele exigir sesion")
    p.add_argument("--cookies", help="archivo cookies.txt")
    p.add_argument("--transcribe", action="store_true", help="transcribir audio con faster-whisper")
    p.add_argument("--whisper-model", default="small")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--retry-all", action="store_true")
    p.add_argument("--use-module", action="store_true", help="llamar yt-dlp como python -m yt_dlp")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("doctor", help="comprobar herramientas instaladas")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("classify", help="(re)clasificar todos los reels con las reglas de CATEGORIES")
    p.set_defaults(fn=cmd_classify)

    p = sub.add_parser("report", help="generar report.html y reels.csv")
    p.set_defaults(fn=cmd_report)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
