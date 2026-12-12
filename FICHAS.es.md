# Como escribir las fichas

> Idioma: esta es la guia en espanol (`FICHAS.es.md`). English version: `FICHAS.md`. Cambia el idioma con `python reels.py lang es|en`.

Una **ficha** es el resumen util de un reel guardado: lo que el usuario necesita saber sin volver a verlo.
Las escribe Claude Code (con la suscripcion del usuario) a partir de un lote preparado con `python reels.py lote`.

## Formato: un JSON por linea (.jsonl)

```json
{"code": "DeCZn6JMmYf", "what": "...", "use": "...", "action": "probar", "tools": ["Claude Code"], "project": "Desarrollo software", "value": 2}
```

- `code`: el codigo del reel tal como aparece en el lote.
- `what` (max ~900 caracteres): que dice o muestra el reel, concreto: nombres de herramientas, cifras, pasos. Sin relleno ni
  "este video habla de". Si algo no se entiende (nombre mal transcrito), dilo: "(el nombre se entiende mal en el audio)".
  Si lo leiste en pantalla (reel sin voz), dilo: "(visto en pantalla)". No inventes nada que no este en la voz, el caption o las laminas.
- `use` (max ~400): para que le sirve al usuario y que hacer primero. Una o dos frases, practico.
- `action`: `probar` (hay algo que instalar o ejecutar), `leer` (contenido para leer o ver con calma), `inspiracion`,
  `referencia` (guardar por si acaso) o `nada` (sin valor: gancho vacio, humo, repetido).
- `tools`: lista de herramientas, skills, repos o servicios que menciona, con el nombre propio escrito siempre igual
  (reutiliza la lista que trae el lote). Sin plataformas genericas salvo que sean el tema.
- `project`: uno de los proyectos del usuario (los lista el lote) o `""` si no encaja. No fuerces: comida, fe, fitness, etc. van vacios.
- `value` 0-3: 0 = humo o nada util, 1 = marginal, 2 = util, 3 = muy util o accionable ya.

## Criterios

- Se honesto con el valor: muchos reels son hype (listas de repos por estrellas, "comenta X y te lo mando"). Dilo en `what`/`use` y baja `value`.
- Clipping, YouTube, Shorts y reels como creacion de contenido cuentan como IA y negocio, lleve IA o no (lo decide el clasificador, no la ficha).
- Escribe en el idioma del usuario (espanol), sin emojis.

## Nivel de detalle (obligatorio para value 2 o 3)

Una ficha de valor 2 o 3 NO puede quedarse en una linea. Debe permitir actuar sin volver a ver el reel:

- **Nombres exactos** de cada herramienta, repo, web o comando, y si el nombre se entiende mal, dilo.
- **Pasos en orden** (1, 2, 3...) si el reel ensena un proceso, con los ajustes, atajos o cifras que menciona.
- **Cifras y afirmaciones comprobables** tal como las dice el reel; marca las que son promesa del autor sin verificar.
- En `use`: que hacer primero, con que archivo, enlace o comando empezar.
- Si el reel solo tiene caption (sin voz ni fotogramas) y por eso la ficha es corta, **dilo al final de `what`**: "(solo caption: sin audio ni fotogramas)". Asi se sabe que hay que mejorarla cuando haya audio.
- Una ficha corta es correcta solo si el reel de verdad no tiene contenido (musica, anuncio, meme): entonces value 0 o 1.

## Herramientas nuevas

Al final del lote hay "Herramientas sin info". Para cada una busca en la web su pagina o repo oficial y escribe
`{"name": "...", "url": "https://...", "info": "1-2 frases: que hace, como se instala o usa, licencia/precio si se sabe"}`
en el `.jsonl` de herramientas y se importa con `python reels.py tools --import RUTA`.
Si no encuentras nada fiable, **no la incluyas** y dilo en tu resumen final (no inventes enlaces).
