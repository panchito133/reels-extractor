"""Tests sin red. Ejecutar:  python -m unittest discover -s tests -v"""
import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import reels  # noqa: E402

# Texto con mojibake tal como lo escribe Instagram (UTF-8 leido como latin-1)
def moji(s):
    return s.encode("utf-8").decode("latin-1")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        self.export = root / "export"
        (self.export / "saved").mkdir(parents=True)
        (self.export / "messages" / "inbox" / "ana_1").mkdir(parents=True)
        (self.export / "saved" / "saved_posts.json").write_text(json.dumps({
            "saved_saved_media": [{"title": "cuenta_x", "string_map_data": {"Saved on": {
                "href": "https://www.instagram.com/reel/DAbc123XyZ/", "timestamp": 1730000000}}}]}))
        (self.export / "messages" / "inbox" / "ana_1" / "message_1.json").write_text(json.dumps({
            "title": "Ana", "participants": [{"name": "Ana"}],
            "messages": [{"sender_name": moji("Ana ñandú"), "timestamp_ms": 1731000000000,
                          "share": {"link": "https://www.instagram.com/reel/DXyz789AbC/?igsh=abc",
                                    "share_text": moji("receta rápida")}}]}))

    def tearDown(self):
        self.tmp.cleanup()

    def importar(self):
        reels.cmd_import(argparse.Namespace(path=str(self.export)))


class TestImport(Base):
    def test_encuentra_dos_enlaces(self):
        self.importar()
        n = reels.db().execute("SELECT COUNT(*) FROM reels").fetchone()[0]
        self.assertEqual(n, 2)

    def test_arregla_mojibake(self):
        self.importar()
        r = reels.db().execute("SELECT * FROM reels WHERE code='DXyz789AbC'").fetchone()
        self.assertEqual(r["sender"], "Ana ñandú")
        self.assertEqual(r["note"], "receta rápida")
        self.assertEqual(r["source"], "chat")

    def test_reimportar_no_duplica(self):
        self.importar()
        self.importar()
        self.assertEqual(reels.db().execute("SELECT COUNT(*) FROM reels").fetchone()[0], 2)

    def test_url_canonica_sin_parametros(self):
        self.importar()
        url = reels.db().execute("SELECT url FROM reels WHERE code='DXyz789AbC'").fetchone()[0]
        self.assertEqual(url, "https://www.instagram.com/reel/DXyz789AbC/")


class TestSoloChat(Base):
    def setUp(self):
        super().setUp()
        # Chat contigo mismo + chat de un amigo con otro reel
        me = self.export / "messages" / "inbox" / "miusuario_999"
        me.mkdir(parents=True)
        (me / "message_1.json").write_text(json.dumps({
            "title": "miusuario", "participants": [{"name": "miusuario"}],
            "messages": [{"sender_name": "miusuario", "timestamp_ms": 1732000000000,
                          "content": "https://www.instagram.com/reel/DMine000001/"}]}))

    def run_import(self, solo):
        reels.cmd_import(argparse.Namespace(path=str(self.export), solo_chat=solo))
        return {r[0] for r in reels.db().execute("SELECT code FROM reels")}

    def test_solo_mi_chat_ignora_el_de_ana_pero_mantiene_guardados(self):
        codes = self.run_import("miusuario")
        self.assertEqual(codes, {"DMine000001", "DAbc123XyZ"})  # sin DXyz789AbC (chat de Ana)

    def test_coincide_aunque_cambien_mayusculas_y_acentos(self):
        self.assertIn("DXyz789AbC", self.run_import("ANA"))

    def test_sin_opcion_importa_todo(self):
        self.assertEqual(len(self.run_import(None)), 3)

    def test_sin_coincidencia_avisa_y_no_importa_chats(self):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            codes = self.run_import("nadie")
        self.assertEqual(codes, {"DAbc123XyZ"})
        self.assertIn("ningun chat coincide", buf.getvalue())


class TestClasificador(unittest.TestCase):
    def test_receta_es_comida(self):
        self.assertEqual(reels.classify("#receta", "Receta rápida de pasta para la cena"), "Comida")

    def test_gym_es_fitness(self):
        self.assertEqual(reels.classify("#gym", "Rutina de entrenamiento de pierna"), "Fitness")

    def test_sin_texto_es_otros(self):
        self.assertEqual(reels.classify(caption="hola que tal"), "Otros")

    def test_como_suelto_no_clasifica(self):
        # Bug C1 del plan: "como" casaba en casi todo el texto en espanol.
        self.assertEqual(reels.classify(caption="Como te dije ayer, hoy fui al parque con mi perro"), "Otros")

    def test_como_hacer_es_aprendizaje(self):
        self.assertEqual(reels.classify(caption="Tutorial: como hacer tu primera web"), "Aprendizaje")


class TestReport(Base):
    def test_genera_html_y_csv(self):
        self.importar()
        reels.cmd_classify(argparse.Namespace())
        reels.cmd_report(argparse.Namespace())
        html = (reels.HERE / "report.html").read_text(encoding="utf-8")
        self.assertIn("DAbc123XyZ", html)
        self.assertIn("receta rápida", html)
        csv_text = (reels.HERE / "reels.csv").read_text(encoding="utf-8-sig")
        self.assertIn("DXyz789AbC", csv_text)


class TestRunCmd(unittest.TestCase):
    def test_timeout_no_cuelga(self):
        r = reels.run_cmd([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("timeout", r.stderr)

    def test_utf8_en_salida(self):
        r = reels.run_cmd([sys.executable, "-c", "print('ñandú')"], timeout=10)
        self.assertEqual(r.stdout.strip(), "ñandú")


if __name__ == "__main__":
    unittest.main()
