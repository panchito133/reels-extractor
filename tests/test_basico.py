"""Tests sin red. Ejecutar:  python -m unittest discover -s tests -v"""
import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["REELS_LANG"] = "es"  # los tests comparan nombres de categoria de fabrica en espanol
import i18n  # noqa: E402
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

    def importar(self, **kw):
        reels.cmd_import(argparse.Namespace(path=str(self.export), **kw))


class TestImportChat(Base):
    def setUp(self):
        super().setUp()
        d = self.export / "messages" / "inbox" / "guardados_2"
        d.mkdir(parents=True)
        (d / "message_1.json").write_text(json.dumps({
            "title": "Mis Guardados", "participants": [{"name": "yo"}],
            "messages": [{"sender_name": "yo", "timestamp_ms": 1732000000000,
                          "content": "https://www.instagram.com/reel/DZzz000AaA/"}]}))

    def codes(self):
        return {r[0] for r in reels.db().execute("SELECT code FROM reels")}

    def test_solo_un_chat(self):
        self.importar(chat="mis guardados")
        self.assertEqual(self.codes(), {"DZzz000AaA"})

    def test_chat_ignora_guardados_reales_y_otros_chats(self):
        self.importar(chat="Ana")
        self.assertEqual(self.codes(), {"DXyz789AbC"})

    def test_chat_mas_guardados_reales(self):
        self.importar(chat="mis guardados", with_saved=True)
        self.assertEqual(self.codes(), {"DZzz000AaA", "DAbc123XyZ"})
        fuentes = {r[0]: r[1] for r in reels.db().execute("SELECT code, source FROM reels")}
        self.assertEqual(fuentes["DAbc123XyZ"], "guardados")
        self.assertEqual(fuentes["DZzz000AaA"], "chat")

    def test_chat_inexistente_sale_con_error(self):
        with self.assertRaises(SystemExit):
            self.importar(chat="no existe")
        self.assertEqual(self.codes(), set())

    def test_chat_ambiguo_no_importa(self):
        with self.assertRaises(SystemExit):
            self.importar(chat="a")  # "Ana" y "Mis Guardados" contienen 'a'
        self.assertEqual(self.codes(), set())

    def test_list_chats(self):
        self.assertEqual(reels.list_chats(self.export), {"Ana": 1, "Mis Guardados": 1})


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


class TestClasificador(unittest.TestCase):
    def test_receta_es_comida(self):
        self.assertEqual(reels.classify("#receta", "Receta rápida de pasta para la cena"), "Comida")

    def test_gym_es_fitness(self):
        self.assertEqual(reels.classify("#gym", "Rutina de entrenamiento de pierna"), "Fitness y salud")

    def test_sin_texto_es_otros(self):
        self.assertEqual(reels.classify(caption="hola que tal"), "Otros")

    def test_como_suelto_no_clasifica(self):
        # Bug C1 del plan: "como" casaba en casi todo el texto en espanol.
        self.assertEqual(reels.classify(caption="Como te dije ayer, hoy fui al parque con mi perro"), "Otros")

    def test_howto_generico_ya_no_es_una_categoria(self):
        # "como hacer"/"how to" aparecen en cualquier tema: no deben decidir la categoria por si solos
        self.assertEqual(reels.classify(caption="Como hacer que tu dia rinda: tutorial"), "Otros")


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


def lv_item(url, caption="", tags=(), owner=("", "")):
    """Entrada de guardado en el formato nuevo del export (label_values)."""
    lvs = [{"label": "URL", "value": url, "href": url}, {"label": "Caption", "value": caption}]
    lvs.append({"title": "Hashtags", "dict": [{"dict": [{"label": "Name", "value": t}], "title": ""} for t in tags]})
    lvs.append({"title": "Owner", "dict": [{"dict": [{"label": "Name", "value": owner[0]},
                                                       {"label": "Username", "value": owner[1]}], "title": ""}]})
    return lvs


