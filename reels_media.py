"""Audio y transcripcion de los reels, sin iniciar sesion y con frenos.

  python reels.py audio --status                        estado de lo bajado
  python reels.py audio --category "IA y desarrollo" --weak --limit 20 --dry-run
  python reels.py audio --category "IA y desarrollo" --weak --limit 20
  python reels.py transcribe                            transcribe en tu PC (faster-whisper, CPU)
  python reels.py frames --category "IA y desarrollo" --limit 6   reels SIN voz: baja el video y saca fotogramas
  python reels.py frames --pending                      fotogramas bajados que faltan por leer
  python reels.py tanda --category "IA y desarrollo" --limit 6    todo en uno: audio -> transcribir -> fotogramas

Reglas de seguridad (el export no toca Instagram; esto SI lo hace):
  - Sin cookies ni login: no hay cuenta que bloquear. Lo que se arriesga es la IP, y es temporal.
  - Una peticion cada 8-18 s, pausa larga cada 10 reels, tope diario (100 por defecto).
  - Si Instagram pide login / limita / lanza un challenge -> se PARA todo y se explica por que.
  - Reel borrado/privado o foto -> se marca y no se reintenta nunca.
  - Se puede cortar con Ctrl+C y reanudar: lo ya hecho no se repite.
"""
import argparse
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import reels
from i18n import _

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
    if "requested format is not available" in s:
        return "silent"           # el reel no tiene pista de audio: se tratara por fotogramas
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
    codes = getattr(args, "codes", None)
    # los /p/ (publicaciones que no son reels) solo se procesan si se piden por codigo
    kinds = "'reel','p'" if codes is not None else "'reel'"
    rows = con.execute(f"""SELECT * FROM reels WHERE kind IN ({kinds}) AND COALESCE(transcript,'')=''
                          AND COALESCE(audio_status,'') IN ('','transient') AND COALESCE(audio_tries,0) < 3""").fetchall()
    if codes is not None:
        rows = [r for r in rows if r["code"] in codes]
    if args.category:
        rows = [r for r in rows if r["category"] == args.category]
    if args.weak:
        rows = [r for r in rows if is_weak(r)]
    # los que ya fallaron, al final (si un reel concreto no se deja bajar, no frena la cola);
    # despues, los que mas lo necesitan: sin texto > gancho > corto; y los mas recientes
    rows.sort(key=lambda r: ((r["audio_tries"] or 0) > 0, len(body_text(r)), r["saved_at"] or ""))
    return rows[:args.limit] if args.limit else rows


# ---------------- Tope diario: ventana movil de 24 h ----------------
WINDOW_HOURS = 24


