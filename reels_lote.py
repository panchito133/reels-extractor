"""Modo semiautomatico: prepara un LOTE de reels para que Claude Code escriba sus fichas.

  python reels.py lote [--limit 15] [--category "X"]   -> datos/lote/lote.md
  (en Claude Code, dentro de esta carpeta)  /fichas     -> lee el lote, escribe las fichas y las importa

No usa ninguna API ni clave: las fichas las escribe tu propio Claude Code, con tu suscripcion, y tu ves y
controlas lo que entra (los .jsonl quedan en datos/lote/ antes de importarse).
"""
import re
from datetime import datetime
from pathlib import Path

import reels
import reels_media

MAX_TRANSCRIPT = 3500
MAX_CAPTION = 700


def lote_dir():
    d = reels.HERE / "datos" / "lote"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tools_without_info(con):
    """Herramientas mencionadas en fichas que aun no tienen enlace e info."""
    have = {r[0] for r in con.execute("SELECT key FROM herramientas WHERE COALESCE(info,'')!='' AND COALESCE(url,'')!=''")}
    names = {}
    for (t,) in con.execute("SELECT tools FROM fichas WHERE tools!=''"):
        for n in t.split(","):
            n = n.strip()
            k = reels.tool_key(n)
            if k and k not in have:
                names.setdefault(k, n)
    return sorted(names.values(), key=str.lower)


def pick(con, limit, category=None):
    """Reels listos para ficha: con transcripcion, fotogramas o caption con contenido. Los anadidos a mano primero."""
    out, waiting = [], 0
    for r in reels.pending_fichas(con, category):
        has_content = bool(r["transcript"]) or r["frames_status"] == "ok" or len(reels._body(r)) >= 60
        if has_content:
            out.append(r)
        else:
            waiting += 1  # caption flojo y aun sin audio: falta bajarlo (tanda / cola)
    out.sort(key=lambda r: (r["source"] != "manual", r["category"], r["saved_at"] or ""))
    return out[:limit], len(out), waiting


def build(con, limit=15, category=None):
    """Escribe datos/lote/lote.md y devuelve un resumen."""
    d = lote_dir()
    batch, total_ready, waiting = pick(con, limit, category)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    fichas_out = d / f"fichas_{stamp}.jsonl"
    tools_out = d / f"tools_{stamp}.jsonl"
    known = sorted({t.strip() for (x,) in con.execute("SELECT tools FROM fichas WHERE tools!=''") for t in x.split(",") if t.strip()}, key=str.lower)
    lines = [
        f"# Lote de fichas ({len(batch)} reels) - {stamp}", "",
        "Lee `FICHAS.md` (criterios y formato) y haz esto:", "",
        f"1. Escribe UNA ficha por reel, en JSON de una linea cada una, en `{fichas_out.as_posix()}`.",
        f"2. Importa: `python reels.py fichas --import \"{fichas_out.as_posix()}\"`",
        "3. Al final, mira la seccion *Herramientas sin info* y, si hay, buscalas en la web, escribe "
        f"`{tools_out.as_posix()}` (name, url, info) e importa con `python reels.py tools --import \"ruta\"`.", "",
        (f"Proyectos validos: {', '.join(reels.PROJECTS)} (o vacio). " if reels.PROJECTS else "No hay proyectos definidos: deja project vacio. ") + f"Acciones validas: {', '.join(reels.ACTIONS)}.",
        "Reutiliza estos nombres de herramientas si coinciden (misma escritura): " + (", ".join(known[:120]) or "(ninguna aun)"), "",
    ]
    for r in batch:
        lines += [f"## {r['code']}", f"- categoria: {r['category']} | cuenta: @{r['uploader'] or '-'} | origen: {r['source'] or '-'}"]
        cap = re.sub(r"\s+", " ", r["caption"] or r["note"] or "").strip()
        if cap:
            lines.append(f"- caption: {cap[:MAX_CAPTION]}")
        if r["transcript"]:
            lines.append(f"- VOZ (transcripcion automatica, puede tener errores): {r['transcript'][:MAX_TRANSCRIPT]}")
        elif r["frames_status"] == "ok":
            sheets = sorted((reels_media.frames_dir() / r["code"]).glob("sheet*.jpg"))
            lines.append("- SIN VOZ: lee estas laminas de fotogramas con la herramienta de leer imagenes y resume lo que se ve:")
            lines += [f"  - {s.as_posix()}" for s in sheets]
        lines.append("")
    missing = tools_without_info(con)
    lines += ["## Herramientas sin info", ""]
    lines += ([f"- {n}" for n in missing] if missing else ["(ninguna)"])
    (d / "lote.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"batch": len(batch), "ready": total_ready, "waiting": waiting, "tools_missing": len(missing),
            "file": str(d / "lote.md"), "fichas_out": str(fichas_out)}


def cmd_lote(args):
    con = reels.db()
    try:
        info = build(con, args.limit, args.category)
    finally:
        con.close()
    print(f"Lote preparado: {info['batch']} reels (listos en total: {info['ready']}; esperando audio: {info['waiting']}; "
          f"herramientas sin info: {info['tools_missing']})")
    print(f"Archivo: {info['file']}")
    if info["batch"]:
        print("Siguiente: abre Claude Code en esta carpeta y escribe  /fichas")
