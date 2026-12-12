"""Idioma de la herramienta (English por defecto; español con `python reels.py lang es`).

Metodo tipo gettext: el texto en ESPANOL del codigo es la clave. `_("texto")` devuelve ese mismo
texto en español y, en inglés, busca su traducción en `locales/en/*.json` (si falta, cae al español).
Con variables:  _("{n} reels listos", n=3)   (nunca f-strings dentro de _()).

Prioridad: variable de entorno REELS_LANG > archivo datos/idioma.txt > "en".
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).parent
SUPPORTED = ("en", "es")
DEFAULT = "en"
_cache = {"lang": None, "cat": None}


def lang_file():
    return HERE / "datos" / "idioma.txt"


def get_lang():
    if _cache["lang"]:
        return _cache["lang"]
    code = (os.environ.get("REELS_LANG") or "").strip().lower()
    if code not in SUPPORTED:
        try:
            code = lang_file().read_text(encoding="utf-8").strip().lower()
        except OSError:
            code = ""
    if code not in SUPPORTED:
        code = DEFAULT
    _cache["lang"] = code
    return code


def set_lang(code):
    """Guarda el idioma elegido (datos/idioma.txt) y lo activa ya."""
    code = (code or "").strip().lower()
    if code not in SUPPORTED:
        raise ValueError(code)
    f = lang_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(code + "\n", encoding="utf-8")
    _cache["lang"] = code
    _cache["cat"] = None


def catalog():
    """Traducciones español -> idioma activo (vacío si es español)."""
    if _cache["cat"] is None:
        cat = {}
        code = get_lang()
        if code != "es":
            for f in sorted((HERE / "locales" / code).glob("*.json")):
                cat.update(json.loads(f.read_text(encoding="utf-8")))
        _cache["cat"] = cat
    return _cache["cat"]


def _(text, **kw):
    out = catalog().get(text, text)
    return out.format(**kw) if kw else out
