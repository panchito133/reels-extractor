"""Audio y transcripcion de los reels, sin iniciar sesion y con frenos.

  python reels.py audio --status                        estado de lo bajado
  python reels.py audio --category "IA y programacion" --weak --limit 20 --dry-run
  python reels.py audio --category "IA y programacion" --weak --limit 20
  python reels.py transcribe                            transcribe en tu PC (faster-whisper, CPU)

Reglas de seguridad (el export no toca Instagram; esto SI lo hace):
  - Sin cookies ni login: no hay cuenta que bloquear. Lo que se arriesga es la IP, y es temporal.
  - Una peticion cada 8-18 s, pausa larga cada 10 reels, tope diario (100 por defecto).
  - Si Instagram pide login / limita / lanza un challenge -> se PARA todo y se explica por que.
  - Reel borrado/privado o foto -> se marca y no se reintenta nunca.
  - Se puede cortar con Ctrl+C y reanudar: lo ya hecho no se repite.
"""
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import reels

SLEEP = time.sleep  # inyectable en tests
RNG = random.Random()

LEAD_RE = re.compile(
    r"(comment|comenta|escribe|dm me|send me|manda)\W+[\"“”'‘’]?[\w ]{1,20}[\"“”'‘’]?\W+(and|y|&)?\W*"
    r"(i['’]?ll|i will|te|me)\W*(send|dm|mando|envio|pasar|share)|link in bio|link en bio|follow for more|sigueme|follow me",
    re.I)

DEAD = ("unavailable", "removed", "not found", "404", "private", "does not exist", "no longer available",
        "deleted", "isn't available", "is not available")
NOT_VIDEO = ("no video formats", "there is no video", "no video in this post", "unsupported url")
BLOCKED = ("login required", "requires login", "log in", "rate-limit", "rate limit", "429", "challenge",
           "checkpoint", "please wait", "too many requests", "empty media response", "cookies", "sign in")


def audio_dir():
    d = reels.HERE / "datos" / "audio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def classify_error(stderr):
    """'dead' | 'not_video' | 'blocked' | 'transient' a partir del texto de error de yt-dlp."""
    s = (stderr or "").lower()
    if any(k in s for k in BLOCKED):
        return "blocked"          # se comprueba primero: "login required" tambien suele traer "unavailable"
    if any(k in s for k in NOT_VIDEO):
        return "not_video"
    if any(k in s for k in DEAD):
        return "dead"
    return "transient"


def body_text(row):
    t = (row["caption"] or row["note"] or "")
    return re.sub(r"\s+", " ", re.sub(r"#\w+|@\w+|https?://\S+", " ", t)).strip()


def is_weak(row):
    """Caption sin contenido: vacio, corto o un gancho de 'comenta X y te mando el link'."""
    b = body_text(row)
    return len(b) < 80 or bool(LEAD_RE.search(row["caption"] or row["note"] or ""))


def run_ytdlp(url, outtmpl):
    """Pide SOLO el audio, sin cookies. stdin cerrado: yt-dlp se traga la entrada si no."""
    cmd = [sys.executable, "-I", "-m", "yt_dlp", "-f", "ba[ext=m4a]/ba", "--no-playlist", "--no-warnings",
           "--socket-timeout", "20", "--retries", "2", "--extractor-retries", "1", "-o", outtmpl, url]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=150, stdin=subprocess.DEVNULL, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout: yt-dlp tardo mas de 150s")
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 1, "", "yt-dlp no instalado")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _candidates(con, args):
    rows = con.execute("""SELECT * FROM reels WHERE kind='reel' AND COALESCE(transcript,'')=''
                          AND COALESCE(audio_status,'') IN ('','transient') AND COALESCE(audio_tries,0) < 3""").fetchall()
    if args.category:
        rows = [r for r in rows if r["category"] == args.category]
    if args.weak:
        rows = [r for r in rows if is_weak(r)]
    # primero los que mas lo necesitan: sin texto > gancho > corto; y los mas recientes
    rows.sort(key=lambda r: (len(body_text(r)), r["saved_at"] or ""))
    return rows[:args.limit] if args.limit else rows


def print_status(con):
    print("Audio:")
    for st, n in con.execute("SELECT COALESCE(NULLIF(audio_status,''),'pendiente'), COUNT(*) FROM reels WHERE kind='reel' GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {st}: {n}")
    today = datetime.now().strftime("%Y-%m-%d")
    n = con.execute("SELECT COUNT(*) FROM reels WHERE audio_last LIKE ?", (today + "%",)).fetchone()[0]
    print(f"Intentos hoy: {n}")


