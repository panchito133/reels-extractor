"""Interfaz local de Reels Extractor: servidor HTTP de la libreria estandar, solo en 127.0.0.1.

  python reels.py serve

Sin dependencias. Busqueda con SQLite FTS5 (sin acentos ni mayusculas). Todo queda en tu PC.
"""
import collections
import json
import os
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import i18n
import reels
import reels_lote
import reels_media
import reels_queue
from i18n import _

WEB_DIR = Path(__file__).parent / "web"
WEB = WEB_DIR / "index.html"
STATIC = {"/style.css": ("style.css", "text/css; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8")}
PAGE_MAX = 100
MAX_BODY = 64 * 1024


# ---------------- Busqueda ----------------
def _fts_text(con, code):
    """Todo el texto buscable de un reel en una cadena sin acentos."""
    r = con.execute("SELECT * FROM reels WHERE code=?", (code,)).fetchone()
    if r is None:
        return ""
    extra = [x[0] for x in con.execute("SELECT tag FROM tags WHERE code=?", (code,))]
    for sg in con.execute("SELECT collection, chat FROM sightings WHERE code=?", (code,)):
        extra += [sg["collection"], sg["chat"]]
    fi = con.execute("SELECT what, use, tools, project FROM fichas WHERE code=?", (code,)).fetchone()
    if fi:
        extra += [fi["what"], fi["use"], fi["tools"], fi["project"]]
    parts = [r["code"], r["caption"], r["note"], r["transcript"], r["hashtags"], r["uploader"], r["user_note"], r["category"]] + extra
    return reels._norm(" ".join(p for p in parts if p))


