"""Revisa que cada _("texto") del codigo tenga traduccion en locales/en/*.json.

    python check_i18n.py          # lista las que faltan y las que sobran
Sale con codigo 1 si falta alguna.
"""
import ast
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent


def used_keys():
    keys = {}
    for f in sorted(HERE.glob("*.py")):
        if f.name in ("i18n.py", "check_i18n.py"):
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_" and n.args:
                a = n.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    keys.setdefault(a.value, f"{f.name}:{n.lineno}")
                else:
                    print(f"AVISO {f.name}:{n.lineno}: _() con argumento no literal")
    return keys


def web_keys():
    """Textos de la interfaz: _('...') en web/app.js y texto fijo (nodos, placeholder, title, aria-label) de web/index.html."""
    import re
    from html.parser import HTMLParser
    keys = {}
    js = HERE / "web" / "app.js"
    if js.exists():
        for m in re.finditer(r"""\b_\(\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""", js.read_text(encoding="utf-8")):
            s = next(g for g in m.groups() if g is not None)
            s = s.replace("\\'", "'").replace('\\"', '"').replace("\\n", "\n")
            keys.setdefault(s, "web/app.js")
    html = HERE / "web" / "index.html"
    if html.exists():
        class P(HTMLParser):
            skip = False

            def handle_starttag(self, tag, attrs):
                self.skip = tag in ("script", "style")
                for k, v in attrs:
                    if k in ("placeholder", "title", "aria-label") and v and v.strip():
                        keys.setdefault(v.strip(), "web/index.html")

            def handle_endtag(self, tag):
                self.skip = False

            def handle_data(self, data):
                t = data.strip()
                if t and not self.skip and re.search(r"[A-Za-z]", t):
                    keys.setdefault(t, "web/index.html")
        P().feed(html.read_text(encoding="utf-8"))
    return keys


def main():
    cat = {}
    for f in sorted((HERE / "locales" / "en").glob("*.json")):
        cat.update(json.loads(f.read_text(encoding="utf-8")))
    keys = {**used_keys(), **web_keys()}
    missing = [k for k in keys if k not in cat]
    unused = [k for k in cat if k not in keys]
    for k in missing:
        print(f"FALTA  {keys[k]}  {k[:80]!r}")
    for k in unused:
        print(f"SOBRA  {k[:80]!r}")
    print(f"{len(keys)} textos en el codigo | {len(cat)} traducciones | faltan {len(missing)} | sobran {len(unused)}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