class TestFase1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        self.export = root / "export"
        (self.export / "saved").mkdir(parents=True)
        d = self.export / "messages" / "inbox" / "x_1"
        d.mkdir(parents=True)
        reel_a, post_b = "https://www.instagram.com/reel/AAAAAAAAAAA/", "https://www.instagram.com/p/BBBBBBBBBBB/"
        (self.export / "saved" / "saved_posts.json").write_text(json.dumps([
            {"timestamp": 1730000000, "media": [], "label_values": lv_item(
                reel_a, moji("receta rápida"), ["cocina", "pasta"], ("Chef Ñ", "chefn"))},
            {"timestamp": 1730000100, "media": [], "label_values": lv_item(post_b, "foto")}]))
        (self.export / "saved" / "saved_collections.json").write_text(json.dumps([
            {"timestamp": 1, "media": [], "label_values": [
                {"label": "Name", "value": "CREACIONES"},
                {"title": "Media", "dict": [{"dict": lv_item(reel_a), "title": ""}]}]}]))
        # el mismo reel A llega tambien por 2 chats distintos
        for chat, folder in (("Ana", "ana_1"), ("Beto", "beto_2")):
            dd = self.export / "messages" / "inbox" / folder
            dd.mkdir(parents=True, exist_ok=True)
            (dd / "message_1.json").write_text(json.dumps({
                "title": chat, "participants": [{"name": chat}],
                "messages": [{"sender_name": chat, "timestamp_ms": 1731000000000,
                              "share": {"link": reel_a, "share_text": "mira", "original_content_owner": "chefn"}}]}))

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, path=None, **kw):
        reels.cmd_import(argparse.Namespace(path=str(path or self.export), **kw))

    def test_guardados_traen_caption_hashtags_y_cuenta(self):
        self.run_import()
        r = reels.db().execute("SELECT * FROM reels WHERE code='AAAAAAAAAAA'").fetchone()
        self.assertEqual(r["caption"], "receta rápida")
        self.assertEqual(r["hashtags"], "#cocina #pasta")
        self.assertEqual(r["uploader"], "chefn")

    def test_un_reel_guardado_y_en_dos_chats_conserva_todos_los_contextos(self):
        self.run_import()
        con = reels.db()
        s = {(r["source"], r["collection"], r["chat"]) for r in con.execute(
            "SELECT * FROM sightings WHERE code='AAAAAAAAAAA'")}
        self.assertEqual(s, {("guardados", "", ""), ("guardados", "CREACIONES", ""),
                             ("chat", "", "Ana"), ("chat", "", "Beto")})
        self.assertEqual(con.execute("SELECT source FROM reels WHERE code='AAAAAAAAAAA'").fetchone()[0], "guardados")

    def test_kind_distingue_reel_y_post(self):
        self.run_import()
        k = dict(reels.db().execute("SELECT code, kind FROM reels").fetchall())
        self.assertEqual(k, {"AAAAAAAAAAA": "reel", "BBBBBBBBBBB": "p"})

    def test_reimportar_no_duplica_apariciones(self):
        self.run_import()
        n1 = reels.db().execute("SELECT COUNT(*) FROM sightings").fetchone()[0]
        self.run_import()
        self.assertEqual(reels.db().execute("SELECT COUNT(*) FROM sightings").fetchone()[0], n1)

    def test_reimportar_rellena_lo_que_faltaba(self):
        con = reels.db()
        con.execute("INSERT INTO reels (code,url,source) VALUES ('AAAAAAAAAAA','https://www.instagram.com/reel/AAAAAAAAAAA/','chat')")
        con.commit()
        self.run_import()
        r = reels.db().execute("SELECT * FROM reels WHERE code='AAAAAAAAAAA'").fetchone()
        self.assertEqual((r["caption"], r["source"]), ("receta rápida", "guardados"))

    def test_zip_directo(self):
        import zipfile
        z = Path(self.tmp.name) / "export.zip"
        with zipfile.ZipFile(z, "w") as zf:
            for f in self.export.rglob("*.json"):
                zf.write(f, f.relative_to(self.export).as_posix())
        self.run_import(path=z)
        self.assertEqual(reels.db().execute("SELECT COUNT(*) FROM reels").fetchone()[0], 2)

    def test_carpetas_se_detectan_por_contenido_no_por_nombre(self):
        otra = Path(self.tmp.name) / "raro"
        (otra / "carpeta_cualquiera").mkdir(parents=True)
        src = next((self.export / "messages" / "inbox" / "ana_1").glob("*.json"))
        (otra / "carpeta_cualquiera" / "archivo.json").write_text(src.read_text())
        self.run_import(path=otra)
        self.assertEqual(reels.db().execute("SELECT COUNT(*) FROM reels").fetchone()[0], 1)

    def test_html(self):
        h = Path(self.tmp.name) / "html"
        h.mkdir()
        (h / "saved_posts.html").write_text('<a href="https://www.instagram.com/reel/HHHHHHHHHHH/?igsh=1">x</a>')
        self.run_import(path=h)
        r = reels.db().execute("SELECT code, source FROM reels").fetchall()
        self.assertEqual([tuple(x) for x in r], [("HHHHHHHHHHH", "guardados")])

    def test_cero_enlaces_avisa_y_no_crea_filas(self):
        vacio = Path(self.tmp.name) / "vacio"
        vacio.mkdir()
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.run_import(path=vacio)
        self.assertIn("No encontre ningun enlace", buf.getvalue())

    def test_migracion_desde_base_antigua(self):
        import sqlite3
        con = sqlite3.connect(reels.DB_PATH)
        con.execute("""CREATE TABLE reels (code TEXT PRIMARY KEY, url TEXT, source TEXT, chat TEXT, sender TEXT,
            saved_at TEXT, note TEXT, uploader TEXT, caption TEXT, duration REAL, posted TEXT, likes INTEGER,
            hashtags TEXT, transcript TEXT, status TEXT DEFAULT 'pending', error TEXT, category TEXT DEFAULT '')""")
        con.execute("INSERT INTO reels (code,url,source,chat) VALUES ('P1','https://www.instagram.com/p/P1/','chat','Ana')")
        con.commit(); con.close()
        con = reels.db()
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], reels.SCHEMA_VERSION)
        self.assertEqual(con.execute("SELECT kind FROM reels").fetchone()[0], "p")
        self.assertEqual(con.execute("SELECT chat FROM sightings").fetchone()[0], "Ana")


