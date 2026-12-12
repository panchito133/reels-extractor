# Reels Extractor

🌐 [English](README.md) · **Español**

Convierte los reels de Instagram que guardaste (o te pasaron por un chat) en **fichas** cortas y buscables, para no tener que volver a ver cientos de vídeos y acordarte de qué herramienta, repo o consejo valía la pena.

Todo funciona en tu propio PC. Sin claves de API ni nube: el audio se transcribe en local con `faster-whisper` y las fichas las escribe tu propia suscripción de Claude Code.

> **Idioma:** la herramienta viene en inglés por defecto. Para interfaz, ayuda y fichas en español ejecuta `python reels.py lang es` (o define `REELS_LANG=es`). El idioma se guarda en `datos/idioma.txt`.

## Qué hace

1. **Importa** tus reels guardados o los enlaces de un chat desde una exportación de datos de Instagram, un archivo JSON o un `links.txt`.
2. **Descarga solo el audio** (despacio, con pausas y espera automática si Instagram te limita) y lo **transcribe** en local. A los reels sin voz se les extraen unos fotogramas para poder leer el texto en pantalla.
3. **Clasifica** cada reel (reglas + Naive Bayes; tus correcciones manuales nunca se pisan).
4. **Escribe las fichas**: `python reels.py lote` prepara una tanda, y Claude Code la lee y escribe una ficha por reel (qué dice, qué hacer con él, herramientas mencionadas, valor de 0 a 3).
5. **Explora** todo en una interfaz web local (`python reels.py serve`), incluida la vista *Skills*: cada herramienta una sola vez, agrupada por proyecto, con su enlace, tu veredicto y una señal de "hype vs. valor real" (menciones, estrellas de GitHub, último commit).

## Capturas

Datos de demostración (reels inventados, interfaz en inglés):

![Vista de tarjetas con la cola Para hacer](docs/ui-cards.png)

![Modo triaje: una tarjeta cada vez, solo con el teclado](docs/ui-triage.png)

![Pestaña Skills: cada herramienta una vez, agrupada por proyecto, con señal de hype vs. valor](docs/ui-skills.png)

## Un paseo por la interfaz

- **Dos pestañas.** *Reels* (tus fichas) y *Skills* (cada herramienta una vez). En Reels, *Para hacer* es la cola por defecto: reels útiles que aún no has marcado como hechos o descartados.
- **Modo triaje** (`▶ Triaje` o la tecla `t`): una ficha cada vez, solo con el teclado. `d` hecho · `x` descartar · `f` favorito · `j` saltar · `k` volver · `z` deshacer. Despachar 200 reels es cosa de minutos.
- **Cada tarjeta** deja a la vista solo lo que más usas (hecho, descartar, favorito); categoría, nota, etiquetas y lo demás están en el menú `⋯`. Al marcar hecho o descartar aparece un aviso con *Deshacer*.
- **Skills** se abre en *Sin decidir*, de modo que decidir "me sirve / lo instalé / no me sirve" es una cola corta.
- **Ajustes** (`⚙`): idioma (inglés/español), tema claro/oscuro/automático y densidad cómoda/compacta. Con `?` ves todos los atajos.

## Instalar con Claude Code (sin tocar la terminal)

Si ya usas [Claude Code](https://claude.com/claude-code) (la extensión de VS Code o la aplicación), puedes pedirle que lo instale por ti. Crea una carpeta vacía donde quieras tener el proyecto, ábrela en Claude Code y pega esto:

```
Instala Reels Extractor desde https://github.com/panchito133/reels-extractor en esta carpeta.
Pasos: clona el repositorio (si no tengo git, instálalo con winget); comprueba que tengo
Python 3.10 o superior y FFmpeg (si faltan, instálalos con winget: Python.Python.3.12 y
Gyan.FFmpeg); ejecuta `python instalar.py` y comprueba que termina bien con `doctor`.
Si instalaste algo con winget, avísame de que tengo que cerrar y abrir de nuevo Claude Code
o la terminal antes de seguir. Al final dime qué tengo que hacer yo: pedir la exportación de
mis datos de Instagram (explícamela con GUIA_EXPORT.md) y cómo arrancar la interfaz.
Pide mi permiso antes de instalar nada.
```

Lo que Claude **no** puede hacer por ti: pedir la exportación de datos en tu cuenta de Instagram (llega por enlace al cabo de un rato) ni iniciar sesión por ti. El resto, sí.

Cosas que conviene saber:
- La primera vez que se transcribe audio se descarga un modelo de voz (unos cientos de MB); tarda un poco.
- Las fichas las escribe Claude Code leyendo las tandas (`/fichas`), así que necesitas Claude Code, no basta el chat normal de Claude.
- Después de instalar Python o FFmpeg con winget hay que abrir una terminal (o reiniciar Claude Code) nueva para que los encuentre. Si el instalador sigue diciendo que no encuentra FFmpeg aunque ya lo tengas, reinicia el PC: a veces el PATH apunta a una versión antigua tras una actualización de winget.

## Instalación

Necesitas Python 3.10+ y [FFmpeg](https://ffmpeg.org/) en el `PATH`. Después:

```
python instalar.py
```

Crea un `.venv`, instala todo y ejecuta una comprobación de salud (`doctor`). A partir de ahí usa el Python del entorno (`.venv\Scripts\python` en Windows, `.venv/bin/python` en el resto).

## Primeros pasos

1. Pide la exportación de tus datos de Instagram (guardados y/o mensajes, en JSON). Paso a paso en [GUIA_EXPORT.md](GUIA_EXPORT.md) ([English](EXPORT_GUIDE.md)).
2. `python reels.py import export.zip` (o prueba con datos falsos: `python reels.py import sample/`)
3. `python reels.py auto`: baja el audio despacio y lo transcribe en local, esperando a que pasen los bloqueos y el tope diario.
4. `python reels.py lote` y luego `/fichas` en Claude Code para escribir las fichas (ver [FICHAS.es.md](FICHAS.es.md)).
5. `python reels.py serve` y abre la interfaz en http://localhost:8765

Un reel suelto: `python reels.py add <enlace-del-reel>`. Una tanda manual: `python reels.py tanda --limit 10`.

## Hazlo tuyo: categorías y proyectos

- **Categorías** (el tema de cada reel): `python reels.py categories --init` crea `categorias.json` con las de fábrica. Edita nombres y palabras clave a tu gusto y ejecuta `python reels.py classify`. Tus correcciones manuales en la interfaz enseñan al clasificador.
- **Proyectos** (tus propios objetivos, una capa por encima de las categorías, opcional): copia `proyectos.ejemplo.json` a `proyectos.json` y escribe tus proyectos con sus palabras clave. Sin ese archivo simplemente no hay proyectos.

Ambos archivos están en `.gitignore`, así que tu configuración sigue siendo tuya.

## Con educación hacia Instagram

Las descargas tienen tope (150 por cada 24 h por defecto), van espaciadas y se detienen tras varios bloqueos seguidos. Si te bloquean, espera unas horas o cambia de red; no uses tu propia cuenta ni una VPN para saltártelo. No ejecutes `auto` en dos equipos a la vez.

## Privacidad

Tu base de datos, transcripciones, medios descargados y exportaciones se quedan en local y están en `.gitignore` (`*.db`, `*.csv`, `datos/`, `report.html`). No los subas.

## Tests

```
python -m unittest discover tests
```

## Licencia

[MIT](LICENSE) © Panchorus

## Estado

Proyecto personal, usado a diario por su autor. Úsalo bajo tu responsabilidad y respeta las condiciones de uso de Instagram.