def _attempt_times(con):
    """Marcas de tiempo (texto 'YYYY-MM-DD HH:MM:SS') de los intentos de las ultimas 24 h, ordenadas."""
    cutoff = (datetime.now() - timedelta(hours=WINDOW_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    times = []
    for col in ("audio_last", "frames_last", "thumb_last"):
        times += [r[0] for r in con.execute(f"SELECT {col} FROM reels WHERE {col} >= ?", (cutoff,))]
    return sorted(times)


def used_window(con):
    """Intentos de descarga en las ultimas 24 h (ventana movil, no dia natural)."""
    return len(_attempt_times(con))


def seconds_until_room(con, cap):
    """Segundos hasta que la ventana de 24 h vuelva a tener sitio bajo el tope (0 si ya lo hay)."""
    times = _attempt_times(con)
    if len(times) < cap:
        return 0.0
    oldest_blocking = datetime.strptime(times[len(times) - cap], "%Y-%m-%d %H:%M:%S")
    return max(60.0, (oldest_blocking + timedelta(hours=WINDOW_HOURS) - datetime.now()).total_seconds() + 5)



def print_status(con):
    print(_("Audio:"))
    for st, n in con.execute("SELECT COALESCE(NULLIF(audio_status,''),'pendiente'), COUNT(*) FROM reels WHERE kind='reel' GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {_('pendiente') if st == 'pendiente' else st}: {n}")
    print(_("Intentos en las ultimas 24 h: {n}", n=used_window(con)))


def cmd_audio(args):
    con = reels.db()
    if args.status:
        return print_status(con)
    used = used_window(con)
    room = max(0, args.daily_cap - used)
    rows = _candidates(con, args)[:room]
    print(_("{n} reels a bajar (tope diario {cap}, usados en 24 h: {used})", n=len(rows), cap=args.daily_cap, used=used)
          + (_(" [simulacro: no se toca la red]") if args.dry_run else ""))
    if args.dry_run:
        for r in rows:
            print(f"  {r['code']}  {r['category']:<20} @{(r['uploader'] or '-')[:16]:<16} {body_text(r)[:50]!r}")
        return
    out = audio_dir()
    stats = {"ok": 0, "dead": 0, "not_video": 0, "transient": 0}
    consecutive = 0
    blocked = False
    last_blocked = False  # el reel anterior de esta tanda tambien dio "bloqueo"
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
        if status == "silent":
            status = "no_speech"
            stats["no_speech"] = stats.get("no_speech", 0) + 1
            print(_("-> sin pista de audio (pasara a fotogramas) "), end="")
        con.execute("UPDATE reels SET audio_status=?, audio_error=?, audio_tries=COALESCE(audio_tries,0)+1, audio_last=? WHERE code=?",
                    (status if status != "blocked" else "", err, _now(), r["code"]))
        con.commit()
        if status == "blocked" and not last_blocked and ((r["audio_tries"] or 0) > 0 or i < len(rows)):
            # un solo fallo suelto (y no el unico reel nuevo de la tanda): lo mas probable es que ESE reel pida login (privado o restringido),
            # no que Instagram te limite. Se salta; si el siguiente tambien falla, es un bloqueo real y se para.
            last_blocked = True
            stats["skipped"] = stats.get("skipped", 0) + 1
            print(_("-> falla (este reel pide login?): lo salto y pruebo el siguiente"))
        elif status == "blocked":
            blocked = True
            print(_("-> BLOQUEO"))
            print(_("\nINSTAGRAM HA PEDIDO LOGIN O TE LIMITA. Paro aqui para no empeorarlo.\n"
                    "  Detalle: {err}\n"
                    "  Que hacer: no insistas hoy. Espera unas horas (o cambia de red: datos del movil) y vuelve a lanzar\n"
                    "  el mismo comando; lo ya bajado no se repite. No uses tu cuenta ni VPN para saltarlo.", err=err))
            break
        else:
            last_blocked = False
        if status == "blocked":
            pass  # reel saltado (ya contado arriba)
        elif status == "no_speech":
            print(_("-> no_speech"))
        elif status == "ok":
            stats["ok"] += 1
            print(_("-> ok"))
        elif status in ("dead", "not_video"):
            stats[status] += 1
            consecutive = 0 if status == "dead" else consecutive
            print(_("-> {status} (no se reintenta)", status=status))
        else:
            stats["transient"] += 1
            consecutive += 1
            print(_("-> error temporal: {err}", err=err[:80]))
            if consecutive >= 5:
                print(_("5 errores seguidos: aborto. Revisa tu conexion o espera un rato."))
                break
            if consecutive >= 3:
                print(_("3 errores seguidos: pausa de 15 min."))
                SLEEP(15 * 60)
        if i < len(rows):
            if i % args.batch == 0:
                pause = RNG.uniform(args.batch_pause_min, args.batch_pause_max)
                print(_("   (pausa larga de {m:.1f} min)", m=pause / 60))
            else:
                pause = RNG.uniform(args.sleep_min, args.sleep_max)
            SLEEP(pause)
    print(_("Resumen: {stats}", stats=stats))
    return {**stats, "blocked": blocked}


# ---------------- Transcripcion (faster-whisper, en tu PC) ----------------
def load_model(name):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        sys.exit(_("Falta faster-whisper: python -m pip install faster-whisper"))
    return WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=4)


def _decode_audio(path):
    """Audio a 16 kHz mono float32 con ffmpeg (evita depender de `av`, que en Python 3.15 choca con faster-whisper)."""
    import numpy as np
    out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1",
                          "-ar", "16000", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32)


