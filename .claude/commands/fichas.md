---
description: Escribe las fichas de los reels pendientes (lote semiautomatico)
---

Prepara y procesa un lote de fichas de reels:

1. Ejecuta `python reels.py lote --limit 15` (si el usuario pasa un numero o categoria, usalos: $ARGUMENTS).
2. Lee `FICHAS.md` y `datos/lote/lote.md`.
3. Para cada reel del lote, escribe su ficha; en los reels sin voz, lee las laminas con la herramienta de leer imagenes.
4. Guarda las fichas en el `.jsonl` que indica el lote e importalas con `python reels.py fichas --import`.
5. Busca en la web las herramientas sin info, escribe su `.jsonl` e importalo con `python reels.py tools --import`.
6. Resume al usuario: cuantas fichas, que reels destacan (accion probar / valor 3), que herramientas quedaron sin enlace y cuantos reels siguen pendientes.

No cambies codigo. No inventes datos ni enlaces.
