# How to write the fichas

> Language: this is the English guide (`FICHAS.md`). Spanish version: `FICHAS.es.md`. Switch language with `python reels.py lang en|es`.

A **ficha** is the useful summary of a saved reel: what the user needs to know without watching it again.
Claude Code writes them (using the user's own subscription) from a batch prepared with `python reels.py lote`.

## Format: one JSON per line (.jsonl)

```json
{"code": "DeCZn6JMmYf", "what": "...", "use": "...", "action": "try", "tools": ["Claude Code"], "project": "Software development", "value": 2}
```

- `code`: the reel code exactly as it appears in the batch.
- `what` (max ~900 characters): what the reel says or shows, concretely: tool names, figures, steps. No filler and no
  "this video talks about". If something is unclear (a misheard name), say so: "(the name is hard to understand in the audio)".
  If you read it on screen (reel without voice), say so: "(seen on screen)". Do not invent anything that is not in the voice, the caption or the sheets.
- `use` (max ~400): what it is good for to the user and what to do first. One or two practical sentences.
- `action`: `try` (there is something to install or run), `read` (content to read or watch calmly), `inspiration`,
  `reference` (keep just in case) or `none` (no value: empty hook, hype, duplicate). The Spanish values (`probar`, `leer`,
  `inspiracion`, `referencia`, `nada`) are also valid and are treated the same.
- `tools`: list of tools, skills, repos or services it mentions, with the proper name always spelled the same way
  (reuse the list that comes with the batch). No generic platforms unless they are the topic.
- `project`: one of the user's projects (the batch lists them) or `""` if none fits. Do not force it: food, faith, fitness, etc. stay empty.
- `value` 0-3: 0 = hype or nothing useful, 1 = marginal, 2 = useful, 3 = very useful or actionable right away.

## Criteria

- Be honest about the value: many reels are hype (lists of repos by stars, "comment X and I'll send it to you"). Say so in `what`/`use` and lower `value`.
- Clipping, YouTube, Shorts and reels as content creation count as AI and business, with or without AI in them (the classifier decides that, not the ficha).
- Write in English, without emojis.

## Level of detail (mandatory for value 2 or 3)

A ficha with value 2 or 3 must NOT stop at one line. It must let the user act without watching the reel again:

- **Exact names** of every tool, repo, website or command, and if the name is hard to understand, say so.
- **Steps in order** (1, 2, 3...) if the reel teaches a process, with the settings, shortcuts or figures it mentions.
- **Verifiable figures and claims** as the reel states them; mark the ones that are the author's unverified promise.
- In `use`: what to do first, with which file, link or command to start.
- If the reel only has a caption (no voice or frames) and the ficha is short for that reason, **say so at the end of `what`**: "(only caption: no audio or frames)". That way it is clear it needs improving once audio is available.
- A short ficha is correct only when the reel truly has no content (music, ad, meme): then value 0 or 1.

## New tools

At the end of the batch there is a "Tools without info" section. For each one, look up its official page or repo on the web and write
`{"name": "...", "url": "https://...", "info": "1-2 sentences: what it does, how to install or use it, license/price if known"}`
in the tools `.jsonl`, and import it with `python reels.py tools --import PATH`.
If you find nothing reliable, **do not include it** and say so in your final summary (do not invent links).
