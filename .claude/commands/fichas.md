---
description: Write the fichas for pending reels (semi-automatic batch)
---

Prepare and process a batch of reel fichas:

1. Run `python reels.py lote --limit 15` (if the user passes a number or category, use them: $ARGUMENTS).
2. Read `datos/lote/lote.md` and the fichas guide it names (`FICHAS.md` or `FICHAS.es.md`, depending on the active language).
3. For each reel in the batch, write its ficha in the language the batch states; for reels without voice, read the frame sheets with the image-reading tool.
4. Save the fichas in the `.jsonl` the batch points to and import them with `python reels.py fichas --import`.
5. Look up on the web the tools without info, write their `.jsonl` and import it with `python reels.py tools --import`.
6. Summarize for the user (in the user's language): how many fichas, which reels stand out (action try / value 3), which tools were left without a link and how many reels are still pending.

Do not change code. Do not invent data or links.
