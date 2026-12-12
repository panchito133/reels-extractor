"""Modo semiautomatico: prepara un LOTE de reels para que Claude Code escriba sus fichas.

  python reels.py lote [--limit 15] [--category "X"]   -> datos/lote/lote.md
  (en Claude Code, dentro de esta carpeta)  /fichas     -> lee el lote, escribe las fichas y las importa

No usa ninguna API ni clave: las fichas las escribe tu propio Claude Code, con tu suscripcion, y tu ves y
controlas lo que entra (los .jsonl quedan en datos/lote/ antes de importarse).
"""
import re
from datetime import datetime
from pathlib import Path

import i18n
import reels
import reels_media
from i18n import _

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
    en = i18n.get_lang() == "en"
    guide = "FICHAS.md" if en else "FICHAS.es.md"
    actions = "try, read, inspiration, reference, none" if en else ", ".join(reels.ACTIONS)
    proyectos = (_("Proyectos validos: {p} (o vacio). ", p=", ".join(reels.PROJECTS)) if reels.PROJECTS
                 else _("No hay proyectos definidos: deja project vacio. "))
    acciones = _("Acciones validas: {a}.", a=actions)
    if en:
        acciones += " " + _("Tambien se aceptan los valores internos en espanol: {a}.", a=", ".join(reels.ACTIONS))
    lines = [
        _("# Lote de fichas ({n} reels) - {stamp}", n=len(batch), stamp=stamp), "",
        _("Lee `{guide}` (criterios y formato) y haz esto:", guide=guide), "",
        _("Idioma de las fichas: espanol (escribe `what` y `use` en espanol)."), "",
        _("1. Escribe UNA ficha por reel, en JSON de una linea cada una, en `{f}`.", f=fichas_out.as_posix()),
        _("2. Importa: `python reels.py fichas --import \"{f}\"`", f=fichas_out.as_posix()),
        _("3. Al final, mira la seccion *Herramientas sin info* y, si hay, buscalas en la web, escribe "
          "`{f}` (name, url, info) e importa con `python reels.py tools --import \"ruta\"`.", f=tools_out.as_posix()), "",
        proyectos + acciones,
        _("Reutiliza estos nombres de herramientas si coinciden (misma escritura): ") + (", ".join(known[:120]) or _("(ninguna aun)")), "",
    ]
    for r in batch:
        lines += [f"## {r['code']}", _("- categoria: {c} | cuenta: @{u} | origen: {o}", c=r["category"], u=r["uploader"] or "-", o=r["source"] or "-")]
        cap = re.sub(r"\s+", " ", r["caption"] or r["note"] or "").strip()
        if cap:
            lines.append(_("- caption: {t}", t=cap[:MAX_CAPTION]))
        if r["transcript"]:
            lines.append(_("- VOZ (transcripcion automatica, puede tener errores): {t}", t=r["transcript"][:MAX_TRANSCRIPT]))
        elif r["frames_status"] == "ok":
            sheets = sorted((reels_media.frames_dir() / r["code"]).glob("sheet*.jpg"))
            lines.append(_("- SIN VOZ: lee estas laminas de fotogramas con la herramienta de leer imagenes y resume lo que se ve:"))
            lines += [f"  - {s.as_posix()}" for s in sheets]
        lines.append("")
    missing = tools_without_info(con)
    lines += [_("## Herramientas sin info"), ""]
    lines += ([f"- {n}" for n in missing] if missing else [_("(ninguna)")])
    (d / "lote.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"batch": len(batch), "ready": total_ready, "waiting": waiting, "tools_missing": len(missing),
            "file": str(d / "lote.md"), "fichas_out": str(fichas_out)}


def cmd_lote(args):
    con = reels.db()
    try:
        info = build(con, args.limit, args.category)
    finally:
        con.close()
    print(_("Lote preparado: {batch} reels (listos en total: {ready}; esperando audio: {waiting}; herramientas sin info: {tools})",
            batch=info["batch"], ready=info["ready"], waiting=info["waiting"], tools=info["tools_missing"]))
    print(_("Archivo: {f}", f=info["file"]))
    if info["batch"]:
        print(_("Siguiente: abre Claude Code en esta carpeta y escribe  /fichas"))