def _has_vad():
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def cmd_transcribe(args, model=None):
    con = reels.db()
    d = audio_dir()
    rows = [r for r in con.execute("SELECT * FROM reels WHERE audio_status='ok' ORDER BY saved_at DESC").fetchall()
            if any(d.glob(f"{r['code']}.*"))
            and (getattr(args, "codes", None) is None or r["code"] in args.codes)]
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        return print(_("No hay audios pendientes de transcribir (usa primero: python reels.py audio ...)."))
    print(_("Transcribiendo {n} audios con el modelo '{model}' en CPU...", n=len(rows), model=args.model))
    model = model or load_model(args.model)
    done = []
    for i, r in enumerate(rows, 1):
        f = next(p for p in sorted(d.glob(f"{r['code']}.*")) if p.suffix not in (".part", ".ytdl"))
        t0 = time.perf_counter()
        segments, info = model.transcribe(_decode_audio(f), beam_size=args.beam, vad_filter=_has_vad())
        text = " ".join(s.text.strip() for s in segments).strip()
        dt = time.perf_counter() - t0
        if len(text) < 15:
            con.execute("UPDATE reels SET audio_status='no_speech' WHERE code=?", (r["code"],))
            print(_("[{i}/{n}] {code} sin voz aprovechable ({dt:.0f}s)", i=i, n=len(rows), code=r["code"], dt=dt))
        else:
            con.execute("UPDATE reels SET transcript=?, transcript_lang=?, audio_status='done' WHERE code=?",
                        (text, getattr(info, "language", "") or "", r["code"]))
            done.append(r["code"])
            print(_("[{i}/{n}] {code} {chars} caracteres, idioma {lang} ({dt:.0f}s)", i=i, n=len(rows), code=r["code"], chars=len(text),
                    lang=getattr(info, "language", "?"), dt=dt))
        con.commit()
        if not args.keep_audio:
            f.unlink(missing_ok=True)
    if done:
        reels.reclassify(con, done)
        print(_("Reclasificados {n} reels con su transcripcion.", n=len(done)))


# ---------------- Fotogramas: reels SIN voz (el contenido esta en el texto en pantalla) ----------------
def frames_dir():
    d = reels.HERE / "datos" / "frames"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_ytdlp_video(url, outtmpl):
    """Video de la calidad MAS BAJA (solo hace falta leer el texto en pantalla), sin cookies."""
    cmd = [sys.executable, "-I", "-m", "yt_dlp", "-f", "worst[ext=mp4]/worst", "--no-playlist", "--no-warnings",
           "--socket-timeout", "20", "--retries", "2", "--extractor-retries", "1", "-o", outtmpl, url]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=200, stdin=subprocess.DEVNULL, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout: yt-dlp tardo mas de 200s")
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 1, "", "yt-dlp no instalado")