class TestClasificadorNuevo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        reels._CAT_RE = None

    def tearDown(self):
        reels._CAT_RE = None
        self.tmp.cleanup()

    def add(self, code, caption="", uploader="", hashtags="", note="", manual=""):
        con = reels.db()
        con.execute("INSERT INTO reels (code,url,caption,uploader,hashtags,note,category_manual) VALUES (?,?,?,?,?,?,?)",
                    (code, f"https://www.instagram.com/reel/{code}/", caption, uploader, hashtags, note, manual))
        con.commit()
        return con

    def test_ia_y_fe_y_ambiguas(self):
        self.assertEqual(reels.classify(caption="This Claude skill writes your python code with AI"), "IA y desarrollo")
        self.assertEqual(reels.classify("#catholic #jesus", "Pray the rosary"), "Fe y religion")
        # palabras ambiguas que ya no cuentan: salsa, switch, auto, tips
        self.assertEqual(reels.classify(caption="salsa switch auto tips"), "Otros")

    def test_ia_y_negocio_separada_de_ia_y_desarrollo(self):
        self.assertEqual(reels.classify("#sidehustle #ugc", "How I monetize my startup with AI, make money as a founder"), "IA y negocio")
        self.assertEqual(reels.classify("#claudecode", "This repo writes python code with an agent"), "IA y desarrollo")

    def test_migracion_v5_renombra_categorias(self):
        c = reels.db()
        c.execute("INSERT INTO reels (code,url,category,category_manual) VALUES ('Z1','u','IA y programacion','Negocios y marketing')")
        c.execute("PRAGMA user_version=4"); c.commit(); c.close()
        c = reels.db()
        self.assertEqual(tuple(c.execute("SELECT category,category_manual FROM reels WHERE code='Z1'").fetchone()), ("IA y desarrollo", "IA y negocio"))
        c.close()



    def test_peso_en_categorias_json(self):
        (reels.HERE / "categorias.json").write_text(json.dumps({"A": ["foo^5"], "B": ["bar", "bar2"]}), encoding="utf-8")
        reels._CAT_RE = None
        self.assertEqual(reels.classify(caption="foo bar bar2 bar"), "A")  # 5*2=10 contra 3*2=6

    def test_estudios_sin_falsos_positivos(self):
        self.assertEqual(reels.classify("#studygram #studytips", "The best note-taking method for exams"), "Estudios")
        # 'exam*' como prefijo habria casado con "example"
        self.assertEqual(reels.classify(caption="for example this nice trick"), "Otros")

    def test_nombre_del_chat_no_cuenta(self):
        self.assertEqual(reels.classify(chat="Gym Bros Trilogy", caption="hola"), "Otros")

    def test_classify_no_pisa_la_correccion_manual(self):
        con = self.add("MANUAL00001", caption="Receta de pasta", manual="Humor")
        reels.reclassify(con)
        r = con.execute("SELECT * FROM reels WHERE code='MANUAL00001'").fetchone()
        self.assertEqual((r["category"], r["category_auto"], r["category_manual"]), ("Humor", "Comida", "Humor"))

    def test_label_y_clear(self):
        self.add("LABEL000001", caption="nada")
        reels.cmd_label(argparse.Namespace(category="Humor", refs=["https://www.instagram.com/reel/LABEL000001/"], clear=False))
        self.assertEqual(reels.db().execute("SELECT category FROM reels").fetchone()[0], "Humor")
        reels.cmd_label(argparse.Namespace(category="", refs=["LABEL000001"], clear=True))
        self.assertEqual(reels.db().execute("SELECT category FROM reels").fetchone()[0], "Otros")

    def test_label_categoria_invalida(self):
        self.add("LABEL000002")
        with self.assertRaises(SystemExit):
            reels.cmd_label(argparse.Namespace(category="Inventada", refs=["LABEL000002"], clear=False))

    def test_naive_bayes_desempata_con_la_cuenta_entre_categorias_con_reglas(self):
        con = None
        for i in range(12):  # una cuenta que publica sobre Fe y religion
            con = self.add(f"FE{i:09d}", caption=f"oracion numero {i} a dios", uploader="cuenta_fe", manual="Fe y religion")
        for i in range(12):
            con = self.add(f"HU{i:09d}", caption=f"chiste raro {i} jaja", uploader="cuenta_hu", manual="Humor")
        # ambiguo para las reglas (fe y humor con los mismos puntos): la cuenta decide
        self.add("NUEVO000001", caption="oracion graciosa jaja", uploader="cuenta_fe")
        _, nb = reels.reclassify(con)
        self.assertTrue(nb.ready)
        r = con.execute("SELECT * FROM reels WHERE code='NUEVO000001'").fetchone()
        self.assertEqual(r["category_auto"], "Fe y religion")

    def test_naive_bayes_sin_reglas_no_arrastra_a_las_categorias_etiquetadas(self):
        con = None
        for i in range(12):
            con = self.add(f"FE{i:09d}", caption=f"oracion numero {i} a dios", uploader="cuenta_fe", manual="Fe y religion")
        for i in range(12):
            con = self.add(f"HU{i:09d}", caption=f"chiste raro {i} jaja", uploader="cuenta_hu", manual="Humor")
        self.add("NUEVO000002", caption="reflexion cualquiera sobre la vida", uploader="cuenta_fe")
        reels.reclassify(con)
        r = con.execute("SELECT * FROM reels WHERE code='NUEVO000002'").fetchone()
        self.assertEqual(r["category_auto"], "Otros")  # sin evidencia de reglas no se adivina

    def test_sin_etiquetas_suficientes_usa_solo_reglas(self):
        con = self.add("SOLO0000001", caption="recipe with pasta", manual="Humor")
        _, nb = reels.reclassify(con)
        self.assertFalse(nb.ready)
        self.assertEqual(con.execute("SELECT category_auto FROM reels").fetchone()[0], "Comida")

    def test_evaluate_exige_etiquetas(self):
        self.add("EVAL0000001", manual="Humor")
        with self.assertRaises(SystemExit):
            reels.cmd_evaluate(argparse.Namespace())

    def test_categorias_json_editable(self):
        (reels.HERE / "categorias.json").write_text(json.dumps({"Plantas": ["suculenta*", "cactus"]}), encoding="utf-8")
        reels._CAT_RE = None
        self.assertEqual(reels.classify(caption="mi cactus y mis suculentas"), "Plantas")

    def test_migracion_v2_conserva_categoria(self):
        import sqlite3
        con = sqlite3.connect(reels.DB_PATH)
        con.execute("""CREATE TABLE reels (code TEXT PRIMARY KEY, url TEXT, source TEXT, chat TEXT, sender TEXT,
            saved_at TEXT, note TEXT, uploader TEXT, caption TEXT, duration REAL, posted TEXT, likes INTEGER,
            hashtags TEXT, transcript TEXT, status TEXT DEFAULT 'pending', error TEXT, category TEXT DEFAULT '')""")
        con.execute("INSERT INTO reels (code,url,category) VALUES ('V1','https://www.instagram.com/reel/V1/','Comida')")
        con.execute("PRAGMA user_version=1"); con.commit(); con.close()
        r = reels.db().execute("SELECT category_auto, category_manual FROM reels").fetchone()
        self.assertEqual((r[0], r[1]), ("Comida", ""))


class TestProyectos(unittest.TestCase):
    def test_sin_proyectos_no_asigna_nada(self):
        old = (reels.PROJECTS, reels.PROJECT_WORDS, reels._PROJ_RE, reels.PROJECT_BOOST)
        try:
            reels.PROJECTS, reels.PROJECT_WORDS, reels._PROJ_RE, reels.PROJECT_BOOST = [], {}, None, {}
            self.assertEqual(reels.project_for("roblox roblox roblox blender", "IA y desarrollo"), "")
        finally:
            reels.PROJECTS, reels.PROJECT_WORDS, reels._PROJ_RE, reels.PROJECT_BOOST = old

    def test_proyecto_propio_por_palabras(self):
        old = (reels.PROJECTS, reels.PROJECT_WORDS, reels._PROJ_RE, reels.PROJECT_BOOST, reels.PROJECT_CATS)
        try:
            reels.PROJECTS, reels.PROJECT_WORDS, reels._PROJ_RE = ["Tienda"], {"Tienda": ["shopify^4"]}, None
            reels.PROJECT_BOOST, reels.PROJECT_CATS = {}, None
            self.assertEqual(reels.project_for("monta tu shopify en un dia", "Otros"), "Tienda")
            self.assertEqual(reels.project_for("receta de pasta", "Comida"), "")
        finally:
            reels.PROJECTS, reels.PROJECT_WORDS, reels._PROJ_RE, reels.PROJECT_BOOST, reels.PROJECT_CATS = old


