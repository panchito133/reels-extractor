"""Anadir reels por enlace y procesarlos solos: registrar -> audio -> transcripcion -> (sin voz) fotogramas.

Usado por `python reels.py add URL...` y por la caja "Pegar enlace" de la interfaz (cola en segundo plano).
La ficha (resumen util) NO la genera este modulo: queda en estado "ficha pendiente".
Respeta los mismos frenos que `tanda`: pausas, tope diario y parada si Instagram bloquea.
"""
import json
import re
import sys
import threading
import time
from argparse import Namespace
from datetime import datetime
from pathlib import Path

import reels
import reels_media
from i18n import _

_META_TRIED = set()
DAILY_CAP = 150
BLOCK_WAIT = 2 * 3600  # tras un bloqueo, la cola espera 2 h antes de reintentar


def extract_urls(text):
    """Enlaces de Instagram (reel/p/tv) de un texto, canonicos y sin repetir."""
    out, seen = [], set()
    for m in reels.URL_RE.finditer(text or ""):
        code = m.group(2)
        if code not in seen:
            seen.add(code)
            out.append(reels.canonical(m.group(1), code))
    return out


def add_links(con, text):
    """Registra los enlaces como reels nuevos (source='manual'). Devuelve [{code,url,new}]."""
    res = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    for url in extract_urls(text):
        code, is_new = reels._store(con, url, {"source": "manual", "saved_at": now})
        res.append({"code": code, "url": url, "new": bool(is_new)})
    con.commit()
    return res


def fetch_meta(con, code, url):
    """Caption/cuenta/duracion sin sesion; si falla no pasa nada (el audio dara el contenido)."""
    cmd = [sys.executable, "-I", "-m", "yt_dlp", "--dump-json", "--skip-download", "--no-warnings",
           "--no-playlist", "--socket-timeout", "20", "--retries", "1", url]
    try:
        r = reels.run_cmd(cmd, timeout=90)
        if r.returncode != 0 or not r.stdout.strip():
            return False
        info = json.loads(r.stdout.splitlines()[0])
    except Exception:
        return False
    caption = info.get("description") or info.get("title") or ""
    tags = " ".join(sorted(set(re.findall(r"#\w+", caption))))
    con.execute("""UPDATE reels SET uploader=COALESCE(NULLIF(uploader,''),?), caption=COALESCE(NULLIF(caption,''),?),
                   hashtags=COALESCE(NULLIF(hashtags,''),?), duration=?, posted=?, likes=? WHERE code=?""",
                (info.get("uploader") or info.get("channel") or "", caption, tags, info.get("duration"),
                 info.get("upload_date") or "", info.get("like_count"), code))
    con.commit()
    return True


def state_of(row, has_ficha):
    """Estado legible de un reel dentro del proceso."""
    audio, frames = row["audio_status"] or "", row["frames_status"] or ""
    if has_ficha:
        return "listo"
    if row["transcript"]:
        return "ficha pendiente"
    if audio in ("dead", "not_video"):
        return "no disponible"
    if frames == "ok":
        return "fotogramas listos (ficha pendiente)"
    if frames in ("dead", "not_video"):
        return "sin contenido extraible"
    if audio == "no_speech":
        return "esperando fotogramas" if (row["frames_tries"] or 0) < 3 else "sin contenido extraible"
    if audio == "ok":
        return "esperando transcripcion"
    if (row["audio_tries"] or 0) >= 3:
        return "fallo repetido"
    return "en cola"


def state_label(state):
    """Estado de `state_of` en el idioma activo (los valores internos siguen siendo los de `state_of`)."""
    return {
        "listo": _("listo"),
        "ficha pendiente": _("ficha pendiente"),
        "no disponible": _("no disponible"),
        "fotogramas listos (ficha pendiente)": _("fotogramas listos (ficha pendiente)"),
        "sin contenido extraible": _("sin contenido extraible"),
        "esperando fotogramas": _("esperando fotogramas"),
        "esperando transcripcion": _("esperando transcripcion"),
        "fallo repetido": _("fallo repetido"),
        "en cola": _("en cola"),
    }.get(state, state)


DONE_STATES = ("listo", "ficha pendiente", "fotogramas listos (ficha pendiente)", "no disponible",
               "sin contenido extraible", "fallo repetido")


def used_today(con):
    """Intentos de las ultimas 24 h (ventana movil)."""
    return reels_media.used_window(con)


def make_args(codes, **kw):
    base = dict(codes=set(codes), category=None, weak=False, limit=0, daily_cap=150, dry_run=False,
                status=False, pending=False, batch=10, batch_pause_min=120, batch_pause_max=240,
                sleep_min=8, sleep_max=18, model="base", beam=2, keep_audio=False, frames=12)
    base.update(kw)
    return Namespace(**base)


