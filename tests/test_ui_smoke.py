"""Prueba de humo de la interfaz web (sin dependencias). Ejecutar:  python -m unittest discover tests

- El servidor sirve index.html, style.css y app.js con la politica de seguridad esperada.
- app.js es JavaScript valido (si hay Node) y la interfaz se pinta de verdad (si hay Edge o Chrome).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("REELS_LANG", "es")
import reels  # noqa: E402
import reels_server  # noqa: E402


def find_browser():
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")


class TestInterfaz(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(cls.tmp.name)
        cls._old = (reels.HERE, reels.DB_PATH)
        reels.HERE, reels.DB_PATH = root, root / "reels.db"
        con = reels.db()
        for i in range(3):
            code = f"S{i:010d}"
            con.execute("INSERT INTO reels (code,url,kind,source,saved_at,caption,uploader,hashtags) VALUES (?,?,?,?,?,?,?,?)",
                        (code, f"https://www.instagram.com/reel/{code}/", "reel", "guardados", "2026-12-01 10:00", f"Receta de pasta {i}", "chef", "#pasta"))
            con.execute("INSERT INTO sightings (code,source,collection) VALUES (?,?,?)", (code, "guardados", ""))
        con.commit()
        reels.reclassify(con)
        reels_server.fts_rebuild(con)
        con.close()
        cls.srv = reels_server.make_server(8840)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        reels.HERE, reels.DB_PATH = cls._old
        cls.tmp.cleanup()

    def get(self, path):
        return urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10)

    def test_sirve_los_tres_archivos(self):
        for path, ctype in (("/", "text/html"), ("/style.css", "text/css"), ("/app.js", "text/javascript")):
            r = self.get(path)
            self.assertEqual(r.status, 200, path)
            self.assertTrue(r.headers["Content-Type"].startswith(ctype), path)
            self.assertGreater(len(r.read()), 200, path)

    def test_politica_de_seguridad(self):
        csp = self.get("/").headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("script-src 'unsafe-inline'", csp)

    def test_no_sirve_otros_archivos_de_web(self):
        for path in ("/index.html.bak", "/../reels.py", "/web/app.js", "/reels.db"):
            with self.assertRaises(urllib.error.HTTPError, msg=path):
                self.get(path)

    def test_cambiar_idioma_por_api(self):
        import i18n
        old_cache, old_here = dict(i18n._cache), i18n.HERE
        i18n.HERE = reels.HERE  # no tocar datos/idioma.txt real
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/lang", data=json.dumps({"code": "en"}).encode(),
                                         headers={"Content-Type": "application/json"})
            self.assertEqual(json.load(urllib.request.urlopen(req))["lang"], "en")
            self.assertIn('lang="en"', self.get("/").read().decode())
            bad = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/lang", data=json.dumps({"code": "xx"}).encode(),
                                         headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(bad)
            self.assertEqual(cm.exception.code, 400)
        finally:
            i18n.HERE = old_here
            i18n._cache.update(old_cache)
            os.environ["REELS_LANG"] = "es"
            i18n._cache.update(lang=None, cat=None)

    @unittest.skipUnless(shutil.which("node"), "Node no esta instalado")
    def test_app_js_es_javascript_valido(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "app.mjs"
            f.write_text((ROOT / "web" / "app.js").read_text(encoding="utf-8"), encoding="utf-8")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(find_browser(), "No hay Edge/Chrome")
    def test_la_interfaz_se_pinta(self):
        with tempfile.TemporaryDirectory() as prof:
            r = subprocess.run([find_browser(), "--headless=new", "--disable-gpu", f"--user-data-dir={prof}", "--no-first-run",
                                "--virtual-time-budget=8000", "--dump-dom", f"http://127.0.0.1:{self.port}/"],
                               capture_output=True, text=True, encoding="utf-8", timeout=90)
        dom = r.stdout
        self.assertIn('id="views"', dom)
        self.assertIn("Para hacer", dom)       # chips de vista pintados por app.js
        self.assertIn("Triaje", dom)           # boton de triaje
        self.assertIn("Receta de pasta", dom)  # las tarjetas se pintaron con datos del servidor
        self.assertNotIn("undefined", dom)


if __name__ == "__main__":
    unittest.main()
