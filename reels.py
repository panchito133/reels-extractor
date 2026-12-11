#!/usr/bin/env python3
"""Reels Extractor: saca la info de reels guardados o compartidos en chats de Instagram.

Flujo:
  1. python reels.py import <carpeta_export | archivo.json | links.txt>
  2. python reels.py fetch [--cookies-from-browser firefox] [--transcribe]
  3. python reels.py report      -> genera report.html + reels.csv

Solo usa la libreria estandar de Python + yt-dlp (+ faster-whisper opcional).
"""
import argparse
import contextlib
import collections
import math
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
import zipfile
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "reels.db"
URL_RE = re.compile(r"https?://(?:www\.)?instagram\.com/(?:[\w.]+/)?(reels?|p|tv)/([\w-]+)", re.I)


SCHEMA_VERSION = 11


def kind_of(url):
    m = URL_RE.search(url or "")
    if not m:
        return "reel"
    k = m.group(1).lower()
    return "reel" if k in ("reel", "reels") else k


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
    ver = con.execute("PRAGMA user_version").fetchone()[0]
    if ver < 1:  # v1: category, kind y tabla sightings (todos los contextos de un reel)
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        if "category" not in cols:
            con.execute("ALTER TABLE reels ADD COLUMN category TEXT DEFAULT ''")
        if "kind" not in cols:
            con.execute("ALTER TABLE reels ADD COLUMN kind TEXT DEFAULT 'reel'")
        con.execute(
            """CREATE TABLE IF NOT EXISTS sightings (
                id INTEGER PRIMARY KEY, code TEXT NOT NULL, source TEXT DEFAULT '', collection TEXT DEFAULT '',
                chat TEXT DEFAULT '', sender TEXT DEFAULT '', at TEXT DEFAULT '', note TEXT DEFAULT '',
                UNIQUE (code, source, collection, chat, sender, at)
            )"""
        )
        con.execute("CREATE INDEX IF NOT EXISTS idx_sightings_code ON sightings(code)")
        for r in con.execute("SELECT code, url, source, chat, sender, saved_at, note FROM reels").fetchall():
            con.execute("UPDATE reels SET kind=? WHERE code=?", (kind_of(r["url"]), r["code"]))
            con.execute("INSERT OR IGNORE INTO sightings (code,source,chat,sender,at,note) VALUES (?,?,?,?,?,?)",
                        (r["code"], r["source"] or "", r["chat"] or "", r["sender"] or "",
                         r["saved_at"] or "", r["note"] or ""))
        con.execute("PRAGMA user_version=1")
        con.commit()
    if ver < 2:  # v2: categoria automatica vs manual (las correcciones nunca se pisan) y confianza
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        for col, ddl in (("category_auto", "TEXT DEFAULT ''"), ("category_manual", "TEXT DEFAULT ''"),
                         ("confidence", "REAL DEFAULT 0")):
            if col not in cols:
                con.execute(f"ALTER TABLE reels ADD COLUMN {col} {ddl}")
        con.execute("UPDATE reels SET category_auto=COALESCE(category,'') WHERE COALESCE(category_auto,'')=''")
        con.execute("PRAGMA user_version=2")
        con.commit()
    if ver < 3:  # v3: lo que haces en la interfaz: favoritos, visto, nota propia y etiquetas libres
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        for col, ddl in (("favorite", "INTEGER DEFAULT 0"), ("seen", "INTEGER DEFAULT 0"),
                         ("user_note", "TEXT DEFAULT ''")):
            if col not in cols:
                con.execute(f"ALTER TABLE reels ADD COLUMN {col} {ddl}")
        con.execute("CREATE TABLE IF NOT EXISTS tags (code TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY (code, tag))")
        con.execute("PRAGMA user_version=3")
        con.commit()
    if ver < 4:  # v4: audio/transcripcion (estado por reel) y fichas (el resumen util de cada reel)
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        for col, ddl in (("audio_status", "TEXT DEFAULT ''"), ("audio_error", "TEXT DEFAULT ''"),
                         ("audio_tries", "INTEGER DEFAULT 0"), ("audio_last", "TEXT DEFAULT ''"),
                         ("transcript_lang", "TEXT DEFAULT ''")):
            if col not in cols:
                con.execute(f"ALTER TABLE reels ADD COLUMN {col} {ddl}")
        con.execute("""CREATE TABLE IF NOT EXISTS fichas (
            code TEXT PRIMARY KEY, what TEXT DEFAULT '', use TEXT DEFAULT '', action TEXT DEFAULT '',
            tools TEXT DEFAULT '', project TEXT DEFAULT '', value INTEGER DEFAULT 0,
            src TEXT DEFAULT 'caption', made_at TEXT DEFAULT '')""")
        con.commit()
    if ver < 5:  # v5: "IA y programacion" pasa a llamarse "IA y desarrollo" y "Negocios y marketing" pasa a "IA y negocio"
        for col in ("category", "category_manual"):
            con.execute(f"UPDATE reels SET {col}='IA y desarrollo' WHERE {col}='IA y programacion'")
            con.execute(f"UPDATE reels SET {col}='IA y negocio' WHERE {col}='Negocios y marketing'")
    if ver < 6:  # v6: herramientas/skills mencionadas en las fichas, con enlace, info y tu veredicto
        con.execute("""CREATE TABLE IF NOT EXISTS herramientas (
            key TEXT PRIMARY KEY, name TEXT DEFAULT '', url TEXT DEFAULT '', info TEXT DEFAULT '',
            status TEXT DEFAULT '', note TEXT DEFAULT '', updated TEXT DEFAULT '')""")
    if ver < 7:  # v7: categoria y proyecto de cada herramienta, con correccion manual
        cols = [r[1] for r in con.execute("PRAGMA table_info(herramientas)")]
        for col in ("category_manual", "project_manual"):
            if col not in cols:
                con.execute(f"ALTER TABLE herramientas ADD COLUMN {col} TEXT DEFAULT ''")
        con.execute("UPDATE fichas SET project='Roblox' WHERE project='Steam'")  # el juego es uno solo
    if ver < 8:  # v8: vida del repo de cada herramienta (estrellas, ultimo commit) para comparar hype vs valor
        cols = [r[1] for r in con.execute("PRAGMA table_info(herramientas)")]
        for col, ddl in (("stars", "INTEGER DEFAULT -1"), ("pushed_at", "TEXT DEFAULT ''"), ("created_at", "TEXT DEFAULT ''"),
                         ("repo_state", "TEXT DEFAULT ''"), ("repo_checked", "TEXT DEFAULT ''")):
            if col not in cols:
                con.execute(f"ALTER TABLE herramientas ADD COLUMN {col} {ddl}")
    if ver < 9:  # v9: estado de los fotogramas (reels sin voz)
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        for col, ddl in (("frames_status", "TEXT DEFAULT ''"), ("frames_tries", "INTEGER DEFAULT 0"), ("frames_last", "TEXT DEFAULT ''")):
            if col not in cols:
                con.execute(f"ALTER TABLE reels ADD COLUMN {col} {ddl}")
    if ver < 10:  # v10: estado de lo que haces con cada reel (pendiente / hecho / descartado)
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        if "todo" not in cols:
            con.execute("ALTER TABLE reels ADD COLUMN todo TEXT DEFAULT ''")
    if ver < 11:  # v11: miniaturas de los reels (estado de la descarga)
        cols = [r[1] for r in con.execute("PRAGMA table_info(reels)")]
        for col, ddl in (("thumb_status", "TEXT DEFAULT ''"), ("thumb_tries", "INTEGER DEFAULT 0"), ("thumb_last", "TEXT DEFAULT ''")):
            if col not in cols:
                con.execute(f"ALTER TABLE reels ADD COLUMN {col} {ddl}")
    con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    con.commit()
    return con