def process(codes, **kw):
    """Audio -> transcripcion -> fotogramas SOLO para estos codigos. Devuelve {'blocked': bool, ...}."""
    con = reels.db()
    try:
        for code in codes:
            row = con.execute("SELECT url, caption FROM reels WHERE code=?", (code,)).fetchone()
            if row and not row["caption"] and code not in _META_TRIED:
                _META_TRIED.add(code)
                fetch_meta(con, code, row["url"])
        reels.reclassify(con, list(codes))
        con.commit()
    finally:
        con.close()
    args = make_args(codes, **kw)
    res = reels_media.cmd_audio(args) or {}
    if res.get("blocked"):
        return {"blocked": True}
    reels_media.cmd_transcribe(args)
    res = reels_media.cmd_frames(args) or {}
    con = reels.db()
    try:
        reels.reclassify(con, list(codes))
    finally:
        con.close()
    return {"blocked": bool(res.get("blocked"))}


class Worker:
    """Hilo en segundo plano del servidor: toma reels pendientes de origen 'manual' y los procesa de a uno."""

    def __init__(self):
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.thread = None
        self.current = ""
        self.message = _("inactivo")
        self.blocked_until = 0.0

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._run, daemon=True, name="cola-reels")
        self.thread.start()

    def kick(self):
        self.start()
        self.wake.set()

    def pending_codes(self):
        con = reels.db()
        try:
            rows = con.execute("SELECT code, audio_status, audio_tries, frames_status, frames_tries, transcript "
                               "FROM reels WHERE source='manual' ORDER BY saved_at, rowid").fetchall()
            fichas = {r[0] for r in con.execute("SELECT code FROM fichas")}
            return [r["code"] for r in rows if state_of(r, r["code"] in fichas) in ("en cola", "esperando transcripcion", "esperando fotogramas")]
        finally:
            con.close()

    def status(self):
        wait = max(0, int(self.blocked_until - time.time()))
        return {"running": bool(self.thread and self.thread.is_alive()), "current": self.current,
                "message": self.message, "blocked_wait_s": wait}

    def _run(self):
        while True:
            codes = self.pending_codes()
            if not codes:
                self.current, self.message = "", _("inactivo")
                self.wake.wait(timeout=60)
                self.wake.clear()
                continue
            if time.time() < self.blocked_until:
                self.message = _("Instagram limito las descargas: espero antes de reintentar")
                self.wake.wait(timeout=60)
                self.wake.clear()
                continue
            con = reels.db()
            capped = used_today(con) >= DAILY_CAP
            con.close()
            if capped:
                self.message = _("Tope de descargas en 24 h alcanzado: sigo cuando se libere sitio")
                self.wake.wait(timeout=1800)
                self.wake.clear()
                continue
            code = codes[0]
            self.current, self.message = code, _("procesando")
            try:
                res = process([code], batch=1)
            except Exception as e:  # nunca matar el hilo
                self.message = _("error: {e}", e=e)[:200]
                time.sleep(30)
                continue
            try:
                import reels_server
                con = reels.db()
                reels_server.fts_update(con, code)
                con.commit()
                con.close()
            except Exception:
                pass
            if res.get("blocked"):
                self.blocked_until = time.time() + BLOCK_WAIT
                self.message = _("Instagram limito las descargas: reintento en 2 h")
            else:
                time.sleep(reels_media.RNG.uniform(8, 18))  # pausa entre reels, como en las tandas


WORKER = Worker()


def queue_view(con, limit=40):
    """Ultimos reels anadidos a mano con su estado, mas el estado del hilo."""
    fichas = {r[0] for r in con.execute("SELECT code FROM fichas")}
    rows = con.execute("SELECT * FROM reels WHERE source='manual' ORDER BY saved_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
    items = [{"code": r["code"], "url": r["url"], "uploader": r["uploader"] or "", "category": r["category"],
              "caption": (r["caption"] or "")[:100], "state": state_of(r, r["code"] in fichas)} for r in rows]
    return {"worker": WORKER.status(), "items": items}


def cmd_add(args):
    """python reels.py add URL [URL...] [--no-process] : registra y procesa de una vez, en esta consola."""
    text = " ".join(args.links)
    if args.file:
        text += " " + Path(args.file).read_text(encoding="utf-8", errors="ignore")
    con = reels.db()
    added = add_links(con, text)
    con.close()
    if not added:
        return print(_("No encontre ningun enlace de Instagram en lo que pasaste."))
    news = [a["code"] for a in added if a["new"]]
    print(_("{n} enlaces: {new} nuevos, {old} ya estaban.", n=len(added), new=len(news), old=len(added) - len(news)))
    codes = [a["code"] for a in added]
    if args.no_process:
        return print(_("Registrados. Se procesaran con la cola de la interfaz o con `tanda`."))
    res = process(codes, batch=args.batch)
    con = reels.db()
    fichas = {r[0] for r in con.execute("SELECT code FROM fichas")}
    for c in codes:
        r = con.execute("SELECT * FROM reels WHERE code=?", (c,)).fetchone()
        print(f"  {c}  [{r['category']}]  {state_label(state_of(r, c in fichas))}")
    con.close()
    if res.get("blocked"):
        print(_("Instagram limito las descargas: vuelve a lanzar el mismo comando en unas horas."))