class TestServidor(unittest.TestCase):
    def setUp(self):
        import reels_server
        self.rs = reels_server
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        reels._CAT_RE = None
        self.con = reels.db()
        rows = [("A0000000001", "Receta de pasta con tomate", "chef1", "#pasta #receta"),
                ("A0000000002", "Rutina de hombros para el gym", "coach1", "#gym"),
                ("A0000000003", "Oración por la Eucaristía", "fe1", "#catholic")]
        for code, cap, up, tags in rows:
            self.con.execute("INSERT INTO reels (code,url,kind,source,saved_at,caption,uploader,hashtags) VALUES (?,?,?,?,?,?,?,?)",
                             (code, f"https://www.instagram.com/reel/{code}/", "reel", "guardados", "2026-12-01 10:00", cap, up, tags))
            self.con.execute("INSERT INTO sightings (code,source,collection) VALUES (?,?,?)", (code, "guardados", "CREACIONES" if code.endswith("1") else ""))
        self.con.commit()
        reels.reclassify(self.con)
        rs = self.rs
        rs.fts_rebuild(self.con)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_busqueda_sin_acentos_ni_mayusculas_y_por_prefijo(self):
        self.assertEqual([i["code"] for i in self.rs.search(self.con, {"q": "ORACION"})["items"]], ["A0000000003"])
        self.assertEqual([i["code"] for i in self.rs.search(self.con, {"q": "hombr"})["items"]], ["A0000000002"])
        self.assertEqual(self.rs.search(self.con, {"q": "zzzz"})["total"], 0)

    def test_busqueda_con_comillas_y_simbolos_no_rompe(self):
        for q in ('"', "a OR", "(*)", "NEAR(", "'; DROP TABLE reels;--", "#pasta"):
            self.rs.search(self.con, {"q": q})
        self.assertEqual(self.rs.search(self.con, {"q": "#pasta"})["total"], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM reels").fetchone()[0], 3)

    def test_filtros(self):
        s = self.rs.search
        self.assertEqual(s(self.con, {"origin": "col:CREACIONES"})["total"], 1)
        self.assertEqual(s(self.con, {"cat": "Comida"})["total"], 1)
        self.assertEqual(s(self.con, {"view": "fav"})["total"], 0)

    def test_editar_categoria_favorito_etiquetas_nota(self):
        it = self.rs.update_reel(self.con, "A0000000001", {"category": "Humor", "favorite": True, "seen": True,
                                                            "tags": ["Probar  ", "regalo", "probar"], "user_note": "para el sabado"})
        self.assertEqual((it["category"], it["manual"], it["favorite"], it["seen"]), ("Humor", True, True, True))
        self.assertEqual(it["tags"], ["probar", "regalo"])
        self.assertEqual(self.rs.search(self.con, {"q": "sabado"})["total"], 1)   # la nota es buscable
        self.assertEqual(self.rs.search(self.con, {"tag": "regalo"})["total"], 1)
        it = self.rs.update_reel(self.con, "A0000000001", {"category": ""})       # quitar correccion
        self.assertEqual((it["category"], it["manual"]), ("Comida", False))

    def test_edicion_invalida(self):
        with self.assertRaises(self.rs.BadRequest):
            self.rs.update_reel(self.con, "A0000000001", {"category": "Inventada"})
        with self.assertRaises(self.rs.BadRequest):
            self.rs.update_reel(self.con, "NOEXISTE", {"seen": True})

    def test_estado_hecho_estrellas_y_para_hacer(self):
        self.con.execute("INSERT INTO fichas (code,what,action,value) VALUES (?,?,?,?)", ("A0000000001", "Probar algo", "probar", 2))
        self.con.execute("INSERT INTO fichas (code,what,action,value) VALUES (?,?,?,?)", ("A0000000002", "Solo de referencia", "referencia", 2))
        self.con.commit()
        s = self.rs.search
        self.assertEqual([i["code"] for i in s(self.con, {"view": "todo"})["items"]], ["A0000000001"])
        it = self.rs.update_reel(self.con, "A0000000001", {"todo": "hecho"})
        self.assertEqual(it["todo"], "hecho")
        self.assertEqual(s(self.con, {"view": "todo"})["total"], 0)               # lo hecho sale de "Para hacer"
        it = self.rs.update_reel(self.con, "A0000000002", {"value": 3, "action": "leer"})
        self.assertEqual((it["ficha"]["value"], it["ficha"]["action"]), (3, "leer"))
        self.assertEqual([i["code"] for i in s(self.con, {"view": "todo"})["items"]], ["A0000000002"])
        for bad in ({"value": 7}, {"action": "borrar"}, {"todo": "quiza"}):
            with self.assertRaises(self.rs.BadRequest):
                self.rs.update_reel(self.con, "A0000000002", bad)
        with self.assertRaises(self.rs.BadRequest):                                  # A0000000003 no tiene ficha
            self.rs.update_reel(self.con, "A0000000003", {"value": 2})

    def test_agrupar_buscar_por_codigo_y_parecidos(self):
        for code, tools in (("A0000000001", "Remotion, Claude Code"), ("A0000000002", "Remotion"), ("A0000000003", "Claude Code")):
            self.con.execute("INSERT INTO fichas (code,what,action,tools,value) VALUES (?,?,?,?,?)", (code, "ficha " + code, "probar", tools, 2))
        self.con.commit()
        self.rs.fts_rebuild(self.con)
        r = self.rs.search(self.con, {"view": "all", "group": "cat"})
        cats = [i["group"] for i in r["items"]]
        self.assertEqual(cats, sorted(cats, key=str.lower))                       # llegan ordenados por grupo
        self.assertEqual(sum(r["groups"].values()), 3)
        self.assertEqual(self.rs.search(self.con, {"view": "all", "group": "inventado"})["total"], 3)  # grupo desconocido: se ignora
        self.assertEqual([i["code"] for i in self.rs.search(self.con, {"q": "A0000000002", "view": "all"})["items"]], ["A0000000002"])
        rel = self.rs.related(self.con, "A0000000001")["items"]
        self.assertEqual([x["code"] for x in rel], ["A0000000002"])               # 'Claude Code' es herramienta base: no empareja
        self.assertEqual(self.rs.related(self.con, "A0000000003")["items"], [])

    def test_acciones_en_bloque(self):
        r = self.rs.bulk_update(self.con, {"codes": ["A0000000001", "A0000000002", "NOEXISTE"], "change": {"add_tag": "Regalo", "category": "Humor"}})
        self.assertEqual(r["changed"], 2)
        self.assertEqual(self.rs.search(self.con, {"tag": "regalo"})["total"], 2)
        self.assertEqual(self.rs.search(self.con, {"cat": "Humor"})["total"], 2)
        for bad in ({"codes": [], "change": {"seen": True}}, {"codes": ["A0000000001"], "change": {"borrar": 1}},
                    {"codes": ["A0000000001"], "change": {}}, {"codes": "A0000000001", "change": {"seen": True}}):
            with self.assertRaises(self.rs.BadRequest):
                self.rs.bulk_update(self.con, bad)

    def test_fichas_en_busqueda_y_vistas(self):
        self.con.execute("INSERT INTO fichas (code,what,use,action,tools,project,value) VALUES (?,?,?,?,?,?,?)",
                         ("A0000000001", "Plugin para detallar partes", "Mejora tus modelos", "probar", "Blender, Roblox Studio", "Roblox", 2))
        self.con.execute("INSERT INTO fichas (code,what,action,value) VALUES (?,?,?,?)", ("A0000000002", "Humor", "nada", 0))
        self.con.commit()
        self.rs.fts_rebuild(self.con)
        self.assertEqual(self.rs.search(self.con, {"q": "plugin detallar"})["total"], 1)   # el texto de la ficha es buscable
        u = self.rs.search(self.con, {"view": "useful"})
        self.assertEqual([i["code"] for i in u["items"]], ["A0000000001"])
        self.assertEqual([t["name"] for t in u["items"][0]["ficha"]["tools"]], ["Blender", "Roblox Studio"])
        # veredicto de herramienta: se guarda, filtra y no lo pisa reimportar la info
        k = reels.tool_key("Roblox Studio")
        self.rs.update_tool(self.con, k, {"status": "instalado", "name": "Roblox Studio"})
        self.assertEqual(self.rs.search(self.con, {"toolstatus": "instalado"})["total"], 1)
        self.assertEqual(self.rs.search(self.con, {"toolstatus": "no_sirve"})["total"], 0)
        with self.assertRaises(self.rs.BadRequest):
            self.rs.update_tool(self.con, k, {"status": "quizas"})
        self.con.execute("UPDATE herramientas SET url='https://github.com/x/y', info='i' WHERE key=?", (k,))
        t = self.rs.search(self.con, {"view": "useful"})["items"][0]["ficha"]["tools"][1]
        self.assertEqual((t["status"], t["url"]), ("instalado", "https://github.com/x/y"))
        self.assertEqual(self.rs.search(self.con, {"view": "mine"})["total"], 1)
        self.assertEqual(self.rs.search(self.con, {"action": "nada"})["total"], 1)
        self.assertEqual(self.rs.search(self.con, {"sort": "value"})["items"][0]["code"], "A0000000001")
        m = self.rs.meta(self.con)
        self.assertEqual((m["useful"], m["mine"]), (1, 1))

    def test_rendimiento_1000_reels_menos_de_200ms(self):
        import time
        for i in range(1000):
            c = f"S{i:010d}"
            self.con.execute("INSERT INTO reels (code,url,kind,saved_at,caption,uploader) VALUES (?,?,?,?,?,?)",
                             (c, f"https://www.instagram.com/reel/{c}/", "reel", "2026-01-01", f"reel numero {i} sobre pasta receta gym fitness claude", f"user{i % 50}"))
        self.con.commit()
        self.rs.fts_rebuild(self.con)
        t = time.perf_counter()
        r = self.rs.search(self.con, {"q": "pasta fitness", "size": 40})
        dt = time.perf_counter() - t
        self.assertGreaterEqual(r["total"], 1000)
        self.assertLess(dt, 0.2, f"busqueda tardo {dt:.3f}s")

    def test_no_se_pueden_abrir_dos_servidores_en_el_mismo_puerto(self):
        a = self.rs.make_server(8820)
        try:
            b = self.rs.make_server(a.server_address[1])  # puerto ocupado -> debe elegir otro
            try:
                self.assertNotEqual(a.server_address[1], b.server_address[1])
            finally:
                b.server_close()
        finally:
            a.server_close()

    def test_http_real_seguridad_y_api(self):
        import http.client
        srv = self.rs.make_server(8800)
        port = srv.server_address[1]
        threading_ = __import__("threading")
        th = threading_.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            def req(method, path, body=None, headers=None):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                h = dict(headers or {})
                if body is not None:
                    h.setdefault("Content-Type", "application/json")
                c.request(method, path, json.dumps(body) if body is not None else None, h)
                r = c.getresponse()
                return r.status, r.read()
            st, _ = req("GET", "/")
            self.assertEqual(st, 200)
            st, data = req("GET", "/api/reels?q=pasta")
            self.assertEqual((st, json.loads(data)["total"]), (200, 1))
            st, _ = req("GET", "/api/reels", headers={"Host": "evil.example.com"})
            self.assertEqual(st, 403)                                   # DNS rebinding
            st, _ = req("POST", "/api/reel/A0000000001", {"seen": True}, {"Origin": "https://evil.example.com"})
            self.assertEqual(st, 403)                                   # CSRF desde otra web
            st, _ = req("POST", "/api/reel/A0000000001", {"seen": True}, {"Content-Type": "text/plain"})
            self.assertEqual(st, 415)
            st, data = req("POST", "/api/reel/A0000000001", {"seen": True}, {"Origin": f"http://127.0.0.1:{port}"})
            self.assertEqual((st, json.loads(data)["seen"]), (200, True))
            st, _ = req("GET", "/etc/passwd")
            self.assertEqual(st, 404)
        finally:
            srv.shutdown()
            srv.server_close()


class TestAudio(unittest.TestCase):
    """El modulo de audio con un yt-dlp y un whisper FALSOS: no toca la red."""

    def setUp(self):
        import reels_media
        self.rm = reels_media
        self.rm._decode_audio = lambda path: b""  # los audios de prueba son falsos: no llamar a ffmpeg
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        reels._CAT_RE = None
        self.sleeps = []
        self.rm.SLEEP = self.sleeps.append
        self.calls = []
        self.script = {}                       # code -> (returncode, stderr)
        self.rm.run_ytdlp = self.fake_ytdlp
        self.con = reels.db()
        for i in range(8):
            c = f"R{i:010d}"
            self.con.execute("INSERT INTO reels (code,url,kind,saved_at,caption,category) VALUES (?,?,?,?,?,?)",
                             (c, f"https://www.instagram.com/reel/{c}/", "reel", f"2026-01-0{i + 1}", "Comment LINK and I'll send it", "IA y desarrollo"))
        self.con.commit()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def fake_ytdlp(self, url, outtmpl):
        import subprocess
        code = url.rstrip("/").split("/")[-1]
        self.calls.append(code)
        rc, err = self.script.get(code, (0, ""))
        if rc == 0:
            Path(outtmpl.replace("%(ext)s", "m4a")).write_bytes(b"audio")
        return subprocess.CompletedProcess([], rc, "", err)

    def args(self, **kw):
        d = dict(limit=20, category=None, weak=False, daily_cap=100, sleep_min=8, sleep_max=18, batch=10,
                 batch_pause_min=120, batch_pause_max=240, dry_run=False, status=False)
        d.update(kw)
        return argparse.Namespace(**d)

    def status(self, code):
        return self.con.execute("SELECT audio_status FROM reels WHERE code=?", (code,)).fetchone()[0]

    def test_sin_pista_de_audio_pasa_a_fotogramas(self):
        self.assertEqual(self.rm.classify_error("ERROR: Requested format is not available"), "silent")
        self.script["R0000000000"] = (1, "ERROR: Requested format is not available")
        self.rm.cmd_audio(self.args(limit=1))
        self.assertEqual(self.status("R0000000000"), "no_speech")

    def test_fotogramas_solo_de_reels_sin_voz_y_no_se_repiten(self):
        import subprocess
        self.con.execute("UPDATE reels SET audio_status='no_speech' WHERE code IN ('R0000000000','R0000000001')")
        self.con.commit()
        seen = []

        def fake_video(url, outtmpl):
            seen.append(url.rstrip("/").split("/")[-1])
            Path(outtmpl.replace("%(ext)s", "mp4")).write_bytes(b"video")
            return subprocess.CompletedProcess([], 0, "", "")

        def fake_sheets(video, outdir, n=12):
            (outdir / "sheet1.jpg").write_bytes(b"jpg")
            return [outdir / "sheet1.jpg"]

        self.rm.run_ytdlp_video, self.rm.make_sheets = fake_video, fake_sheets
        a = self.args(frames=12, pending=False)
        self.rm.cmd_frames(a)
        self.assertEqual(sorted(seen), ["R0000000000", "R0000000001"])
        st = dict(self.con.execute("SELECT code, frames_status FROM reels WHERE frames_status!=''").fetchall())
        self.assertEqual(st, {"R0000000000": "ok", "R0000000001": "ok"})
        d = self.rm.frames_dir() / "R0000000000"
        self.assertTrue((d / "sheet1.jpg").exists())
        self.assertFalse(list(d.glob("v.*")))  # el video no se guarda
        self.rm.cmd_frames(a)
        self.assertEqual(len(seen), 2)  # lo ya hecho no se repite

    def test_clasifica_errores(self):
        ce = self.rm.classify_error
        self.assertEqual(ce("ERROR: Instagram sent an empty media response. Check if this post is accessible; login required"), "blocked")
        self.assertEqual(ce("HTTP Error 429: Too Many Requests"), "blocked")
        self.assertEqual(ce("ERROR: [Instagram] X: Video unavailable"), "dead")
        self.assertEqual(ce("There is no video in this post"), "not_video")
        self.assertEqual(ce("timeout: yt-dlp tardo mas de 150s"), "transient")

    def test_baja_y_reanuda_sin_repetir(self):
        self.rm.cmd_audio(self.args(limit=3))
        self.assertEqual(len(self.calls), 3)
        self.rm.cmd_audio(self.args(limit=3))
        self.assertEqual(len(set(self.calls)), 6)          # los 3 ya bajados no se piden otra vez

    def test_pausas_entre_peticiones_y_pausa_larga_por_lote(self):
        self.rm.cmd_audio(self.args(limit=4, batch=2))
        self.assertEqual(len(self.sleeps), 3)              # entre 4 reels hay 3 pausas
        self.assertTrue(all(8 <= s <= 18 for s in (self.sleeps[0], self.sleeps[2])))
        self.assertTrue(120 <= self.sleeps[1] <= 240)      # tras el reel 2: pausa larga

    def test_bloqueo_frena_todo_y_no_marca_el_reel_como_muerto(self):
        order = [r[0] for r in self.con.execute("SELECT code FROM reels ORDER BY length(caption), saved_at")]
        for c in order[1:]:                                # Instagram bloquea desde el 2o en adelante
            self.script[c] = (1, "ERROR: login required, rate-limit reached")
        res = self.rm.cmd_audio(self.args())
        self.assertTrue(res["blocked"])
        self.assertEqual(len(self.calls), 3)               # el 2o se salta, el 3o confirma el bloqueo y para
        self.assertEqual(self.status(order[1]), "")        # sigue pendiente: se podra reintentar
        self.assertEqual(self.status(order[0]), "ok")

    def test_un_reel_nuevo_que_pide_login_no_frena_la_cola(self):
        order = [r[0] for r in self.con.execute("SELECT code FROM reels ORDER BY length(caption), saved_at")]
        self.script[order[1]] = (1, "ERROR: Instagram sent an empty media response. Check if this post is accessible")
        res = self.rm.cmd_audio(self.args())
        self.assertFalse(res["blocked"])
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(len(self.calls), len(order))      # siguio con todos

    def _ya_fallo(self, code):
        self.con.execute("UPDATE reels SET audio_tries=1 WHERE code=?", (code,))
        self.con.commit()

    def test_reel_que_ya_fallo_va_al_final_de_la_cola(self):
        order = [r[0] for r in self.con.execute("SELECT code FROM reels ORDER BY length(caption), saved_at")]
        self._ya_fallo(order[0])
        self.rm.cmd_audio(self.args(limit=3))
        self.assertNotIn(order[0], self.calls)             # los nuevos primero
        self.assertEqual(self.calls, order[1:4])

    def test_reel_que_vuelve_a_fallar_se_salta_sin_frenar_la_cola(self):
        order = [r[0] for r in self.con.execute("SELECT code FROM reels ORDER BY length(caption), saved_at")]
        bad = order[0]
        self._ya_fallo(bad)
        self.script[bad] = (1, "ERROR: Instagram sent an empty media response. Check if this post is accessible")
        n = len(order)
        res = self.rm.cmd_audio(self.args(limit=0))
        self.assertFalse(res["blocked"])                   # no es un bloqueo general
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(self.calls[-1], bad)              # se probo el ultimo
        self.assertEqual(len(self.calls), n)
        self.assertEqual(self.status(bad), "")             # sigue pendiente (hasta 3 intentos)
        self.assertEqual(self.con.execute("SELECT audio_tries FROM reels WHERE code=?", (bad,)).fetchone()[0], 2)

    def test_dos_fallos_seguidos_si_son_bloqueo(self):
        order = [r[0] for r in self.con.execute("SELECT code FROM reels ORDER BY length(caption), saved_at")]
        for c in order:                                    # Instagram bloquea todo
            self.script[c] = (1, "HTTP Error 429: Too Many Requests")
        res = self.rm.cmd_audio(self.args(limit=0))
        self.assertTrue(res["blocked"])
        self.assertEqual(len(self.calls), 2)               # salta el 1o, el 2o tambien falla: para

    def test_reel_borrado_no_se_reintenta(self):
        order = [r[0] for r in self.con.execute("SELECT code FROM reels ORDER BY length(caption), saved_at")]
        self.script[order[0]] = (1, "ERROR: Video unavailable")
        self.rm.cmd_audio(self.args(limit=2))
        self.assertEqual(self.status(order[0]), "dead")
        self.calls.clear()
        self.rm.cmd_audio(self.args(limit=8))
        self.assertNotIn(order[0], self.calls)

    def test_tres_errores_temporales_pausan_y_cinco_abortan(self):
        for c in [r[0] for r in self.con.execute("SELECT code FROM reels")]:
            self.script[c] = (1, "timeout: yt-dlp tardo mas de 150s")
        self.rm.cmd_audio(self.args())
        self.assertEqual(len(self.calls), 5)               # aborta al 5o error seguido
        self.assertIn(15 * 60, self.sleeps)                # y antes hizo la pausa de 15 min

    def test_tope_diario(self):
        self.rm.cmd_audio(self.args(daily_cap=2))
        self.assertEqual(len(self.calls), 2)
        self.rm.cmd_audio(self.args(daily_cap=2))
        self.assertEqual(len(self.calls), 2)               # hoy ya no queda cupo

    def test_dry_run_no_toca_la_red(self):
        self.rm.cmd_audio(self.args(dry_run=True))
        self.assertEqual(self.calls, [])

    def test_filtros_weak_y_categoria(self):
        self.con.execute("UPDATE reels SET caption='Una explicacion larga y util con muchos detalles concretos sobre como configurar la API paso a paso y por que' WHERE code='R0000000000'")
        self.con.execute("UPDATE reels SET category='Comida' WHERE code='R0000000001'")
        self.con.commit()
        self.rm.cmd_audio(self.args(weak=True, category="IA y desarrollo"))
        self.assertNotIn("R0000000000", self.calls)        # caption con contenido: no hace falta el audio
        self.assertNotIn("R0000000001", self.calls)        # otra categoria
        self.assertEqual(len(self.calls), 6)

    def test_transcribe_guarda_texto_borra_audio_y_reclasifica(self):
        self.rm.cmd_audio(self.args(limit=2))
        done = sorted(self.calls)

        class Seg:
            def __init__(self, t): self.text = t
        class Info:
            language = "es"
        class FakeModel:
            def transcribe(self, path, beam_size, vad_filter):
                return [Seg("hoy vamos a hacer una receta de pasta"), Seg("con tomate y ingredientes frescos")], Info()
        self.rm.cmd_transcribe(argparse.Namespace(model="base", beam=2, limit=0, keep_audio=False), model=FakeModel())
        r = self.con.execute("SELECT * FROM reels WHERE code=?", (done[0],)).fetchone()
        self.assertEqual((r["audio_status"], r["transcript_lang"]), ("done", "es"))
        self.assertIn("receta de pasta", r["transcript"])
        self.assertEqual(r["category"], "Comida")           # la transcripcion mejoro la categoria
        self.assertEqual(list(self.rm.audio_dir().glob("*.m4a")), [])   # audio borrado

    def test_transcribe_sin_voz(self):
        self.rm.cmd_audio(self.args(limit=1))

        class Info:
            language = "en"
        class Silent:
            def transcribe(self, path, beam_size, vad_filter):
                return [], Info()
        self.rm.cmd_transcribe(argparse.Namespace(model="base", beam=2, limit=0, keep_audio=False), model=Silent())
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM reels WHERE audio_status='no_speech'").fetchone()[0], 1)

    def test_fetch_antiguo_esta_bloqueado(self):
        with self.assertRaises(SystemExit):
            reels.cmd_fetch(argparse.Namespace(force_old=False))


class TestAnadirPorEnlace(unittest.TestCase):
    """Anadir enlaces y procesarlos de punta a punta con yt-dlp, whisper y ffmpeg FALSOS."""

    def setUp(self):
        import subprocess
        import reels_media
        import reels_queue
        self.rm, self.rq = reels_media, reels_queue
        self.rm._decode_audio = lambda path: b""
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        reels._CAT_RE = None
        self.rm.SLEEP = lambda s: None
        self.rq._META_TRIED.clear()
        self.rq.fetch_meta = lambda con, code, url: False
        self.script = {}

        def fake_audio(url, outtmpl):
            code = url.rstrip("/").split("/")[-1]
            rc, err = self.script.get(code, (0, ""))
            if rc == 0:
                Path(outtmpl.replace("%(ext)s", "m4a")).write_bytes(b"a")
            return subprocess.CompletedProcess([], rc, "", err)

        def fake_video(url, outtmpl):
            Path(outtmpl.replace("%(ext)s", "mp4")).write_bytes(b"v")
            return subprocess.CompletedProcess([], 0, "", "")

        def fake_sheets(video, outdir, n=12):
            (outdir / "sheet1.jpg").write_bytes(b"j")
            return [outdir / "sheet1.jpg"]

        class Info:
            language = "es"

        class Model:
            def transcribe(s, path, beam_size, vad_filter):
                class Seg:
                    text = "texto largo de prueba sobre claude code y skills" if "VOZ" in str(path) else ""
                return [Seg()], Info()

        self.rm.run_ytdlp, self.rm.run_ytdlp_video, self.rm.make_sheets = fake_audio, fake_video, fake_sheets
        self.rm.load_model = lambda name: Model()

    def tearDown(self):
        self.tmp.cleanup()

    def test_extrae_enlaces_sin_repetir_y_con_texto_alrededor(self):
        t = "mira https://www.instagram.com/reel/AAAAAAAAAAA/?igsh=x y https://instagram.com/reels/BBBBBBBBBBB y otra vez https://www.instagram.com/reel/AAAAAAAAAAA/ y https://example.com"
        self.assertEqual(self.rq.extract_urls(t), ["https://www.instagram.com/reel/AAAAAAAAAAA/", "https://www.instagram.com/reel/BBBBBBBBBBB/"])

    def test_anadir_no_duplica_y_marca_origen_manual(self):
        con = reels.db()
        r1 = self.rq.add_links(con, "https://www.instagram.com/reel/AAAAAAAAAAA/")
        r2 = self.rq.add_links(con, "https://www.instagram.com/reel/AAAAAAAAAAA/")
        self.assertEqual([a["new"] for a in r1 + r2], [True, False])
        self.assertEqual(con.execute("SELECT COUNT(*), MIN(source) FROM reels").fetchone()[:], (1, "manual"))

    def test_sin_voz_termina_en_fotogramas(self):
        con = reels.db()
        self.rq.add_links(con, "https://www.instagram.com/reel/AAAAAAAAAAA/")
        res = self.rq.process(["AAAAAAAAAAA"])
        self.assertFalse(res["blocked"])
        row = con.execute("SELECT * FROM reels WHERE code='AAAAAAAAAAA'").fetchone()
        self.assertEqual(row["frames_status"], "ok")
        self.assertEqual(self.rq.state_of(row, False), "fotogramas listos (ficha pendiente)")

    def test_bloqueo_detiene_y_deja_pendiente(self):
        con = reels.db()
        self.rq.add_links(con, "https://www.instagram.com/reel/AAAAAAAAAAA/")
        self.script["AAAAAAAAAAA"] = (1, "ERROR: login required; rate-limit")
        res = self.rq.process(["AAAAAAAAAAA"])
        self.assertTrue(res["blocked"])
        row = con.execute("SELECT * FROM reels WHERE code='AAAAAAAAAAA'").fetchone()
        self.assertEqual(self.rq.state_of(row, False), "en cola")  # se reintentara

    def test_estados(self):
        con = reels.db()
        self.rq.add_links(con, "https://www.instagram.com/reel/AAAAAAAAAAA/")
        row = con.execute("SELECT * FROM reels").fetchone()
        self.assertEqual(self.rq.state_of(row, False), "en cola")
        self.assertEqual(self.rq.state_of(row, True), "listo")


class TestLote(unittest.TestCase):
    def setUp(self):
        import reels_lote
        self.rl = reels_lote
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        reels.HERE = root
        reels.DB_PATH = root / "reels.db"
        reels._CAT_RE = None
        self.con = reels.db()
        ins = "INSERT INTO reels (code,url,kind,source,saved_at,caption,category,transcript) VALUES (?,?,?,?,?,?,?,?)"
        self.con.execute(ins, ("AAAAAAAAAAA", "u", "reel", "guardados", "2026-01-01", "x", "IA y negocio", "texto largo de la voz " * 5))
        self.con.execute(ins, ("BBBBBBBBBBB", "u", "reel", "manual", "2026-01-02", "", "IA y negocio", "otra voz " * 10))
        self.con.execute(ins, ("CCCCCCCCCCC", "u", "reel", "guardados", "2026-01-03", "Comment LINK and I'll send it", "IA y negocio", ""))
        self.con.execute("INSERT INTO fichas (code,what,tools,action,value,src) VALUES ('AAAAAAAAAAA','a','Zzz Tool','probar',2,'transcript')")
        self.con.commit()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_lote_pone_primero_los_manuales_y_salta_los_sin_contenido(self):
        info = self.rl.build(self.con, 10)
        self.assertEqual(info["batch"], 1)          # AAAA ya tiene ficha; CCCC es gancho vacio -> se marca 'nada' sola
        md = Path(info["file"]).read_text(encoding="utf-8")
        self.assertIn("## BBBBBBBBBBB", md)
        self.assertNotIn("## CCCCCCCCCCC", md)
        self.assertIn("Zzz Tool", md)                 # herramienta mencionada sin info
        self.assertEqual(self.con.execute("SELECT action FROM fichas WHERE code='CCCCCCCCCCC'").fetchone()[0], "nada")


class TestAuto(TestAudio):
    test_sin_pista_de_audio_pasa_a_fotogramas = test_fotogramas_solo_de_reels_sin_voz_y_no_se_repiten = None
    def test_auto_espera_bloqueo_y_termina(self):
        self.rm.run_ytdlp_video = lambda url, o: __import__("subprocess").CompletedProcess([], 0, "", "")
        self.rm.load_model = lambda name: type("M", (), {"transcribe": lambda s, p, beam_size, vad_filter: ([type("S", (), {"text": "hola " * 10})()], type("I", (), {"language": "es"})())})()
        for c in [r[0] for r in self.con.execute("SELECT code FROM reels")]:
            self.script[c] = (1, "ERROR: login required; rate-limit")          # primer intento: bloqueo en todos
        a = argparse.Namespace(categories=["IA y desarrollo"], limit=3, block_wait=3, max_blocks=4, frames=12, daily_cap=100,
                               sleep_min=8, sleep_max=18, batch=10, batch_pause_min=1, batch_pause_max=2, model="base", beam=2, keep_audio=False)
        self.rm.SLEEP = lambda sec: (self.sleeps.append(sec), self.script.clear() if sec == 3 * 3600 else None)   # tras esperar, el bloqueo se levanta
        self.rm.cmd_auto(a)
        self.assertIn(3 * 3600, self.sleeps)                      # espero 3 h tras el bloqueo
        left = self.con.execute("SELECT COUNT(*) FROM reels WHERE COALESCE(audio_status,'') IN ('','transient')").fetchone()[0]
        self.assertEqual(left, 0)                                  # al reintentar, todo se baja y termina


class TestIdioma(unittest.TestCase):
    def setUp(self):
        self.prev = dict(i18n._cache)
        self.env = os.environ.get("REELS_LANG")

    def tearDown(self):
        os.environ["REELS_LANG"] = self.env
        i18n._cache.update(self.prev)

    def use(self, code):
        os.environ["REELS_LANG"] = code
        i18n._cache.update(lang=None, cat=None)

    def test_espanol_devuelve_la_clave_y_formatea(self):
        self.use("es")
        self.assertEqual(i18n._("Otros"), "Otros")
        self.assertEqual(i18n._("Idioma no soportado: {c}. Opciones: {o}", c="xx", o="en"), "Idioma no soportado: xx. Opciones: en")

    def test_ingles_traduce_y_cae_al_espanol_si_falta(self):
        self.use("en")
        self.assertEqual(i18n._("Otros"), "Other")
        self.assertEqual(i18n._("texto que nadie tradujo"), "texto que nadie tradujo")

    def test_idioma_invalido_cae_al_ingles(self):
        self.use("fr")
        with tempfile.TemporaryDirectory() as d:
            old = i18n.HERE
            i18n.HERE = Path(d)
            try:
                i18n._cache.update(lang=None, cat=None)
                self.assertEqual(i18n.get_lang(), "en")
            finally:
                i18n.HERE = old

    def test_categorias_de_fabrica_en_ingles(self):
        self.use("en")
        names = list(reels.default_categories())
        self.assertIn("Food", names)
        self.assertNotIn("Comida", names)

    def test_alias_de_acciones_en_ingles(self):
        self.assertEqual(set(reels.ACTION_ALIASES.values()), set(reels.ACTIONS))

    def test_todo_texto_tiene_traduccion(self):
        import check_i18n
        self.assertEqual(check_i18n.main(), 0)