def make_sheets(video, outdir, n_frames=12):
    """n fotogramas repartidos por todo el video, en laminas de 3x2 (540 px de ancho cada uno). Devuelve las laminas."""
    import shutil
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ff:
        raise RuntimeError("ffmpeg no encontrado")
    dur = 30.0
    if fp:
        q = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        try:
            dur = float(q.stdout.strip())
        except ValueError:
            pass
    interval = max(1.5, dur / n_frames)
    sheets = -(-n_frames // 6)
    for old in outdir.glob("sheet*.jpg"):
        old.unlink()
    p = subprocess.run([ff, "-loglevel", "error", "-y", "-i", str(video), "-vf", f"fps=1/{interval:.2f},scale=540:-1,tile=3x2",
                        "-frames:v", str(sheets), str(outdir / "sheet%d.jpg")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    out = sorted(outdir.glob("sheet*.jpg"))
    if not out:
        raise RuntimeError((p.stderr or "ffmpeg no genero fotogramas").strip()[-200:])
    return out


def _frame_candidates(con, args):
    codes = getattr(args, "codes", None)
    kinds = "'reel','p'" if codes is not None else "'reel'"   # /p/ solo si se piden por codigo
    rows = con.execute(f"""SELECT * FROM reels WHERE kind IN ({kinds}) AND COALESCE(transcript,'')='' AND audio_status='no_speech'
                          AND COALESCE(frames_status,'') IN ('','transient') AND COALESCE(frames_tries,0) < 3""").fetchall()
    if codes is not None:
        rows = [r for r in rows if r["code"] in codes]
    if args.category:
        rows = [r for r in rows if r["category"] == args.category]
    rows.sort(key=lambda r: (len(body_text(r)), r["saved_at"] or ""))
    return rows[:args.limit] if args.limit else rows


def cmd_frames(args):
    con = reels.db()
    root = frames_dir()
    if args.pending:
        rows = con.execute("SELECT code, category, uploader FROM reels WHERE frames_status='ok' ORDER BY saved_at DESC").fetchall()
        print(_("{n} reels con fotogramas por leer (laminas en {root}):", n=len(rows), root=root))
        for r in rows:
            print(f"  {r['code']}  {r['category']:<20} @{(r['uploader'] or '-')[:16]}  " + " ".join(str(f) for f in sorted((root / r['code']).glob('sheet*.jpg'))))
        return
    used = used_window(con)
    room = max(0, args.daily_cap - used)
    rows = _frame_candidates(con, args)[:room]
    print(_("{n} reels sin voz a bajar como fotogramas (tope diario {cap}, usados en 24 h: {used})", n=len(rows), cap=args.daily_cap, used=used)
          + (_(" [simulacro: no se toca la red]") if args.dry_run else ""))
    if args.dry_run:
        for r in rows:
            print(f"  {r['code']}  {r['category']:<20} @{(r['uploader'] or '-')[:16]:<16} {body_text(r)[:50]!r}")
        return
    stats = {"ok": 0, "dead": 0, "not_video": 0, "transient": 0}
    consecutive = 0
    blocked = False
    for i, r in enumerate(rows, 1):
        print(f"[{i}/{len(rows)}] {r['code']} ", end="", flush=True)
        out = root / r["code"]
        out.mkdir(parents=True, exist_ok=True)
        p = run_ytdlp_video(r["url"], str(out / "v.%(ext)s"))
        vids = [f for f in sorted(out.glob("v.*")) if f.suffix not in (".part", ".ytdl")]
        err = ""
        if p.returncode == 0 and vids:
            try:
                sheets = make_sheets(vids[0], out, args.frames)
                status = "ok"
                consecutive = 0
            except Exception as e:
                status, err = "transient", f"ffmpeg: {e}"[:300]
        else:
            err = ((p.stderr or "").strip().splitlines()[-1:] or ["error desconocido"])[0][:300]
            status = classify_error(p.stderr)
            if status == "silent":
                status = "transient"
        for v in vids:
            v.unlink(missing_ok=True)  # el video no se guarda: solo las laminas
        con.execute("UPDATE reels SET frames_status=?, frames_tries=COALESCE(frames_tries,0)+1, frames_last=? WHERE code=?",
                    (status if status != "blocked" else "", _now(), r["code"]))
        con.commit()
        if status == "blocked":
            blocked = True
            print(_("-> BLOQUEO"))
            print(_("\nINSTAGRAM HA PEDIDO LOGIN O TE LIMITA. Paro aqui para no empeorarlo.\n"
                    "  Detalle: {err}\n"
                    "  Que hacer: no insistas hoy. Espera unas horas (o cambia de red) y vuelve a lanzar el mismo comando.", err=err))
            break
        if status == "ok":
            stats["ok"] += 1
            print(_("-> ok ({n} laminas)", n=len(sheets)))
        elif status in ("dead", "not_video"):
            stats[status] += 1
            print(_("-> {status} (no se reintenta)", status=status))
        else:
            stats["transient"] += 1
            consecutive += 1
            print(_("-> error temporal: {err}", err=err[:80]))
            if consecutive >= 5:
                print(_("5 errores seguidos: aborto. Revisa tu conexion o espera un rato."))
                break
        if i < len(rows):
            if i % args.batch == 0:
                pause = RNG.uniform(args.batch_pause_min, args.batch_pause_max)
                print(_("   (pausa larga de {m:.1f} min)", m=pause / 60))
            else:
                pause = RNG.uniform(args.sleep_min, args.sleep_max)
            SLEEP(pause)
    print(_("Resumen: {stats}", stats=stats))
    if stats["ok"]:
        print(_("Siguiente: leer las laminas (frames --pending) y escribir las fichas."))
    return {**stats, "blocked": blocked}


# ---------------- Miniaturas (galeria de la interfaz) ----------------
def thumbs_dir():
    d = reels.HERE / "datos" / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_ytdlp_thumb(url, outtmpl):
    """Solo la imagen de portada (no baja el video), sin cookies."""
    cmd = [sys.executable, "-I", "-m", "yt_dlp", "--skip-download", "--write-thumbnail", "--no-playlist", "--no-warnings",
           "--socket-timeout", "20", "--retries", "2", "--extractor-retries", "1", "-o", outtmpl, url]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=90, stdin=subprocess.DEVNULL, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout: yt-dlp tardo mas de 90s")
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 1, "", "yt-dlp no instalado")


def shrink_thumb(src, dst, width=360):
    """Deja la portada en un jpg de `width` px de ancho (pesa unos 20-40 KB)."""
    import shutil
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg no encontrado")
    p = subprocess.run([ff, "-loglevel", "error", "-y", "-i", str(src), "-vf", f"scale={width}:-2", "-q:v", "4", str(dst)],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode or not Path(dst).exists():
        raise RuntimeError((p.stderr or "ffmpeg no pudo reducir la imagen").strip()[-200:])


def _thumb_candidates(con, args):
    d = thumbs_dir()
    rows = con.execute("""SELECT * FROM reels WHERE COALESCE(thumb_status,'') IN ('','transient') AND COALESCE(thumb_tries,0) < 3
                          ORDER BY saved_at DESC""").fetchall()
    rows = [r for r in rows if not (d / f"{r['code']}.jpg").exists()]
    if args.category:
        rows = [r for r in rows if r["category"] == args.category]
    return rows[:args.limit] if args.limit else rows


def cmd_thumbs(args):
    con = reels.db()
    root = thumbs_dir()
    used = used_window(con)
    room = max(0, args.daily_cap - used)
    rows = _thumb_candidates(con, args)[:room]
    print(_("{n} miniaturas a bajar (tope diario {cap}, usados en 24 h: {used})", n=len(rows), cap=args.daily_cap, used=used)
          + (_(" [simulacro: no se toca la red]") if args.dry_run else ""))
    if args.dry_run:
        for r in rows:
            print(f"  {r['code']}  {r['category']:<22} @{(r['uploader'] or '-')[:16]}")
        return
    stats = {"ok": 0, "dead": 0, "transient": 0}
    consecutive, blocked = 0, False
    for i, r in enumerate(rows, 1):
        print(f"[{i}/{len(rows)}] {r['code']} ", end="", flush=True)
        tmp = root / "_tmp"
        tmp.mkdir(exist_ok=True)
        for old in tmp.glob("*"):
            old.unlink(missing_ok=True)
        p = run_ytdlp_thumb(r["url"], str(tmp / (r["code"] + ".%(ext)s")))
        imgs = [f for f in sorted(tmp.glob(r["code"] + ".*")) if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
        err = ""
        if imgs:
            try:
                shrink_thumb(imgs[0], root / f"{r['code']}.jpg")
                status = "ok"
                consecutive = 0
            except Exception as e:
                status, err = "transient", f"ffmpeg: {e}"[:300]
        else:
            err = ((p.stderr or "").strip().splitlines()[-1:] or ["sin miniatura"])[0][:300]
            status = classify_error(p.stderr)
            if status in ("silent", "not_video"):
                status = "dead" if status == "not_video" else "transient"
        for old in tmp.glob("*"):
            old.unlink(missing_ok=True)
        con.execute("UPDATE reels SET thumb_status=?, thumb_tries=COALESCE(thumb_tries,0)+1, thumb_last=? WHERE code=?",
                    (status if status != "blocked" else "", _now(), r["code"]))
        con.commit()
        if status == "blocked":
            blocked = True
            print(_("-> BLOQUEO"))
            print(_("\nINSTAGRAM HA PEDIDO LOGIN O TE LIMITA. Paro aqui para no empeorarlo.\n"
                    "  Detalle: {err}\n"
                    "  Que hacer: no insistas hoy. Espera unas horas (o cambia de red) y vuelve a lanzar el mismo comando.", err=err))
            break
        if status == "ok":
            stats["ok"] += 1
            print(_("-> ok"))
        elif status == "dead":
            stats["dead"] += 1
            print(_("-> dead (no se reintenta)"))
        else:
            stats["transient"] += 1
            consecutive += 1
            print(_("-> error temporal: {err}", err=err[:80]))
            if consecutive >= 5:
                print(_("5 errores seguidos: aborto. Revisa tu conexion o espera un rato."))
                break
        if i < len(rows):
            if i % args.batch == 0:
                pause = RNG.uniform(args.batch_pause_min, args.batch_pause_max)
                print(_("   (pausa larga de {m:.1f} min)", m=pause / 60))
            else:
                pause = RNG.uniform(args.sleep_min, args.sleep_max)
            SLEEP(pause)
    try:
        (root / "_tmp").rmdir()
    except OSError:
        pass
    print(_("Resumen: {stats}", stats=stats))
    return {**stats, "blocked": blocked}


def cmd_tanda(args):
    """Una tanda completa, igual para todos: con voz -> transcripcion; sin voz -> fotogramas."""
    if args.status:
        return print_status(reels.db())
    if args.pending:
        return cmd_frames(args)
    print(_("== 1/3 Audio =="))
    cmd_audio(args)
    if args.dry_run:
        return
    print(_("\n== 2/3 Transcripcion =="))
    cmd_transcribe(args)
    print(_("\n== 3/3 Fotogramas (reels sin voz) =="))
    cmd_frames(args)


# ---------------- Modo automatico: tandas hasta terminar, esperando los bloqueos ----------------

def cmd_auto(args):
    """Repite tandas (audio -> transcripcion -> fotogramas) hasta no dejar reels debiles sin contenido.
    Si Instagram bloquea espera `block_wait` horas; si llega al tope diario espera a manana; para con auto.stop."""
    stop_file = reels.HERE / "datos" / "auto.stop"
    stop_file.unlink(missing_ok=True)
    cats = args.categories or ["IA y negocio", "IA y desarrollo", None]
    blocks = 0
    print(_("[auto] inicio {now} | categorias: {cats} | tanda de {limit}", now=_now(), cats=cats, limit=args.limit))
    while not stop_file.exists():
        con = reels.db()
        pending = None
        for cat in cats:
            a = argparse.Namespace(**{**vars(args), "category": cat, "weak": True, "dry_run": False, "status": False, "pending": False})
            if _candidates(con, a) or _frame_candidates(con, a):
                pending = a
                break
        used = used_window(con)
        wait_room = seconds_until_room(con, args.daily_cap)
        con.close()
        if pending is None:
            print(_("[auto] {now} no queda nada debil por bajar. Fin.", now=_now()))
            return
        if used >= args.daily_cap:
            w = wait_room
            print(_("[auto] {now} tope de {cap} intentos en 24 h alcanzado ({used}). Espero {h:.1f} h hasta que se libere sitio.",
                  now=_now(), cap=args.daily_cap, used=used, h=w / 3600))
            SLEEP(w)
            continue
        print(_("[auto] {now} tanda: {cat} (usados en 24 h: {used})", now=_now(), cat=pending.category or _("otras categorias"), used=used))
        res = cmd_audio(pending) or {}
        if not res.get("blocked"):
            cmd_transcribe(pending)
            res = cmd_frames(pending) or {}
        if res.get("blocked"):
            blocks += 1
            if blocks > args.max_blocks:
                print(_("[auto] {now} {blocks} bloqueos seguidos: paro. Vuelve a lanzar `auto` otro dia.", now=_now(), blocks=blocks))
                return
            print(_("[auto] {now} bloqueo {blocks}/{max}: espero {h} h.", now=_now(), blocks=blocks, max=args.max_blocks, h=args.block_wait))
            SLEEP(args.block_wait * 3600)
        else:
            blocks = 0
            SLEEP(RNG.uniform(args.batch_pause_min, args.batch_pause_max))
    print(_("[auto] {now} detenido por auto.stop", now=_now()))