# ---------------- Clasificacion: reglas + Naive Bayes que aprende de tus correcciones ----------------
# Las categorias viven en categorias.json (junto al programa) si existe; si no, estas. Palabras sin
# acentos y en minusculas; una que termina en * es prefijo ("entren*" casa con entrena, entrenar...).
# Pesos: "palabra^6" = cada aparicion cuenta 6 veces. Roblox y desarrollo de juegos van a IA y desarrollo
# (proyecto de desarrollo propio), no a Gaming: Gaming es solo para jugar.
# Evitadas a proposito las palabras ambiguas (salsa, switch, auto, car, tips, visa, unity...).
DEFAULT_CATEGORIES = {
    "IA y desarrollo": [
        "ai", "ia", "inteligencia artificial", "artificial intelligence", "claude", "chatgpt", "gpt", "gemini",
        "llm*", "openai", "anthropic", "prompt*", "agente*", "agent*", "cursor", "github", "repo", "repos",
        "python", "javascript", "typescript", "coding", "codigo", "programacion", "programming", "developer*",
        "desarrollador*", "open source", "opensource", "api", "automatizacion*", "automation", "no code",
        "nocode", "n8n",
        "roblox*^6", "robux^6", "luau^4", "gamedev*^4", "game dev*^4", "game development^4", "indie dev*^4",
        "indie game*^4", "desarrollo de juegos^4", "desarrollo de videojuegos^4", "devlog^4", "godot^4",
        "unreal engine^4", "unity engine^4", "unity3d^4", "unity^3", "lua^4", "blender*^2", "game design*^3", "vibe coding", "vibecod*", "claudecode", "aicoding", "software", "saas", "mcp", "midjourney",
        "automatiz*", "github"],
    "IA y negocio": [
        "founder*^5", "founder skill^6", "businessidea^4", "idea de negocio^4", "ideas de negocio^4", "idea validation^4", "validar tu idea^4", "sales^3", "fundador*^5", "startup*^4", "solopreneur*^4", "empresa en solitario^4", "one person company^4", "marketing digital^2", "anuncios de meta^4", "meta ads^4", "contenido para redes^2", "content creator*^2", "ventas^4", "sales^3", "sales team^4", "equipo de ventas^4", "seo^4", "marketing^4", "copywriting^4", "outbound^4", "negocio*^3", "business^2", "ads^3", "growth^2", "ceo^2", "monetiz*^1", "make money^3", "side hustle^3", "sidehustle^3",
        "ganar dinero^3", "ingresos^2", "income^2", "revenue^2", "mrr^3", "pitch*^3", "cliente*^2", "client*^2",
        "ugc^3", "faceless^3", "idea de negocio^3", "business idea*^3", "marketing^2", "seo^2",
        "anuncios^2", "outbound^3", "cold email^3", "lead*^2", "ecommerce^2",
        "dropshipping^3", "agency^2", "agencia^2", "producto digital^3", "digital product*^3", "app store^2",
        "product hunt^3", "lanzar tu app^3", "hormozi^3", "steam page*^3", "wishlist*^3",
        "marketing de juegos^4", "game marketing^4", "publisher*^3", "kickstarter^3", "crowdfunding^3",
        "negocio*^2", "emprend*^2", "entrepreneur*^2", "freelanc*^2", "newsletter*^2",
        "youtube automation^3", "creator economy^3", "contenido viral^2",
        "clipping^6", "clipper*^6", "clipear^6", "clipea*^5", "clip farming^6", "clips virales^5", "viral clips^5", "viral clip^5",
        "youtube shorts^5", "viral shorts^5", "faceless shorts^5", "stickman*^3", "ai shorts^4", "yt shorts^5", "shorts de youtube^5", "tiktok shorts^4", "faceless channel*^5", "canal faceless^5",
        "canal de youtube^4", "youtube channel*^4", "youtuber*^3", "reels virales^5", "viral reels^5",
        "crear reels^4", "hacer reels^4", "reels de instagram^3", "instagram reels^3", "crear contenido^3", "create content^3",
        "content creation^4", "creacion de contenido^4", "monetizar tu canal^5", "grow your channel^5", "crecer en youtube^5",
        "crecer en instagram^4", "grow on instagram^4", "algoritmo de youtube^4", "youtube algorithm^4", "editar shorts^4",
        "ai video^3", "video con ia^3", "videos con ia^3", "podcast clips^4", "clip podcast*^4", "repurpos*^4",
        "marca personal", "personal brand", "money", "dinero", "finanzas", "finance", "invert*", "invest*",
        "crypto*", "bitcoin", "seguidores", "followers", "creator*", "creador*", "audience", "audiencia",
        "shopify", "profit*", "ingresos", "make money"],
    "Fe y religion": [
        "jesus", "cristo", "christ*", "cristian*", "catolic*", "catholic*", "dios", "god", "biblia", "bible",
        "oracion*", "orar", "pray*", "rosario", "rosary", "iglesia*", "church*", "santo*", "saint*", "virgen",
        "ortodox*", "orthodox", "fe", "faith", "espiritu*", "spirit*", "gospel", "evangelio*", "teolog*",
        "theolog*", "martir*", "martyr*", "sacramento*", "papa francisco", "vatican*", "biblical", "pastor",
        "mary", "inmaculada", "immaculate", "eucarist*", "eucharist*", "apostol*", "apostle*", "pope", "dogma*"],
    "Comida": [
        "receta*", "recipe*", "rezept*", "cocin*", "cook*", "ingrediente*", "ingredient*", "hornear", "bake",
        "baking", "airfryer", "air fryer", "desayuno", "almuerzo", "dinner", "breakfast", "meal prep",
        "postre*", "dessert*", "foodie", "food", "pasta", "pizza", "tacos", "restaurant*", "kitchen"],
    "Fitness y salud": [
        "gym", "gimnasio", "entren*", "workout", "rutina", "routine", "ejercicio*", "exercise*", "musculo*",
        "muscle*", "proteina", "protein", "cardio", "squat", "sentadilla*", "hipertrofia", "fitness", "dieta",
        "calorias", "calories", "mobility", "movilidad", "stretch*", "estiramiento*", "lesion*", "injur*",
        "dolor", "pain", "postura", "posture", "salud", "health", "nutricion", "nutrition", "bodybuilding",
        "running", "yoga", "pilates", "mma", "martial arts", "artes marciales", "personal trainer", "entrenador*",
        "trainer", "powerlifting", "strength*", "fuerza", "shoulder*", "hombro*", "glute*", "gluteo*", "knee*",
        "rodilla*", "back pain", "boxing", "boxeo", "sparring", "hips", "caderas", "spine"],
    "Bricolaje y manualidades": [
        "woodworking", "carpinteria", "diy", "hazlo tu mismo", "manualidad*", "craft*", "madera", "wood",
        "soldadura", "welding", "3d print*", "impresion 3d", "maker", "restaur*", "reparar", "repair",
        "jardin", "garden*", "homestead*", "bricolaje", "herreria", "taller de"],
    "Gaming": [
        "gaming", "gamer", "videojuego*", "video game*", "steam", "playstation", "ps5", "xbox", "nintendo",
        "fortnite", "minecraft", "valorant", "cs2", "gameplay", "speedrun*", "twitch"],
    "Diseno y video": [
        "diseno", "design*", "figma", "photoshop", "illustrator", "logo*", "tipografia", "typography",
        "branding", "edicion de video", "video editing", "premiere", "after effects", "capcut", "davinci",
        "motion graphics", "filmmaking", "camara", "camera", "lightroom", "fotografia",
        "photography", "animacion", "animation", "ux", "ui design"],
    "Ciencia y mente": [
        "psicolog*", "psychology", "neuro*", "cerebro", "brain", "ciencia", "science", "habit*",
        "procrastin*", "productividad", "productivity", "mindset", "salud mental", "mental health",
        "filosof*", "philosoph*", "fisica", "physics", "matematica*", "math", "universo", "universe",
        "astronom*", "libro*", "book*", "lectura", "reading", "estoic*", "stoic*", "unconscious*", "subconscious*",
        "inconsciente", "subconsciente", "cognitive", "cognitiv*", "mente", "memoria", "memory", "attention span"],
    "Estudios": [
        "estudi*", "study", "studying", "studygram", "studytips", "studyhacks", "student*", "estudiante*",
        "universidad", "university", "college", "exam", "exams", "examen", "examenes", "flashcard*", "anki",
        "active recall", "spaced repetition", "memoriz*", "note taking", "note-taking", "apuntes", "tesis",
        "thesis", "med school", "medstudent*", "mcat", "nclex", "oposicion*", "pomodoro", "homework",
        "beca", "becas", "scholarship*", "curso", "cursos", "course", "courses", "idioma*",
        "language learning", "ingles"],
    "Humor": ["humor", "funny", "meme*", "chiste*", "joke*", "gracioso", "lol", "jaja*", "comedy", "comedia",
              "sketch", "parodia", "relatable", "fail", "prank*", "broma*"],
    "Viajes": ["viaj*", "travel*", "turismo", "tourist*", "hotel*", "vuelo*", "flight*", "itinerario",
               "itinerary", "destino*", "playa", "beach", "mochilero", "backpack*", "wanderlust", "airbnb",
               "pasaporte", "passport"],
    "Coches": ["coche*", "carro", "carros", "cars", "turbo", "drift", "tuning", "jdm", "mecanic*", "mechanic*",
               "supercar*", "f1", "formula 1", "porsche", "bmw", "ferrari", "lamborghini", "mustang",
               "engine", "horsepower"],
}
OTHER = "Otros"
MIN_SCORE = 2          # puntos de reglas para no caer en "Otros"
NB_MIN_LABELS = 20     # etiquetas manuales necesarias para activar Naive Bayes
CATEGORIES = DEFAULT_CATEGORIES  # compatibilidad