def cmd_audio(args):
    con = reels.db()
    if args.status:
        return print_status(con)
    today = datetime.now().strftime("%Y-%m-%d")
    used = con.execute("SELECT COUNT(*) FROM reels WHERE audio_last LIKE ?", (today + "%",)).fetchone()[0]
    room = max(0, args.daily_cap - used)
    rows = _candidates(con, args)[:room]
    print(f"{len(rows)} reels a bajar (tope diario {args.daily_cap}, usados hoy {used})"
          + (" [simulacro: no se toca la red]" if args.dry_run else ""))
    if args.dry_run:
        for r in rows:
            print(f"  {r['code']}  {r['category']:<20} @{(r['uploader'] or '-')[:16]:<16} {body_text(r)[:50]!r}")
        return
    out = audio_dir()
    stats = {"ok": 0, "dead": 0, "not_video": 0, "transient": 0}
    consecutive = 0
    for i, r in enumerate(rows, 1):
        print(f"[{i}/{len(rows)}] {r['code']} ", end="", flush=True)
        p = run_ytdlp(r["url"], str(out / f"{r['code']}.%(ext)s"))
        files = sorted(out.glob(f"{r['code']}.*"))
        files = [f for f in files if f.suffix not in (".part", ".ytdl")]
        if p.returncode == 0 and files:
            status, err = "ok", ""
            consecutive = 0
        else:
            err = (p.stderr or "").strip().splitlines()[-1:] or ["error desconocido"]
            err = err[0][:300]
            status = classify_error(p.stderr)
        con.execute("UPDATE reels SET audio_status=?, audio_error=?, audio_tries=COALESCE(audio_tries,0)+1, audio_last=? WHERE code=?",
                    (status if status != "blocked" else "", err, _now(), r["code"]))
        con.commit()
        if status == "blocked":
            print("-> BLOQUEO")
            print("\nINSTAGRAM HA PEDIDO LOGIN O TE LIMITA. Paro aqui para no empeorarlo.\n"
                  f"  Detalle: {err}\n"
                  "  Que hacer: no insistas hoy. Espera unas horas (o cambia de red: datos del movil) y vuelve a lanzar\n"
                  "  el mismo comando; lo ya bajado no se repite. No uses tu cuenta ni VPN para saltarlo.")
            break
        if status == "ok":
            stats["ok"] += 1
            print("-> ok")
        elif status in ("dead", "not_video"):
            stats[status] += 1
            consecutive = 0 if status == "dead" else consecutive
            print(f"-> {status} (no se reintenta)")
        else:
            stats["transient"] += 1
            consecutive += 1
            print(f"-> error temporal: {err[:80]}")
            if consecutive >= 5:
                print("5 errores seguidos: aborto. Revisa tu conexion o espera un rato.")
                break
            if consecutive >= 3:
                print("3 errores seguidos: pausa de 15 min.")
                SLEEP(15 * 60)
        if i < len(rows):
            if i % args.batch == 0:
                pause = RNG.uniform(args.batch_pause_min, args.batch_pause_max)
                print(f"   (pausa larga de {pause / 60:.1f} min)")
            else:
                pause = RNG.uniform(args.sleep_min, args.sleep_max)
            SLEEP(pause)
    print(f"Resumen: {stats}")


# ---------------- Transcripcion (faster-whisper, en tu PC) ----------------
def load_model(name):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        sys.exit("Falta faster-whisper: python -m pip install faster-whisper")
    return WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=4)


def cmd_transcribe(args, model=None):
    con = reels.db()
    d = audio_dir()
    rows = [r for r in con.execute("SELECT * FROM reels WHERE audio_status='ok' ORDER BY saved_at DESC").fetchall()
            if any(d.glob(f"{r['code']}.*"))]
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        return print("No hay audios pendientes de transcribir (usa primero: python reels.py audio ...).")
    print(f"Transcribiendo {len(rows)} audios con el modelo '{args.model}' en CPU...")
    model = model or load_model(args.model)
    done = []
    for i, r in enumerate(rows, 1):
        f = next(p for p in sorted(d.glob(f"{r['code']}.*")) if p.suffix not in (".part", ".ytdl"))
        t0 = time.perf_counter()
        segments, info = model.transcribe(str(f), beam_size=args.beam, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        dt = time.perf_counter() - t0
        if len(text) < 15:
            con.execute("UPDATE reels SET audio_status='no_speech' WHERE code=?", (r["code"],))
            print(f"[{i}/{len(rows)}] {r['code']} sin voz aprovechable ({dt:.0f}s)")
        else:
            con.execute("UPDATE reels SET transcript=?, transcript_lang=?, audio_status='done' WHERE code=?",
                        (text, getattr(info, "language", "") or "", r["code"]))
            done.append(r["code"])
            print(f"[{i}/{len(rows)}] {r['code']} {len(text)} caracteres, idioma {getattr(info, 'language', '?')} ({dt:.0f}s)")
        con.commit()
        if not args.keep_audio:
            f.unlink(missing_ok=True)
    if done:
        reels.reclassify(con, done)
        print(f"Reclasificados {len(done)} reels con su transcripcion.")