def fts_setup(con):
    con.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS reels_fts USING fts5(
        code UNINDEXED, text, tokenize='unicode61 remove_diacritics 2')""")


def fts_rebuild(con):
    fts_setup(con)
    con.execute("DELETE FROM reels_fts")
    for (code,) in con.execute("SELECT code FROM reels").fetchall():
        con.execute("INSERT INTO reels_fts (code, text) VALUES (?,?)", (code, _fts_text(con, code)))
    con.commit()


def fts_update(con, code):
    fts_setup(con)
    con.execute("DELETE FROM reels_fts WHERE code=?", (code,))
    con.execute("INSERT INTO reels_fts (code, text) VALUES (?,?)", (code, _fts_text(con, code)))


def _match(q):
    words = re.findall(r"\w+", reels._norm(q))
    return " ".join(f'"{w}"*' for w in words)


def _where(p, con):
    """Condiciones y parametros a partir de los filtros de la interfaz."""
    w, args = ["1=1"], []
    if p.get("cat"):
        w.append("r.category=?"); args.append(p["cat"])
    origin = p.get("origin", "")
    if origin.startswith("src:"):
        w.append("EXISTS (SELECT 1 FROM sightings s WHERE s.code=r.code AND s.source=?)"); args.append(origin[4:])
    elif origin.startswith("col:"):
        w.append("EXISTS (SELECT 1 FROM sightings s WHERE s.code=r.code AND s.collection=?)"); args.append(origin[4:])
    elif origin.startswith("chat:"):
        w.append("EXISTS (SELECT 1 FROM sightings s WHERE s.code=r.code AND s.chat=?)"); args.append(origin[5:])
    if p.get("uploader"):
        w.append("r.uploader=?"); args.append(p["uploader"])
    if p.get("tag"):
        w.append("EXISTS (SELECT 1 FROM tags t WHERE t.code=r.code AND t.tag=?)"); args.append(p["tag"])
    if p.get("kind"):
        w.append("r.kind=?"); args.append(p["kind"])
    if p.get("action"):
        w.append("EXISTS (SELECT 1 FROM fichas f WHERE f.code=r.code AND f.action=?)"); args.append(p["action"])
    if p.get("project"):
        w.append("EXISTS (SELECT 1 FROM fichas f WHERE f.code=r.code AND f.project=?)"); args.append(p["project"])
    if p.get("toolstatus"):
        keys = {r[0] for r in con.execute("SELECT key FROM herramientas WHERE status=?", (p["toolstatus"],))}
        codes = [c for c, t in con.execute("SELECT code, tools FROM fichas WHERE tools!=''")
                 if any(reels.tool_key(x) in keys for x in t.split(","))]
        w.append("r.code IN (%s)" % ",".join("?" * len(codes)) if codes else "0")
        args += codes
    view = p.get("view", "all")
    if view == "useful":
        w.append(USEFUL)
    elif view == "todo":
        w.append(TODO)
    elif view == "mine":
        w.append("EXISTS (SELECT 1 FROM fichas f WHERE f.code=r.code AND f.project!='' AND f.action!='nada')")
    if view == "fav":
        w.append("r.favorite=1")
    elif view == "unseen":
        w.append("COALESCE(r.seen,0)=0")
    elif view == "review":
        w.append("COALESCE(r.category_manual,'')='' AND (r.category=? OR r.confidence<0.5)"); args.append(reels.OTHER)
    return " AND ".join(w), args


TODO = "EXISTS (SELECT 1 FROM fichas f WHERE f.code=r.code AND f.action IN ('probar','leer') AND f.value>=1) AND COALESCE(r.todo,'')=''"
USEFUL = "EXISTS (SELECT 1 FROM fichas f WHERE f.code=r.code AND f.action!='nada' AND f.value>=1)"

GROUPS = {"cat": "r.category",
          "project": "COALESCE((SELECT project FROM fichas f WHERE f.code=r.code),'')",
          "action": "COALESCE((SELECT action FROM fichas f WHERE f.code=r.code),'')"}

ORDER = {
    "value": "COALESCE((SELECT value FROM fichas f WHERE f.code=r.code),0) DESC, r.saved_at DESC",
    "saved": "r.saved_at DESC, r.code",
    "conf": "r.confidence ASC, r.saved_at DESC",
    "uploader": "r.uploader COLLATE NOCASE, r.saved_at DESC",
}


def search(con, p):
    """{'total': n, 'items': [...]} segun los filtros p (dict de str)."""
    where, args = _where(p, con)
    q = _match(p.get("q", ""))
    size = max(1, min(int(p.get("size", 40) or 40), PAGE_MAX))
    page = max(0, int(p.get("page", 0) or 0))
    if q:
        base = "FROM reels_fts JOIN reels r ON r.code=reels_fts.code WHERE reels_fts MATCH ? AND " + where
        args = [q] + args
        order = "ORDER BY rank"
    else:
        base = "FROM reels r WHERE " + where
        order = "ORDER BY " + ORDER.get(p.get("sort", "saved"), ORDER["saved"])
    gx = GROUPS.get(p.get("group", ""))
    groups = None
    if gx:
        order = "ORDER BY " + gx + " COLLATE NOCASE, " + order[len("ORDER BY "):]
        groups = {(g or ""): n for g, n in con.execute(f"SELECT {gx}, COUNT(*) {base} GROUP BY 1", args)}
    total = con.execute("SELECT COUNT(*) " + base, args).fetchone()[0]
    rows = con.execute(f"SELECT r.* {base} {order} LIMIT ? OFFSET ?", args + [size, page * size]).fetchall()
    items = [_item(con, r) for r in rows]
    for it in items:
        if gx:
            it["group"] = _group_of(it, p.get("group"))
    out = {"total": total, "items": items}
    if groups is not None:
        out["groups"] = groups
    return out


def _group_of(it, g):
    f = it.get("ficha") or {}
    return {"cat": it["category"], "project": f.get("project", "") or "", "action": f.get("action", "") or ""}.get(g, "")


def _tool(con, name):
    k = reels.tool_key(name)
    h = con.execute("SELECT url, info, status, note FROM herramientas WHERE key=?", (k,)).fetchone()
    return {"name": name, "key": k, "url": h["url"] if h else "", "info": h["info"] if h else "",
            "status": h["status"] if h else "", "note": h["note"] if h else ""}


def update_tool(con, key, body):
    st = body.get("status", None)
    if st is not None and st not in reels.TOOL_STATUS:
        raise BadRequest(_("estado invalido"))
    name = str(body.get("name", ""))[:80]
    con.execute("INSERT OR IGNORE INTO herramientas (key, name) VALUES (?,?)", (key, name or key))
    if st is not None:
        con.execute("UPDATE herramientas SET status=? WHERE key=?", (st, key))
    if "note" in body:
        con.execute("UPDATE herramientas SET note=? WHERE key=?", (str(body["note"])[:500], key))
    if "category" in body:
        if body["category"] and body["category"] not in set(reels.load_categories()) | {reels.OTHER}:
            raise BadRequest(_("categoria invalida"))
        con.execute("UPDATE herramientas SET category_manual=? WHERE key=?", (body["category"], key))
    if "project" in body:
        if body["project"] and body["project"] not in reels.PROJECTS:
            raise BadRequest(_("proyecto invalido"))
        con.execute("UPDATE herramientas SET project_manual=? WHERE key=?", (body["project"], key))
    con.commit()
    h = con.execute("SELECT * FROM herramientas WHERE key=?", (key,)).fetchone()
    return {"key": key, "status": h["status"], "note": h["note"]}


# Plataformas "base": aparecen en decenas de reels y harian ruido; van plegadas al final de cada categoria.
BASE_TOOLS = {reels.tool_key(n) for n in (
    "Claude Code", "Claude", "ChatGPT", "GitHub", "VS Code", "Windows", "Claude skills", "Claude skill",
    "Claude Code skill", "Claude artifacts", "Claude plugins", "CLAUDE.md", "Agent Skills", "GitHub Copilot",
    "Notion Plus", "JetBrains", "NVIDIA", "Autodesk", "Google AI Pro", "TikTok", "Gemini Canvas", "AI Studio")}


def skills(con):
    """Cada herramienta UNA vez, en la categoria donde mas se menciona, con los reels de donde salio."""
    tools = {}
    q = ("SELECT r.code, r.url, r.uploader, r.category, f.what, f.tools, f.project FROM fichas f JOIN reels r ON r.code=f.code "
         "WHERE f.tools!='' ORDER BY r.saved_at DESC")
    for r in con.execute(q):
        seen = set()
        for name in (r["tools"] or "").split(","):
            name = name.strip()
            k = reels.tool_key(name)
            if not k or k in seen:
                continue
            seen.add(k)
            t = tools.setdefault(k, {"name": name, "reels": []})
            t["reels"].append({"code": r["code"], "url": r["url"], "uploader": r["uploader"] or "",
                               "category": r["category"] or reels.OTHER, "project": r["project"] or "",
                               "what": (r["what"] or "")[:160]})
    out = []
    for k, t in tools.items():
        h = con.execute("SELECT name, url, info, status, note, category_manual, project_manual, stars, pushed_at, created_at, repo_state FROM herramientas WHERE key=?", (k,)).fetchone()
        name = h["name"] if h and h["name"] else t["name"]
        info = h["info"] if h else ""
        text = f"{name} {info}"
        # categoria y proyecto PROPIOS de la herramienta (por su nombre e info); si no dicen nada, los de sus reels
        cat = (h["category_manual"] if h else "") or reels.classify(caption=text)
        if cat == reels.OTHER:
            cat = collections.Counter(x["category"] for x in t["reels"]).most_common(1)[0][0]
        proj = (h["project_manual"] if h else "") or reels.project_for(text, cat)
        if not proj:
            votes = collections.Counter(x["project"] for x in t["reels"] if x["project"])
            proj = votes.most_common(1)[0][0] if votes else ""
        out.append({"key": k, "name": name, "url": h["url"] if h else "", "info": info,
                    "status": h["status"] if h else "", "note": h["note"] if h else "",
                    "category": cat, "project": proj, "base": k in BASE_TOOLS,
                    "stars": h["stars"] if h and h["stars"] is not None else -1, "pushed_at": h["pushed_at"] if h else "",
                    "created_at": h["created_at"] if h else "", "repo_state": h["repo_state"] if h else "",
                    "count": len(t["reels"]), "reels": t["reels"]})
    return {"tools": out}


def skills_markdown(con):
    """Skills por proyecto en Markdown, para consultarlas sin levantar el servidor."""
    from datetime import datetime
    ts = [t for t in skills(con)["tools"] if not t["base"] and (t["info"] or t["url"])]
    by = collections.defaultdict(list)
    for t in ts:
        by[t["project"] or "Sin proyecto"].append(t)  # "Sin proyecto" = clave interna, se traduce al mostrar
    out = ["# " + _("Mis skills y herramientas ({fecha})", fecha=f"{datetime.now():%Y-%m-%d}"), "",
           _("{n} herramientas, cada una una vez, ordenadas por menciones en tus reels.", n=len(ts)), ""]
    for proj in sorted(by, key=lambda p: (p == "Sin proyecto", p)):
        out += ["## " + _("{proyecto} ({n})", proyecto=_("Sin proyecto") if proj == "Sin proyecto" else proj, n=len(by[proj])), ""]
        for t in sorted(by[proj], key=lambda t: (-t["count"], t["name"])):
            st = {"sirve": "✅ ", "instalado": "🛠 ", "no_sirve": "🚫 "}.get(t["status"], "")
            tags = []
            if t["stars"] >= 0:
                tags.append(f"★ {t['stars']}")
            if t["pushed_at"]:
                tags.append(_("ultimo commit {fecha}", fecha=t["pushed_at"][:10]))
            tags.append(_("{n} reel", n=t["count"]) if t["count"] == 1 else _("{n} reels", n=t["count"]))
            link = f"[{t['name']}]({t['url']})" if t["url"] else t["name"]
            out.append(f"- {st}**{link}** — {' · '.join(tags)}")
            if t["info"]:
                out.append(f"  {t['info']}")
        out.append("")
    return "\n".join(out)


def reels_md(con):
    return skills_markdown(con)


def _has_thumb(code):
    try:
        return (reels_media.thumbs_dir() / f"{code}.jpg").is_file()
    except Exception:
        return False


def _frames(code):
    """Laminas de fotogramas guardadas de un reel (nombres de archivo), o []."""
    try:
        d = reels_media.frames_dir() / code
        return sorted(f.name for f in d.glob("sheet*.jpg")) if d.is_dir() else []
    except Exception:
        return []


def _item(con, r):
    code = r["code"]
    seen_labels, apar = set(), []
    for sg in con.execute("SELECT source, collection, chat FROM sightings WHERE code=? ORDER BY id", (code,)):
        if sg["collection"]:
            label, kind = sg["collection"], "coleccion"
        elif sg["source"] == "chat":
            label, kind = sg["chat"], "chat"
        else:
            label, kind = _("guardados"), "guardados"
        if label and (kind, label) not in seen_labels:
            seen_labels.add((kind, label))
            apar.append({"kind": kind, "label": label})
    fi = con.execute("SELECT what, use, action, tools, project, value FROM fichas WHERE code=?", (code,)).fetchone()
    ficha = None if fi is None else {
        "what": fi["what"], "use": fi["use"], "action": fi["action"], "project": fi["project"], "value": fi["value"],
        "tools": [_tool(con, t.strip()) for t in (fi["tools"] or "").split(",") if t.strip()]}
    return {
        "ficha": ficha, "code": code, "url": r["url"], "kind": r["kind"], "uploader": r["uploader"] or "",
        "caption": r["caption"] or "", "note": r["note"] or "", "hashtags": r["hashtags"] or "",
        "saved_at": r["saved_at"] or "", "category": r["category"] or reels.OTHER,
        "manual": bool(r["category_manual"]), "confidence": r["confidence"] or 0,
        "favorite": bool(r["favorite"]), "seen": bool(r["seen"]), "user_note": r["user_note"] or "",
        "tags": [x[0] for x in con.execute("SELECT tag FROM tags WHERE code=? ORDER BY tag", (code,))],
        "apariciones": apar, "has_text": bool(r["caption"] or r["note"]),
        "transcript": r["transcript"] or "", "frames": _frames(code), "todo": r["todo"] or "", "thumb": _has_thumb(code),
    }


def _queue_i18n(q):
    """Estado de cada reel y mensaje del hilo en el idioma activo; 'state_key' conserva el valor interno."""
    for it in q["items"]:
        it["state_key"] = it["state"]
        it["state"] = i18n._(it["state"])
    q["worker"]["message"] = i18n._(q["worker"]["message"])
    return q


def related(con, code):
    """Hasta 6 reels parecidos: comparten herramientas con este (mas herramientas en comun = mas arriba)."""
    fi = con.execute("SELECT tools, project FROM fichas WHERE code=?", (code,)).fetchone()
    mine = {reels.tool_key(t.strip()) for t in ((fi["tools"] if fi else "") or "").split(",") if t.strip()}
    mine.discard("")
    mine -= BASE_TOOLS  # Claude Code, GitHub... salen en media coleccion: no sirven para emparejar
    scored = []
    if mine:
        for r in con.execute("SELECT f.code, f.what, f.tools, f.value, f.action, r.category, r.url FROM fichas f JOIN reels r ON r.code=f.code "
                             "WHERE f.code!=? AND f.tools!=''", (code,)):
            common = mine & {reels.tool_key(t.strip()) for t in r["tools"].split(",") if t.strip()}
            if common:
                scored.append((len(common), r["value"], r))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return {"items": [{"code": r["code"], "what": r["what"][:140], "category": r["category"], "value": r["value"],
                       "action": r["action"], "url": r["url"], "shared": n} for n, _v, r in scored[:6]]}


def meta(con):
    n = con.execute("SELECT COUNT(*) FROM reels").fetchone()[0]
    manual = con.execute("SELECT COUNT(*) FROM reels WHERE COALESCE(category_manual,'')!=''").fetchone()[0]
    q = lambda sql: [{"name": a, "count": b} for a, b in con.execute(sql) if a]
    return {
        "total": n, "manual": manual, "nb_min": reels.NB_MIN_LABELS, "nb_ready": manual >= reels.NB_MIN_LABELS,
        "categories": sorted(set(reels.load_categories()) | {reels.OTHER}),
        "category_counts": q("SELECT category, COUNT(*) FROM reels GROUP BY 1 ORDER BY 2 DESC"),
        "collections": q("SELECT collection, COUNT(DISTINCT code) FROM sightings WHERE collection!='' GROUP BY 1 ORDER BY 2 DESC"),
        "chats": q("SELECT chat, COUNT(DISTINCT code) FROM sightings WHERE source='chat' AND chat!='' GROUP BY 1 ORDER BY 2 DESC LIMIT 60"),
        "sources": q("SELECT source, COUNT(DISTINCT code) FROM sightings WHERE source!='' GROUP BY 1 ORDER BY 2 DESC"),
        "tags": q("SELECT tag, COUNT(*) FROM tags GROUP BY 1 ORDER BY 2 DESC LIMIT 80"),
        "review": con.execute("SELECT COUNT(*) FROM reels WHERE COALESCE(category_manual,'')='' AND (category=? OR confidence<0.5)", (reels.OTHER,)).fetchone()[0],
        "useful": con.execute("SELECT COUNT(*) FROM reels r WHERE " + USEFUL).fetchone()[0],
        "todo": con.execute("SELECT COUNT(*) FROM reels r WHERE " + TODO).fetchone()[0],
        "mine": con.execute("SELECT COUNT(*) FROM fichas WHERE project!='' AND action!='nada'").fetchone()[0],
        "projects": q("SELECT project, COUNT(*) FROM fichas WHERE project!='' AND action!='nada' GROUP BY 1 ORDER BY 2 DESC"),
        "project_list": reels.PROJECTS,
        "actions": q("SELECT action, COUNT(*) FROM fichas WHERE action!='' GROUP BY 1 ORDER BY 2 DESC"),
        "favorites": con.execute("SELECT COUNT(*) FROM reels WHERE favorite=1").fetchone()[0],
        "unseen": con.execute("SELECT COUNT(*) FROM reels WHERE COALESCE(seen,0)=0").fetchone()[0],
    }


class BadRequest(Exception):
    pass


def update_reel(con, code, body):
    """Aplica los cambios permitidos de la interfaz a un reel y devuelve el reel actualizado."""
    if con.execute("SELECT 1 FROM reels WHERE code=?", (code,)).fetchone() is None:
        raise BadRequest(_("reel inexistente"))
    if "category" in body:
        cat = body["category"]
        if cat and cat not in set(reels.load_categories()) | {reels.OTHER}:
            raise BadRequest(_("categoria desconocida"))
        con.execute("UPDATE reels SET category_manual=? WHERE code=?", (cat or "", code))
    for k in ("favorite", "seen"):
        if k in body:
            con.execute(f"UPDATE reels SET {k}=? WHERE code=?", (1 if body[k] else 0, code))
    if "user_note" in body:
        con.execute("UPDATE reels SET user_note=? WHERE code=?", (str(body["user_note"])[:2000], code))
    if "tags" in body:
        if not isinstance(body["tags"], list) or len(body["tags"]) > 20:
            raise BadRequest(_("etiquetas invalidas"))
        tags = {re.sub(r"\s+", " ", str(t)).strip().lower()[:40] for t in body["tags"]} - {""}
        con.execute("DELETE FROM tags WHERE code=?", (code,))
        con.executemany("INSERT INTO tags (code, tag) VALUES (?,?)", [(code, t) for t in sorted(tags)])
    if "project" in body:
        if body["project"] and body["project"] not in reels.PROJECTS:
            raise BadRequest(_("proyecto invalido"))
        con.execute("UPDATE fichas SET project=? WHERE code=?", (body["project"], code))
    if "value" in body or "action" in body:
        if con.execute("SELECT 1 FROM fichas WHERE code=?", (code,)).fetchone() is None:
            raise BadRequest(_("este reel no tiene ficha"))
        if "value" in body:
            if body["value"] not in (0, 1, 2, 3):
                raise BadRequest(_("valor invalido"))
            con.execute("UPDATE fichas SET value=? WHERE code=?", (int(body["value"]), code))
        if "action" in body:
            if body["action"] not in reels.ACTIONS:
                raise BadRequest(_("accion invalida"))
            con.execute("UPDATE fichas SET action=? WHERE code=?", (body["action"], code))
    if "todo" in body:
        if body["todo"] not in ("", "hecho", "descartado"):
            raise BadRequest(_("estado invalido"))
        con.execute("UPDATE reels SET todo=? WHERE code=?", (body["todo"], code))
    if "add_tag" in body:
        t = re.sub(r"\s+", " ", str(body["add_tag"])).strip().lower()[:40]
        if t:
            con.execute("INSERT OR IGNORE INTO tags (code, tag) VALUES (?,?)", (code, t))
    if "category" in body:
        reels.reclassify(con, [code])
    fts_update(con, code)
    con.commit()
    return _item(con, con.execute("SELECT * FROM reels WHERE code=?", (code,)).fetchone())


def bulk_update(con, body):
    """Aplica el mismo cambio a varios reels (maximo 500). Devuelve cuantos se cambiaron."""
    codes = body.get("codes")
    ch = body.get("change")
    if not isinstance(codes, list) or not codes or len(codes) > 500 or not isinstance(ch, dict):
        raise BadRequest(_("peticion invalida"))
    allowed = {"category", "project", "todo", "seen", "favorite", "add_tag", "action", "value"}
    if not ch or set(ch) - allowed:
        raise BadRequest(_("cambio no permitido"))
    n = 0
    for code in dict.fromkeys(str(c) for c in codes):
        try:
            update_reel(con, code, ch)
            n += 1
        except BadRequest as e:
            if str(e) not in (_("reel inexistente"), _("este reel no tiene ficha")):
                raise
    return {"changed": n}


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    server_version = "ReelsLocal"

    def log_message(self, *a):  # silencio: no ensuciar la consola
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")  # evita DNS rebinding

    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": _("host no permitido")})
        u = urlparse(self.path)
        try:
            if u.path == "/":
                html = WEB.read_text(encoding="utf-8").replace('<html lang="es">', f'<html lang="{i18n.get_lang()}">', 1)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if u.path in STATIC:
                name, ctype = STATIC[u.path]
                return self._send(200, (WEB_DIR / name).read_bytes(), ctype)
            if u.path == "/api/i18n":
                return self._send(200, {"lang": i18n.get_lang(), "strings": i18n.catalog()})
            m = re.fullmatch(r"/thumbs/([\w-]+)\.jpg", u.path)
            if m:
                f = reels_media.thumbs_dir() / f"{m.group(1)}.jpg"
                if f.is_file():
                    return self._send(200, f.read_bytes(), "image/jpeg")
                return self._send(404, {"error": _("no existe")})
            m = re.fullmatch(r"/api/related/([\w-]+)", u.path)
            if m:
                con = reels.db()
                try:
                    return self._send(200, related(con, m.group(1)))
                finally:
                    con.close()
            m = re.fullmatch(r"/frames/([\w-]+)/(sheet\d+\.jpg)", u.path)
            if m:
                f = reels_media.frames_dir() / m.group(1) / m.group(2)
                if f.is_file():
                    return self._send(200, f.read_bytes(), "image/jpeg")
                return self._send(404, {"error": _("no existe")})
            con = reels.db()
            try:
                if u.path == "/api/meta":
                    return self._send(200, meta(con))
                if u.path == "/api/queue":
                    return self._send(200, _queue_i18n(reels_queue.queue_view(con)))
                if u.path == "/api/skills.md":
                    return self._send(200, reels_md(con).encode("utf-8"), "text/markdown; charset=utf-8")
                if u.path == "/api/skills":
                    return self._send(200, skills(con))
                if u.path == "/api/reels":
                    p = {k: v[0] for k, v in parse_qs(u.query).items()}
                    return self._send(200, search(con, p))
            finally:
                con.close()
        except Exception as e:  # nunca tumbar el servidor por una peticion
            return self._send(500, {"error": str(e)})
        self._send(404, {"error": _("no existe")})

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, {"error": _("host no permitido")})
        origin = self.headers.get("Origin")
        port = self.server.server_address[1]
        if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return self._send(403, {"error": _("origen no permitido")})  # evita CSRF desde otras webs
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._send(415, {"error": _("se espera JSON")})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": _("cuerpo demasiado grande")})
            body = json.loads(self.rfile.read(n) or b"{}")
            u = urlparse(self.path)
            con = reels.db()
            try:
                m = re.fullmatch(r"/api/reel/([\w-]+)", u.path)
                if m:
                    return self._send(200, update_reel(con, m.group(1), body))
                m = re.fullmatch(r"/api/tool/([a-z0-9]{1,80})", u.path)
                if m:
                    return self._send(200, update_tool(con, m.group(1), body))
                if u.path == "/api/bulk":
                    return self._send(200, bulk_update(con, body))
                if u.path == "/api/lang":
                    try:
                        i18n.set_lang(body.get("code", ""))
                    except ValueError:
                        raise BadRequest(_("idioma no soportado"))
                    return self._send(200, {"lang": i18n.get_lang()})
                if u.path == "/api/add":
                    text = body.get("text", "")
                    if not isinstance(text, str) or len(text) > 20000:
                        raise BadRequest(_("texto invalido"))
                    added = reels_queue.add_links(con, text)
                    if not added:
                        raise BadRequest(_("no encontre ningun enlace de Instagram"))
                    for a in added:
                        fts_update(con, a["code"])
                    reels_queue.WORKER.kick()
                    return self._send(200, {"added": added})
                if u.path == "/api/lote":
                    limit = body.get("limit", 15)
                    if not isinstance(limit, int) or not 1 <= limit <= 50:
                        raise BadRequest(_("limite invalido (1-50)"))
                    return self._send(200, reels_lote.build(con, limit))
                if u.path == "/api/reclassify":
                    count, nb = reels.reclassify(con)
                    fts_rebuild(con)
                    return self._send(200, {"reclassified": count, "naive_bayes": nb.ready})
            finally:
                con.close()
        except BadRequest as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            return self._send(500, {"error": str(e)})
        self._send(404, {"error": _("no existe")})


class LocalServer(ThreadingHTTPServer):
    # En Windows, SO_REUSEADDR deja que DOS servidores abran el mismo puerto sin error y el viejo
    # se queda con las peticiones. Sin reuse, el puerto ocupado falla y se prueba el siguiente.
    allow_reuse_address = os.name != "nt"


def make_server(port=8765):
    """Crea el servidor en 127.0.0.1; si el puerto esta ocupado prueba los siguientes."""
    for p in range(port, port + 20):
        try:
            return LocalServer(("127.0.0.1", p), Handler)
        except OSError:
            continue
    raise SystemExit(_("No hay puerto libre entre {a} y {b}.", a=port, b=port + 19))


def serve(port=8765, open_browser=True):
    con = reels.db()
    fts_rebuild(con)
    con.close()
    srv = make_server(port)
    reels_queue.WORKER.kick()  # retoma los reels anadidos a mano que quedaron a medias
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(_("Reels Extractor abierto en {url}  (Ctrl+C para cerrar). Solo accesible desde este PC.", url=url))
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print(_("\nCerrado."))
    finally:
        srv.server_close()