def load_categories():
    f = HERE / "categorias.json"
    if f.exists():
        try:
            cats = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(cats, dict) and cats:
                return {str(k): [str(w) for w in v] for k, v in cats.items()}
        except Exception as e:
            print(f"  (categorias.json no se pudo leer: {e}; uso las de fabrica)")
    return DEFAULT_CATEGORIES


def _norm(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _compile(cats=None):
    """categoria -> [(regex, peso)]. 'palabra^6' hace que cada aparicion valga 6 veces (ej: 'roblox*^6')."""
    out = {}
    for cat, words in (cats or load_categories()).items():
        groups = {}
        for w in words:
            w = _norm(w)
            m = re.fullmatch(r"(.*?)\^(\d+)", w)
            weight = int(m.group(2)) if m else 1
            w = m.group(1) if m else w
            if not w.strip():
                continue
            pre = w.endswith("*")
            w = w.rstrip("*").strip()
            groups.setdefault(weight, []).append(r"(?<!\w)" + re.escape(w) + (r"\w*" if pre else r"(?!\w)"))
        if groups:
            out[cat] = [(re.compile("|".join(p)), wt) for wt, p in sorted(groups.items())]
    return out


_CAT_RE = None


def rule_scores(hashtags="", caption="", transcript="", note="", chat="", ficha=""):
    """Puntos por categoria. Hashtags x3, descripcion x2, nota del chat x2 (suele ser la descripcion), resto x1.
    El nombre del chat ya no cuenta: 'Trilogy' o un nombre propio no dicen nada del tema."""
    global _CAT_RE
    if _CAT_RE is None:
        _CAT_RE = _compile()
    parts = [(_norm((hashtags or "").replace("#", " ")), 3), (_norm(caption), 2), (_norm(note), 2),
             (_norm(transcript), 1), (_norm(ficha), 2)]  # la ficha (resumen util del reel) ayuda cuando el caption es un gancho
    scores = {}
    for cat, rxs in _CAT_RE.items():
        sc = sum(len(rx.findall(t)) * w * kw for rx, kw in rxs for t, w in parts if t)
        if sc:
            scores[cat] = sc
    return scores


def classify(hashtags="", caption="", transcript="", note="", chat="", ficha=""):
    """Solo reglas: devuelve la categoria con mas puntos, o 'Otros'."""
    return classify_rules(rule_scores(hashtags, caption, transcript, note, chat, ficha))[0]


ROWS_SQL = ("SELECT r.*, TRIM(COALESCE(f.what,'') || ' ' || COALESCE(f.use,'') || ' ' || COALESCE(f.tools,'')) AS ficha "
            "FROM reels r LEFT JOIN fichas f ON f.code=r.code")


def _ficha(row):
    return row["ficha"] if "ficha" in row.keys() else ""


def classify_rules(scores):
    """(categoria, confianza) a partir de los puntos. Confianza = ventaja de la 1a sobre la 2a."""
    if not scores:
        return OTHER, 0.0
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    best, sc = ranked[0]
    if sc < MIN_SCORE:
        return OTHER, 0.0
    second = ranked[1][1] if len(ranked) > 1 else 0
    return best, round((sc - second) / sc, 2)


STOP = set("""the and for you your with that this are was not but have has from they will can all get how out one its
what about more just like when then than into over only now who why use new our too any been were their them some
very also que los las una uno por con para como del esta este pero mas sus mis muy son hay fue ser era algo todo
todos cuando donde porque sobre entre desde hasta tambien ese esa eso nos les the link bio follow comment send
dms dm""".split())


def features(row):
    """Tokens del reel para Naive Bayes. La cuenta autora pesa x3 (si ya etiquetaste 2 reels de @x, el 3o sale igual)."""
    text = " ".join(str(row[k] or "") for k in ("caption", "note", "transcript", "hashtags")) + " " + (_ficha(row) or "")
    toks = {t for t in re.findall(r"[#@a-z0-9_]{3,}", _norm(text)) if t not in STOP and not t.isdigit()}
    if row["uploader"]:
        toks |= {f"@{_norm(row['uploader'])}#{i}" for i in range(3)}
    return toks


class NaiveBayes:
    """Naive Bayes multinomial con suavizado de Laplace, en Python puro."""

    def __init__(self):
        self.docs = collections.Counter()
        self.counts = collections.defaultdict(collections.Counter)
        self.totals = collections.Counter()
        self.vocab = set()

    def fit(self, samples):
        for feats, cat in samples:
            self.docs[cat] += 1
            for t in feats:
                self.counts[cat][t] += 1
                self.totals[cat] += 1
                self.vocab.add(t)
        return self

    @property
    def ready(self):
        return sum(self.docs.values()) >= NB_MIN_LABELS and len(self.docs) >= 2

    def proba(self, feats):
        n, v = sum(self.docs.values()), max(len(self.vocab), 1)
        logs = {}
        for cat in self.docs:
            lp = math.log(self.docs[cat] / n)
            for t in feats:
                if t in self.vocab:
                    lp += math.log((self.counts[cat][t] + 1) / (self.totals[cat] + v))
            logs[cat] = lp
        m = max(logs.values())
        exp = {c: math.exp(l - m) for c, l in logs.items()}
        z = sum(exp.values())
        return {c: x / z for c, x in exp.items()}


def decide(row, nb=None):
    """(categoria, confianza). Reglas solas, o reglas + Naive Bayes si ya hay etiquetas suficientes."""
    sc = rule_scores(row["hashtags"], row["caption"], row["transcript"], row["note"], row["chat"], _ficha(row))
    if nb is None or not nb.ready:
        return classify_rules(sc)
    p = nb.proba(features(row))
    # El NB solo desempata entre categorias con evidencia de reglas (>= MIN_SCORE): con pocas etiquetas manuales
    # (hoy solo en 4 categorias) arrastraria todo a ellas. Categorias sin etiquetas tienen piso 0.15.
    cand = {c: max(p.get(c, 0), 0.15) * (1 + sc[c]) for c in sc if sc[c] >= MIN_SCORE}
    if not cand:
        return OTHER, 0.0
    comb = cand
    z = sum(comb.values())
    best = max(comb, key=comb.get)
    return best, round(comb[best] / z, 2)


def train_nb(con, exclude=()):
    nb = NaiveBayes()
    nb.fit((features(r), r["category_manual"]) for r in
           con.execute(ROWS_SQL + " WHERE COALESCE(r.category_manual,'')!=''") if r["code"] not in exclude)
    return nb


def reclassify(con, codes=None):
    """Recalcula category_auto/confidence; category = manual si existe, si no la automatica."""
    global _CAT_RE
    _CAT_RE = None  # por si se edito categorias.json
    nb = train_nb(con)
    q = ROWS_SQL + (f" WHERE r.code IN ({','.join('?' * len(codes))})" if codes else "")
    n = 0
    for r in con.execute(q, tuple(codes or ())).fetchall():
        cat, conf = decide(r, nb)
        con.execute("UPDATE reels SET category_auto=?, confidence=?, category=? WHERE code=?",
                    (cat, conf, r["category_manual"] or cat, r["code"]))
        n += 1
    con.commit()
    return n, nb


def cmd_classify(args):
    con = db()
    n, nb = reclassify(con)
    assign_projects(con)
    manual = con.execute("SELECT COUNT(*) FROM reels WHERE COALESCE(category_manual,'')!=''").fetchone()[0]
    modo = "reglas + Naive Bayes" if nb.ready else f"solo reglas (Naive Bayes se activa con {NB_MIN_LABELS} etiquetas manuales)"
    print(f"Clasificados {n} reels con {modo}. Correcciones manuales respetadas: {manual}.")
    for cat, c in con.execute("SELECT category, COUNT(*) FROM reels GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {cat}: {c}")


def _find_code(con, ref):
    m = URL_RE.search(ref)
    code = m.group(2) if m else ref.strip()
    return code if con.execute("SELECT 1 FROM reels WHERE code=?", (code,)).fetchone() else None


def cmd_label(args):
    """label "Categoria" code|url ...   (con --clear: quita la correccion manual)"""
    con = db()
    valid = set(load_categories()) | {OTHER}
    if not args.clear and args.category not in valid:
        sys.exit(f"Categoria desconocida: '{args.category}'. Validas: {', '.join(sorted(valid))}\n"
                 "(las categorias se editan en categorias.json; crea el archivo con: python reels.py categories --init)")
    codes = []
    for ref in args.refs:
        c = _find_code(con, ref)
        print(f"  no encuentro {ref}") if c is None else codes.append(c)
    for c in codes:
        con.execute("UPDATE reels SET category_manual=? WHERE code=?", ("" if args.clear else args.category, c))
    con.commit()
    reclassify(con)
    print(f"{'Quitada la correccion de' if args.clear else 'Etiquetados'} {len(codes)} reels.")


def cmd_review(args):
    """Lista los reels que el clasificador menos sabe: los mejores candidatos a corregir a mano."""
    con = db()
    rows = con.execute("""SELECT * FROM reels WHERE COALESCE(category_manual,'')='' AND
                          (category_auto='Otros' OR confidence < 0.5) ORDER BY confidence ASC, saved_at DESC""").fetchall()
    print(f"{len(rows)} reels dudosos (se muestran {min(args.limit, len(rows))}):")
    for r in rows[:args.limit]:
        txt = (r["caption"] or r["note"] or "").replace("\n", " ")[:70]
        print(f"  {r['code']}  {r['category_auto']:<22} {r['confidence']:.2f}  @{(r['uploader'] or '-')[:16]:<16} {txt}")


def cmd_evaluate(args):
    """Validacion cruzada de 5 grupos sobre tus etiquetas manuales: acierto de reglas vs reglas + NB."""
    con = db()
    rows = con.execute(ROWS_SQL + " WHERE COALESCE(r.category_manual,'')!='' ORDER BY r.code").fetchall()
    if len(rows) < NB_MIN_LABELS:
        sys.exit(f"Hay {len(rows)} etiquetas manuales; hacen falta al menos {NB_MIN_LABELS} (mejor 100). "
                 "Etiqueta con: python reels.py label \"Categoria\" <codigo|url> ...")
    k = 5
    ok_rules = ok_nb = 0
    confusions = collections.Counter()
    for i in range(k):
        test = [r for j, r in enumerate(rows) if j % k == i]
        nb = train_nb(con, exclude={r["code"] for r in test})
        for r in test:
            ok_rules += decide(r, None)[0] == r["category_manual"]
            pred = decide(r, nb)[0]
            ok_nb += pred == r["category_manual"]
            if pred != r["category_manual"]:
                confusions[(r["category_manual"], pred)] += 1
    n = len(rows)
    print(f"{n} reels etiquetados | acierto solo reglas: {ok_rules / n:.0%} | reglas + Naive Bayes: {ok_nb / n:.0%}")
    for (real, pred), c in confusions.most_common(5):
        print(f"  {c}x  real '{real}' -> predicho '{pred}'")


def cmd_categories(args):
    f = HERE / "categorias.json"
    if args.init:
        if f.exists():
            sys.exit(f"{f} ya existe; editalo a mano.")
        f.write_text(json.dumps(DEFAULT_CATEGORIES, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Creado {f}. Editalo y luego ejecuta: python reels.py classify")
        return
    print("Categorias activas" + (" (de categorias.json)" if f.exists() else " (de fabrica)") + ":")
    for cat, words in load_categories().items():
        print(f"  {cat}: {len(words)} palabras")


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
        # Mensajes de chat: un 'share' trae link, texto y (a veces) la cuenta autora
        if isinstance(node.get("share"), dict):
            ctx["note"] = fix_text(node["share"].get("share_text") or "")
            owner = node["share"].get("original_content_owner")
            if owner:
                ctx["uploader"] = fix_text(owner)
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


# ---- Guardados del export nuevo: listas de {label_values:[{label,value,href}, {title,dict}]} ----
def _names(node, label="Name"):
    """Todos los valores con ese label dentro de un nodo (a cualquier profundidad)."""
    out = []
    if isinstance(node, dict):
        if node.get("label") == label and node.get("value"):
            out.append(fix_text(node["value"]))
        for v in node.values():
            out += _names(v, label)
    elif isinstance(node, list):
        for v in node:
            out += _names(v, label)
    return out


def parse_saved_item(lvs):
    """Una entrada de guardado -> (url, datos) usando URL, Caption, Hashtags y Owner."""
    url, d = "", {}
    for lv in lvs:
        if not isinstance(lv, dict):
            continue
        label, title = lv.get("label"), lv.get("title")
        if label == "URL" and not url:
            url = lv.get("href") or lv.get("value") or ""
        elif label == "Caption" and lv.get("value") and "caption" not in d:
            d["caption"] = fix_text(lv["value"])
        elif title == "Hashtags":
            d["hashtags"] = " ".join("#" + n.lstrip("#") for n in _names(lv))
        elif title == "Owner":
            users, names = _names(lv, "Username"), _names(lv, "Name")
            if users:
                d["uploader"] = users[0]
            elif names:
                d["uploader"] = names[0]
    return url, d


def _saved_entries(data):
    """Entradas con label_values de saved_posts (source guardados, sin coleccion)."""
    for e in data:
        if isinstance(e, dict) and isinstance(e.get("label_values"), list):
            url, d = parse_saved_item(e["label_values"])
            if url:
                d["saved_at"] = ts_to_str(e.get("timestamp"))
                yield url, d


def _collection_entries(data):
    for e in data:
        lvs = e.get("label_values") if isinstance(e, dict) else None
        if not isinstance(lvs, list):
            continue
        names = _names([x for x in lvs if x.get("label") == "Name"])
        coll = names[0] if names else ""
        for sec in lvs:
            if isinstance(sec, dict) and sec.get("title") == "Media":
                for item in sec.get("dict") or []:
                    url, d = parse_saved_item(item.get("dict") or [])
                    if url:
                        d["collection"] = coll
                        yield url, d


def doc_kind(f, data):
    """Detecta que es cada JSON por su CONTENIDO, no por el nombre de la carpeta."""
    if isinstance(data, dict) and "participants" in data and "messages" in data:
        return "chat"
    if isinstance(data, dict) and "saved_saved_media" in data:
        return "saved_old"
    if isinstance(data, list) and data and isinstance(data[0], dict) and "label_values" in data[0]:
        has_media = any(isinstance(x, dict) and x.get("title") == "Media" for e in data
                        if isinstance(e, dict) for x in (e.get("label_values") or []))
        has_url = any(isinstance(x, dict) and x.get("label") == "URL" for e in data
                      if isinstance(e, dict) for x in (e.get("label_values") or []))
        if has_media and not has_url:
            return "collections"
        if has_url:
            return "saved"
    if "saved" in f.as_posix().lower():
        return "saved_generic"
    return None


def _json_files(path):
    p = Path(path)
    files = [p] if p.is_file() else sorted(p.rglob("*.json"))
    for f in files:
        if f.suffix.lower() != ".json":
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig"))
        except Exception as e:
            print(f"  (salto {f.name}: {e})")
            continue
        yield f, doc_kind(f, data), data


def _chat_title(f, data):
    return fix_text(data.get("title") or f.parent.name)


def list_chats(path):
    """Devuelve {titulo_del_chat: n_enlaces_a_reels/posts} de los chats del export."""
    chats = {}
    for f, kind, data in _json_files(path):
        if kind != "chat":
            continue
        found = []
        walk(data, {}, found)
        t = _chat_title(f, data)
        chats[t] = chats.get(t, 0) + len({u for u, _ in found})
    return chats


def pick_chat(chats, wanted):
    """Elige un chat por nombre (sin mayusculas ni acentos). Exacto > contiene. None si 0 o varios."""
    w = _norm(wanted).strip()
    exact = [t for t in chats if _norm(t).strip() == w]
    if len(exact) == 1:
        return exact[0]
    cands = exact or [t for t in chats if w in _norm(t)]
    if len(cands) == 1:
        return cands[0]
    if not cands:
        print(f"No encontre ningun chat que coincida con '{wanted}'. Usa --list-chats para ver los nombres.")
    else:
        print(f"'{wanted}' coincide con varios chats; se mas especifico:")
        for t in cands:
            print(f"  - {t} ({chats[t]} enlaces)")
    return None


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links += [v for k, v in attrs if k == "href" and v]


def _html_links(f):
    p = _LinkParser()
    p.feed(f.read_text(encoding="utf-8", errors="ignore"))
    return [(canonical(m.group(1), m.group(2))) for href in p.links for m in [URL_RE.search(href)] if m]


def collect(path, chat=None, with_saved=False):
    """Lee el export y devuelve [(url, ctx)]. Con chat, solo ese chat (y con with_saved, tambien los guardados)."""
    results = []
    p = Path(path)
    for f, kind, data in _json_files(path):
        saved_like = kind in ("saved", "collections", "saved_old", "saved_generic")
        if chat:
            if kind == "chat" and _chat_title(f, data) != chat:
                continue
            if kind != "chat" and not (with_saved and saved_like):
                continue
        if kind is None and not p.is_file():
            continue  # json de otra cosa (likes, perfil, ...): no se toca
        found = []
        if kind == "saved":
            found = [(canonical(m.group(1), m.group(2)), {**d, "source": "guardados"})
                     for url, d in _saved_entries(data) for m in [URL_RE.search(url)] if m]
        elif kind == "collections":
            found = [(canonical(m.group(1), m.group(2)), {**d, "source": "guardados"})
                     for url, d in _collection_entries(data) for m in [URL_RE.search(url)] if m]
        elif kind == "saved_old":
            for e in data["saved_saved_media"]:
                walk(e, {"uploader": fix_text(e.get("title") or ""), "source": "guardados"}, found)
        elif kind == "chat":
            walk(data, {}, found)
            for _, ctx in found:
                ctx["source"] = "chat"
        else:  # generico (archivo suelto o carpeta "saved")
            walk(data, {}, found)
            name = f.as_posix().lower()
            for _, ctx in found:
                ctx["source"] = "chat" if ("messages" in name or "inbox" in name) else "guardados"
        results += found
    if chat:
        return results
    # Exports en HTML y listas .txt (solo si no se filtra por chat)
    for f in sorted(p.rglob("*")) if p.is_dir() else [p]:
        low = f.suffix.lower()
        if low in (".html", ".htm"):
            src = "guardados" if "saved" in f.as_posix().lower() else "chat"
            for url in _html_links(f):
                ctx = {"source": src}
                if src == "chat":
                    ctx["chat"] = f.parent.name
                results.append((url, ctx))
        elif low == ".txt":
            for m in URL_RE.finditer(f.read_text(encoding="utf-8", errors="ignore")):
                results.append((canonical(m.group(1), m.group(2)), {"source": "lista"}))
    return results


@contextlib.contextmanager
def export_dir(path):
    """Si path es un .zip, lo descomprime (solo json/html/txt) en una carpeta temporal."""
    p = Path(path)
    if p.is_file() and p.suffix.lower() == ".zip":
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            with zipfile.ZipFile(p) as z:
                for info in z.infolist():
                    if info.filename.lower().endswith((".json", ".html", ".htm", ".txt")):
                        z.extract(info, tmp)  # extract limpia rutas peligrosas (zip-slip)
            yield Path(tmp)
    else:
        yield p


_FILL = ("uploader", "caption", "hashtags", "note")


def _store(con, url, ctx):
    """Inserta un reel o fusiona lo nuevo con el existente, y anota esta aparicion en sightings."""
    code = URL_RE.search(url).group(2)
    row = con.execute("SELECT * FROM reels WHERE code=?", (code,)).fetchone()
    src = ctx.get("source", "")
    if row is None:
        con.execute(
            """INSERT INTO reels (code,url,kind,source,chat,sender,saved_at,note,uploader,caption,hashtags)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (code, url, kind_of(url), src, ctx.get("chat", ""), ctx.get("sender", ""),
             ctx.get("saved_at", ""), ctx.get("note", ""), ctx.get("uploader", ""),
             ctx.get("caption", ""), ctx.get("hashtags", "")))
        is_new = 1
    else:
        is_new = 0
        upd = {k: ctx[k] for k in _FILL if ctx.get(k) and not row[k]}
        if src == "guardados" and row["source"] != "guardados":  # ser guardado manda sobre ser un chat
            upd.update(source="guardados", saved_at=ctx.get("saved_at", "") or row["saved_at"])
        if upd:
            con.execute(f"UPDATE reels SET {', '.join(k + '=?' for k in upd)} WHERE code=?", (*upd.values(), code))
    con.execute(
        "INSERT OR IGNORE INTO sightings (code,source,collection,chat,sender,at,note) VALUES (?,?,?,?,?,?,?)",
        (code, src, ctx.get("collection", ""), ctx.get("chat", ""), ctx.get("sender", ""),
         ctx.get("saved_at", ""), ctx.get("note", "")))
    return code, is_new


def cmd_import(args):
    with export_dir(args.path) as root:
        chat = None
        if getattr(args, "list_chats", False) or getattr(args, "chat", None):
            chats = list_chats(root)
            if getattr(args, "list_chats", False):
                for t, n in sorted(chats.items(), key=lambda x: -x[1]):
                    print(f"{n:6d}  {t}")
                print(f"({len(chats)} chats)")
                return
            chat = pick_chat(chats, args.chat)
            if chat is None:
                sys.exit(1)
            print(f"Importando solo el chat: {chat}")
        found = collect(root, chat, getattr(args, "with_saved", False))
    if not found:
        print("No encontre ningun enlace de Instagram. Revisa que:\n"
              "  - descomprimiste el export (o pasas el .zip directamente),\n"
              "  - lo pediste en formato JSON o HTML y con 'Guardado' y/o 'Mensajes' marcados.")
        return
    con = db()
    new = 0
    seen = set()
    for url, ctx in found:
        code, is_new = _store(con, url, ctx)
        seen.add(code)
        new += is_new
    con.commit()
    total = con.execute("SELECT COUNT(*) FROM reels").fetchone()[0]
    apar = con.execute("SELECT COUNT(*) FROM sightings").fetchone()[0]
    print(f"Enlaces unicos encontrados: {len(seen)} | nuevos: {new} | total en base: {total} | apariciones: {apar}")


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
    if not getattr(args, "force_old", False):
        sys.exit("El 'fetch' antiguo no tiene pausas ni freno y usa tu sesion de Instagram: no lo uses.\n"
                 "Usa en su lugar:  python reels.py audio --help   y   python reels.py transcribe\n"
                 "(sin sesion, con pausas y freno de emergencia). Para forzar el antiguo: fetch --force-old")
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
               transcript=?, status='ok', error='' WHERE code=?""",
            (info.get("uploader") or info.get("channel") or "", caption, info.get("duration"),
             info.get("upload_date") or "", info.get("like_count"), tags, transcript, row["code"]),
        )
        reclassify(con, [row["code"]])  # respeta category_manual
        print("-> ok")


def cmd_report(args):
    con = db()
    rows = [dict(r) for r in con.execute("SELECT * FROM reels ORDER BY saved_at DESC")]
    ctxs = {}  # code -> colecciones y chats donde aparece, sin repetir
    for sg in con.execute("SELECT code, source, collection, chat FROM sightings ORDER BY id"):
        label = ("coleccion: " + sg["collection"]) if sg["collection"] else (sg["chat"] if sg["source"] == "chat" else sg["source"])
        if label and label not in ctxs.setdefault(sg["code"], []):
            ctxs[sg["code"]].append(label)
    for r in rows:
        r["apariciones"] = " | ".join(ctxs.get(r["code"], []))
    cols = ["url", "kind", "category", "source", "apariciones", "chat", "sender", "saved_at", "uploader", "caption", "hashtags",
            "duration", "likes", "posted", "transcript", "note", "status"]
    with open(HERE / "reels.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    cards = []
    for r in rows:
        body = r["caption"] or r["note"] or r["error"] or "(sin datos todavia)"
        meta = " · ".join(x for x in [r["category"], r["kind"] if r["kind"] != "reel" else "", r["source"], r["apariciones"] or r["chat"], r["sender"], r["saved_at"], r["uploader"]] if x)
        tr = f"<details><summary>Transcripcion</summary><p>{html.escape(r['transcript'])}</p></details>" if r["transcript"] else ""
        text = " ".join(str(r.get(k) or "") for k in ("caption", "uploader", "transcript", "chat", "note", "hashtags", "apariciones"))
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


ACTIONS = ("probar", "leer", "inspiracion", "referencia", "nada")


def _body(r):
    t = r["caption"] or r["note"] or ""
    return re.sub(r"\s+", " ", re.sub(r"#\w+|@\w+|https?://\S+", " ", t)).strip()


TOOL_STATUS = ("", "sirve", "instalado", "no_sirve")


# ---------------- Proyectos del usuario (capa por encima de las categorias) ----------------
PROJECTS = ["Estudios", "Desarrollo web", "Desarrollo software", "Roblox", "YouTube", "Ecommerce"]
PROJECT_WORDS = {
    "Roblox": ["roblox*^6", "robux^6", "luau^5", "gamedev*^4", "game dev*^4", "game development^4", "desarrollo de juegos^4",
               "godot^3", "unreal*^3", "unity*^3", "blender*^6", "modelado 3d^3", "3d model*^3", "rigging^3", "rig^2", "mesh*^2",
               "malla*^2", "animacion 3d^3", "3d animation^3", "juego*^1", "game*^1", "steam^2", "texturas^2", "assets 3d^3",
               "gaussian splatting^3", "lua^3", "polygon*^2", "poligono*^2"],
    "YouTube": ["youtube^3", "shorts^2", "clipping^6", "clipper*^6", "clip*^2", "reels^2", "faceless^4", "viral*^2", "video*^2", "videos cortos^3", "montage^3", "short-form^4", "shortform^4",
                "remotion^4", "hyperframes^4", "capcut^3", "edicion de video^3", "video editing^3", "motion graphics^3", "motion design^3",
                "subtitul*^2", "guion*^2", "script*^1", "canal*^2", "channel*^2", "storyboard*^3", "stickman^3", "sfx^2", "voiceover^2",
                "contenido^1", "content^1", "ugc^3", "creator*^2", "creador*^2", "instagram^1", "tiktok^2"],
    "Desarrollo web": ["web*^2", "website*^3", "pagina web^4", "frontend^4", "front-end^4", "react^3", "next.js^4", "nextjs^4", "tailwind^4",
                       "css^3", "html^3", "vite^3", "landing*^3", "three.js^4", "threejs^4", "webgl^3", "shader*^2", "glsl^3", "ui/ux^3",
                       "interfaz*^2", "figma^3", "scroll*^1", "svg^2", "animaciones web^4", "navegador^1", "shadcn^4", "diseno web^4", "web design^4",
                       "seo^2", "dominio*^2", "hosting^2", "deploy*^1", "despliega*^1"],
    "Desarrollo software": ["github^2", "repo*^2", "python^2", "typescript^2", "javascript^1", "rust^2", "api*^2", "mcp^3", "cli^2",
                            "claude code^3", "agente*^2", "agent*^2", "skill*^1", "plugin*^1", "open source^2", "opensource^2", "codigo^2",
                            "programa*^1", "software^2", "app*^1", "automatiz*^2", "automation^2", "base de datos^2", "database^2", "sql*^2",
                            "docker^3", "terminal^2", "scraping^3", "scraper*^3", "crawler*^3", "llm*^2", "prompt*^1", "framework*^2", "debug*^2",
                            "cursor^2", "vscode^2", "vs code^2", "copilot^2", "ide^1", "backend^3", "servidor*^1", "server*^1", "fastapi^3"],
    "Estudios": ["estudi*^3", "study^3", "universidad^4", "university^4", "college^3", "tesis^4", "thesis^4", "flashcard*^3", "anki^3",
                 "notebooklm^4", "tutor*^3", "paper*^2", "arxiv*^3", "investigacion^2", "research^2", "curso*^2", "course*^2", "aprender^2",
                 "learn*^2", "aprende^2", "fundamentos^3", "como funciona la ia^4", "how ai works^4", "explicad*^1", "examen*^3", "exam*^3",
                 "apuntes^3", "memoriz*^3", "active recall^4", "leer papers^3", "aprendizaje^2", "clase*^1", "lecciones^2"],
}
PROJECT_MIN = 3
PROJECT_CATS = {"IA y desarrollo", "IA y negocio", "Estudios", "Ciencia y mente", "Diseno y video", "Otros"}
_PROJ_RE = None


def project_scores(text):
    global _PROJ_RE
    if _PROJ_RE is None:
        _PROJ_RE = _compile(PROJECT_WORDS)
    t = _norm(text)
    return {p: sum(len(rx.findall(t)) * w for rx, w in rxs) for p, rxs in _PROJ_RE.items()}


def project_for(text, category=""):
    """Proyecto mas probable para un texto, o '' si no hay evidencia suficiente."""
    if category and category not in PROJECT_CATS:  # comida, fe, fitness... no son de ninguno de tus proyectos
        return ""
    sc = {p: v for p, v in project_scores(text).items() if v >= PROJECT_MIN}
    if category == "Estudios":
        sc["Estudios"] = sc.get("Estudios", 0) + 4
    if category == "IA y desarrollo":
        sc["Desarrollo software"] = sc.get("Desarrollo software", 0) + 2
    sc = {p: v for p, v in sc.items() if v >= PROJECT_MIN}
    return max(sc, key=sc.get) if sc else ""


def assign_projects(con):
    """Rellena el proyecto de las fichas que no lo tienen (nunca pisa uno ya puesto). Devuelve cuantas."""
    n = 0
    for r in con.execute("SELECT f.code, f.what, f.use, f.tools, f.action, r.category, r.caption FROM fichas f JOIN reels r ON r.code=f.code "
                         "WHERE f.project='' AND f.action!='nada'").fetchall():
        p = project_for(" ".join(str(r[k] or "") for k in ("what", "use", "tools", "caption")), r["category"])
        if p:
            con.execute("UPDATE fichas SET project=? WHERE code=?", (p, r["code"]))
            n += 1
    con.commit()
    return n


def tool_key(name):
    return re.sub(r"[^a-z0-9]+", "", _norm(name))


def repo_of(url):
    m = re.match(r"https://github\.com/([\w.-]+)/([\w.-]+)", url or "")
    return (m.group(1), m.group(2).removesuffix(".git")) if m else None


def cmd_refresh_repos(con, max_n=60, stale_days=7):
    """Trae estrellas, fecha de creacion y ultimo commit de cada repo de GitHub. Sin token GitHub deja 60
    consultas por hora: se para solo al llegar al limite y la proxima vez sigue con los que faltan."""
    import urllib.request, urllib.error
    rows = con.execute("SELECT key, url, repo_checked FROM herramientas WHERE url LIKE 'https://github.com/%'").fetchall()
    limit = (datetime.now() - timedelta(days=stale_days)).strftime("%Y-%m-%d")
    todo = {}
    for r in rows:
        rp = repo_of(r["url"])
        if rp and (not r["repo_checked"] or r["repo_checked"] < limit):
            todo.setdefault(rp, []).append(r["key"])
    print(f"{len(todo)} repos por consultar (maximo {max_n} en esta pasada)")
    done = 0
    for (owner, repo), keys in list(todo.items())[:max_n]:
        req = urllib.request.Request(f"https://api.github.com/repos/{owner}/{repo}", headers={"User-Agent": "reels-extractor"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                d = json.load(resp)
            state = "archivado" if d.get("archived") else "ok"
            vals = (d.get("stargazers_count", -1), (d.get("pushed_at") or "")[:10], (d.get("created_at") or "")[:10], state)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                print("  limite de GitHub alcanzado; sigue en una hora")
                break
            vals = (-1, "", "", "no_existe" if e.code == 404 else f"error {e.code}")
        except Exception as e:
            print(f"  {owner}/{repo}: {e}")
            continue
        for k in keys:
            con.execute("UPDATE herramientas SET stars=?, pushed_at=?, created_at=?, repo_state=?, repo_checked=? WHERE key=?",
                        (*vals, datetime.now().strftime("%Y-%m-%d"), k))
        con.commit()
        done += 1
    print(f"Repos actualizados: {done}")


def cmd_tools(args):
    """tools --import FILE.jsonl  ({"name","url","info"}: no toca tu veredicto) | tools [--status X]: lista."""
    con = db()
    if getattr(args, "refresh", False):
        return cmd_refresh_repos(con)
    if getattr(args, "export", None):
        import reels_server
        Path(args.export).write_text(reels_server.skills_markdown(con), encoding="utf-8")
        print(f"Skills exportadas a {args.export}")
        return
    if args.import_file:
        ok = 0
        for ln, line in enumerate(open(args.import_file, encoding="utf-8"), 1):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
                url = str(d.get("url", ""))
                if url and not url.startswith("https://"):
                    raise ValueError("url debe empezar por https://")
                k = tool_key(d["name"])
                con.execute("INSERT OR IGNORE INTO herramientas (key,name) VALUES (?,?)", (k, d["name"]))
                con.execute("UPDATE herramientas SET name=?, url=?, info=?, updated=? WHERE key=?",
                            (d["name"], url, str(d.get("info", ""))[:700], datetime.now().strftime("%Y-%m-%d"), k))
                ok += 1
            except Exception as e:
                print(f"  linea {ln}: {e}")
        con.commit()
        print(f"Herramientas importadas: {ok}")
        return
    q = "SELECT * FROM herramientas" + (" WHERE status=?" if args.status else "") + " ORDER BY status, name"
    for r in con.execute(q, (args.status,) if args.status else ()):
        print(f"{r['status'] or '-':10} {r['name']:32} {r['url']}")


def pending_fichas(con, category=None):
    """Reels sin ficha (o con transcripcion nueva). Los vacios o ganchos sin voz se marcan 'nada' solos."""
    import reels_media
    rows = con.execute("""SELECT r.* FROM reels r LEFT JOIN fichas f ON f.code=r.code
                          WHERE f.code IS NULL OR (COALESCE(r.transcript,'')!='' AND f.src!='transcript')""").fetchall()
    pend = []
    for r in rows:
        if not r["transcript"] and (len(_body(r)) < 15 or reels_media.LEAD_RE.search(r["caption"] or r["note"] or "")) and len(_body(r)) < 60:
            con.execute("""INSERT OR REPLACE INTO fichas (code,what,use,action,value,src,made_at) VALUES (?,?,?,?,?,?,?)""",
                        (r["code"], "(sin contenido en el caption: gancho o vacio)", "", "nada", 0, "caption",
                         datetime.now().strftime("%Y-%m-%d %H:%M")))
        else:
            pend.append(r)
    con.commit()
    if category:
        pend = [r for r in pend if r["category"] == category]
    return pend


def cmd_fichas(args):
    """Fichas = el resumen util de cada reel (que es, para que sirve, que hacer, herramientas, proyecto)."""
    import reels_media
    con = db()
    if args.stats:
        for a, n, v in con.execute("SELECT action, COUNT(*), ROUND(AVG(value),1) FROM fichas GROUP BY 1 ORDER BY 2 DESC"):
            print(f"  {a or '(sin accion)'}: {n}  (valor medio {v})")
        print(f"  {con.execute('SELECT COUNT(*) FROM fichas').fetchone()[0]} fichas de {con.execute('SELECT COUNT(*) FROM reels').fetchone()[0]} reels")
        for p, n in con.execute("SELECT project, COUNT(*) FROM fichas WHERE project!='' GROUP BY 1 ORDER BY 2 DESC"):
            print(f"  proyecto {p}: {n}")
        return
    if args.import_file:
        ok = bad = 0
        for ln, line in enumerate(Path(args.import_file).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
                code = d["code"]
                row = con.execute("SELECT transcript FROM reels WHERE code=?", (code,)).fetchone()
                if row is None:
                    raise ValueError("reel inexistente")
                action = d.get("action", "")
                if action not in ACTIONS:
                    raise ValueError(f"accion invalida '{action}'")
                value = int(d.get("value", 0))
                if not 0 <= value <= 3:
                    raise ValueError("value debe ser 0-3")
                tools = d.get("tools", [])
                tools = ", ".join(tools) if isinstance(tools, list) else str(tools)
                con.execute("""INSERT OR REPLACE INTO fichas (code,what,use,action,tools,project,value,src,made_at)
                               VALUES (?,?,?,?,?,?,?,?,?)""",
                            (code, str(d.get("what", ""))[:900], str(d.get("use", ""))[:400], action, tools[:200],
                             str(d.get("project", ""))[:30], value, "transcript" if row["transcript"] else "caption",
                             datetime.now().strftime("%Y-%m-%d %H:%M")))
                if con.execute("SELECT 1 FROM reels WHERE code=? AND frames_status='ok'", (code,)).fetchone():
                    con.execute("UPDATE reels SET frames_status='read' WHERE code=?", (code,))
                    con.execute("UPDATE fichas SET src='frames' WHERE code=?", (code,))
                    import shutil
                    shutil.rmtree(HERE / "datos" / "frames" / code, ignore_errors=True)  # las laminas ya se leyeron
                ok += 1
            except Exception as e:
                bad += 1
                print(f"  linea {ln}: {e}")
        con.commit()
        print(f"Fichas importadas: {ok} | con error: {bad}")
        return
    # listar pendientes (para leerlos y resumirlos). Los vacios o ganchos sin voz se marcan 'nada' solos.
    pend = pending_fichas(con, args.category)
    order = {"IA y desarrollo": 0}
    pend.sort(key=lambda r: (order.get(r["category"], 1), r["category"], r["saved_at"] or ""))
    print(f"{len(pend)} reels sin ficha (se muestran {min(args.limit, len(pend))})")
    for r in pend[:args.limit]:
        tags = " ".join((r["hashtags"] or "").split()[:8]) if len(_body(r)) < 40 else ""
        voz = f" || VOZ: {r['transcript'][:600]}" if r["transcript"] else ""
        print(f"{r['code']} | {r['category']} | @{r['uploader'] or '-'} | {_body(r)[:args.chars]} {tags}{voz}")


def cmd_audio(args):
    import reels_media
    reels_media.cmd_audio(args)


def cmd_transcribe(args):
    import reels_media
    reels_media.cmd_transcribe(args)


def cmd_frames(args):
    import reels_media
    reels_media.cmd_frames(args)


def cmd_thumbs(args):
    import reels_media
    return reels_media.cmd_thumbs(args)


def cmd_tanda(args):
    import reels_media
    reels_media.cmd_tanda(args)


def cmd_auto(args):
    import reels_media
    reels_media.cmd_auto(args)


def cmd_lote(args):
    import reels_lote
    reels_lote.cmd_lote(args)


def cmd_add(args):
    import reels_queue
    reels_queue.cmd_add(args)


def cmd_serve(args):
    import reels_server
    reels_server.serve(port=args.port, open_browser=not args.no_browser)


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
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # emojis en nombres de chat no deben romper la consola de Windows
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("import", help="leer export de Instagram (carpeta/json) o un .txt con links")
    p.add_argument("path")
    p.add_argument("--chat", help="importar SOLO este chat (nombre o parte del nombre), ignorando guardados y demas chats")
    p.add_argument("--with-saved", action="store_true", help="con --chat: ademas importar los guardados reales")
    p.add_argument("--list-chats", action="store_true", help="listar los chats del export con su n de enlaces y salir")
    p.set_defaults(fn=cmd_import)

    p = sub.add_parser("fetch", help="bajar caption/metadata (y transcribir) de cada reel")
    p.add_argument("--cookies-from-browser", help="firefox (recomendado: en Windows chrome suele fallar), edge... Instagram suele exigir sesion")
    p.add_argument("--cookies", help="archivo cookies.txt")
    p.add_argument("--transcribe", action="store_true", help="transcribir audio con faster-whisper")
    p.add_argument("--whisper-model", default="small")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--retry-all", action="store_true")
    p.add_argument("--use-module", action="store_true", help="llamar yt-dlp como python -m yt_dlp")
    p.add_argument("--force-old", action="store_true", help="OBSOLETO y arriesgado: usa 'audio' en su lugar")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("audio", help="bajar el AUDIO de los reels sin iniciar sesion, con pausas y freno")
    p.add_argument("--limit", type=int, default=20, help="cuantos reels como maximo en esta tanda (defecto 20)")
    p.add_argument("--category", help="solo esta categoria, ej: \"IA y desarrollo\"")
    p.add_argument("--weak", action="store_true", help="solo reels cuyo caption no dice nada (gancho, vacio o corto)")
    p.add_argument("--daily-cap", type=int, default=150, help="maximo de intentos en 24 h (defecto 150)")
    p.add_argument("--sleep-min", type=float, default=8)
    p.add_argument("--sleep-max", type=float, default=18)
    p.add_argument("--batch", type=int, default=10, help="pausa larga cada N reels")
    p.add_argument("--batch-pause-min", type=float, default=120)
    p.add_argument("--batch-pause-max", type=float, default=240)
    p.add_argument("--dry-run", action="store_true", help="mostrar que se bajaria, sin tocar la red")
    p.add_argument("--status", action="store_true", help="ver el estado de lo bajado")
    p.set_defaults(fn=cmd_audio)

    p = sub.add_parser("tools", help="herramientas/skills: importar info y enlaces (--import) o listar tu veredicto")
    p.add_argument("--import", dest="import_file")
    p.add_argument("--status", choices=TOOL_STATUS[1:])
    p.add_argument("--refresh", action="store_true", help="traer estrellas y ultimo commit de los repos de GitHub")
    p.add_argument("--export", metavar="ARCHIVO.md", help="exportar tus skills por proyecto a Markdown")
    p.set_defaults(fn=cmd_tools)
    p = sub.add_parser("fichas", help="fichas de cada reel: listar pendientes, importar (--import) o ver estadisticas")
    p.add_argument("--import", dest="import_file", help="archivo .jsonl con una ficha por linea")
    p.add_argument("--stats", action="store_true")
    p.add_argument("--category")
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--chars", type=int, default=380, help="caracteres de caption a mostrar")
    p.set_defaults(fn=cmd_fichas)

    p = sub.add_parser("frames", help="reels SIN voz: bajar el video (calidad minima) y sacar fotogramas para leer el texto en pantalla")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--category")
    p.add_argument("--frames", type=int, default=12, help="fotogramas por reel, repartidos por todo el video (defecto 12 = 2 laminas)")
    p.add_argument("--daily-cap", type=int, default=150)
    p.add_argument("--sleep-min", type=float, default=8)
    p.add_argument("--sleep-max", type=float, default=18)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--batch-pause-min", type=float, default=120)
    p.add_argument("--batch-pause-max", type=float, default=240)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--pending", action="store_true", help="listar los fotogramas ya bajados que faltan por leer")
    p.set_defaults(fn=cmd_frames)

    p = sub.add_parser("thumbs", help="bajar la miniatura de cada reel (una peticion por reel, con pausas) para la galeria de la interfaz")
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--category")
    p.add_argument("--daily-cap", type=int, default=150)
    p.add_argument("--sleep-min", type=float, default=8)
    p.add_argument("--sleep-max", type=float, default=18)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--batch-pause-min", type=float, default=120)
    p.add_argument("--batch-pause-max", type=float, default=240)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_thumbs)

    p = sub.add_parser("add", help="anadir reels por enlace y procesarlos (audio -> transcripcion -> fotogramas)")
    p.add_argument("links", nargs="*", help="enlaces de Instagram (reel/p/tv)")
    p.add_argument("--file", help="archivo de texto con enlaces")
    p.add_argument("--no-process", action="store_true", help="solo registrar, sin descargar nada")
    p.add_argument("--batch", type=int, default=10)
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("lote", help="preparar un lote de reels para que Claude Code escriba sus fichas (/fichas)")
    p.add_argument("--limit", type=int, default=15, help="cuantos reels por lote (defecto 15)")
    p.add_argument("--category")
    p.set_defaults(fn=cmd_lote)

    p = sub.add_parser("auto", help="repetir tandas solo: espera los bloqueos y el tope diario hasta terminar (Ctrl+C o datos/auto.stop para parar)")
    p.add_argument("--categories", nargs="*", help="orden de categorias (defecto: IA y negocio, IA y desarrollo, el resto)")
    p.add_argument("--limit", type=int, default=10, help="reels por tanda (defecto 10)")
    p.add_argument("--block-wait", type=float, default=3, help="horas de espera tras un bloqueo (defecto 3)")
    p.add_argument("--max-blocks", type=int, default=4, help="bloqueos seguidos antes de parar (defecto 4)")
    p.add_argument("--frames", type=int, default=12)
    p.add_argument("--daily-cap", type=int, default=150)
    p.add_argument("--sleep-min", type=float, default=8)
    p.add_argument("--sleep-max", type=float, default=18)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--batch-pause-min", type=float, default=120)
    p.add_argument("--batch-pause-max", type=float, default=240)
    p.add_argument("--model", default="base")
    p.add_argument("--beam", type=int, default=2)
    p.add_argument("--keep-audio", action="store_true")
    p.set_defaults(fn=cmd_auto)

    p = sub.add_parser("tanda", help="tanda completa: audio -> transcribir (con voz) -> fotogramas (sin voz)")
    p.add_argument("--limit", type=int, default=6)
    p.add_argument("--category")
    p.add_argument("--weak", action="store_true", help="solo reels cuyo caption no dice nada")
    p.add_argument("--frames", type=int, default=12)
    p.add_argument("--status", action="store_true")
    p.add_argument("--pending", action="store_true")
    p.add_argument("--daily-cap", type=int, default=150)
    p.add_argument("--sleep-min", type=float, default=8)
    p.add_argument("--sleep-max", type=float, default=18)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--batch-pause-min", type=float, default=120)
    p.add_argument("--batch-pause-max", type=float, default=240)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--model", default="base")
    p.add_argument("--beam", type=int, default=2)
    p.add_argument("--keep-audio", action="store_true")
    p.set_defaults(fn=cmd_tanda)

    p = sub.add_parser("transcribe", help="transcribir en tu PC los audios bajados (faster-whisper, CPU)")
    p.add_argument("--model", default="base", help="base (defecto, ligero) | small (mejor, mas lento)")
    p.add_argument("--beam", type=int, default=2)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--keep-audio", action="store_true", help="no borrar el audio tras transcribirlo")
    p.set_defaults(fn=cmd_transcribe)

    p = sub.add_parser("serve", help="abrir la interfaz local en el navegador (solo en tu PC)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("doctor", help="comprobar herramientas instaladas")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("classify", help="(re)clasificar todos los reels; nunca pisa tus correcciones manuales")
    p.set_defaults(fn=cmd_classify)

    p = sub.add_parser("label", help='corregir a mano: label "Categoria" <codigo|url> [...]  (--clear la quita)')
    p.add_argument("category", nargs="?", default="")
    p.add_argument("refs", nargs="+")
    p.add_argument("--clear", action="store_true")
    p.set_defaults(fn=cmd_label)

    p = sub.add_parser("review", help="reels dudosos que conviene corregir a mano")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_review)

    p = sub.add_parser("evaluate", help="validacion cruzada sobre tus etiquetas manuales")
    p.set_defaults(fn=cmd_evaluate)

    p = sub.add_parser("categories", help="ver o crear categorias.json (tus categorias y palabras clave)")
    p.add_argument("--init", action="store_true", help="crear categorias.json con las de fabrica")
    p.set_defaults(fn=cmd_categories)

    p = sub.add_parser("report", help="generar report.html y reels.csv")
    p.set_defaults(fn=cmd_report)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
