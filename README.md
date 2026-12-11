# Reels Extractor

Turn the Instagram reels you saved (or shared in a chat) into short, searchable **cards** — so you never have to rewatch hundreds of videos to remember which tool, repo or tip was worth keeping.

Everything runs on your own PC. No API keys, no cloud: audio is transcribed locally with `faster-whisper`, and the summaries ("fichas") are written by your own Claude Code subscription.

> The command-line help, the web UI and the card format are currently in **Spanish**. The tool works with reels in any language (transcription language is auto-detected).

## What it does

1. **Import** your saved reels / chat links from an Instagram data export, a JSON file or a plain `links.txt`.
2. **Download audio only** (slowly, with pauses and automatic back-off when Instagram rate-limits you) and **transcribe** it locally. Reels with no speech get a few frames extracted instead, so the on-screen text can be read.
3. **Classify** each reel (rules + Naive Bayes; your manual corrections are never overwritten).
4. **Write cards**: `python reels.py lote` prepares a batch, then Claude Code reads it and writes one card per reel (what it says, what to do with it, tools mentioned, value 0–3).
5. **Browse** them in a local web UI (`python reels.py serve`), including a *Skills* view: every tool listed once, grouped by project, with its link, your verdict, and a "hype vs. real value" signal (mentions, GitHub stars, last commit).

## Screenshots

Demo data (fake reels), UI in Spanish:

![Cards view](docs/ui-cards.png)

![Skills view: every tool once, grouped by project, with a hype-vs-value signal](docs/ui-skills.png)

## Install

You need Python 3.10+ and [FFmpeg](https://ffmpeg.org/) on your `PATH`. Then:

```
python instalar.py
```

It creates a `.venv`, installs everything and runs a health check (`doctor`). From then on use the venv's Python (`.venv\Scripts\python` on Windows, `.venv/bin/python` elsewhere).

## Quick start

1. Request your Instagram data export (saved posts and/or messages, JSON) — step-by-step in [GUIA_EXPORT.md](GUIA_EXPORT.md) (Spanish).
2. `python reels.py import export.zip` (or try the fake data: `python reels.py import sample/`)
3. `python reels.py auto` — downloads audio slowly and transcribes it locally, waiting out blocks and the daily cap
4. `python reels.py lote` then run `/fichas` in Claude Code to write the cards (see [FICHAS.md](FICHAS.md))
5. `python reels.py serve` — open the UI at http://localhost:8765

Single reels: `python reels.py add <reel-link>`. One manual batch: `python reels.py tanda --limit 10`.

## Make it yours: categories and projects

- **Categories** (topic of each reel): `python reels.py categories --init` creates `categorias.json` with the factory ones. Edit the names and keywords as you like, then `python reels.py classify`. Your manual corrections in the UI teach the classifier.
- **Projects** (your own goals, a layer above categories, optional): copy `proyectos.ejemplo.json` to `proyectos.json` and write your projects with keywords. Without that file there are simply no projects.

Both files are git-ignored, so your setup stays yours.

## Being polite to Instagram

Downloads are capped (150 per rolling 24 h by default), spaced out, and stop after repeated blocks. If you get blocked, wait a few hours or switch network; don't use your own account or a VPN to get around it. Don't run `auto` on two machines at once.

## Privacy

Your database, transcripts, downloaded media and exports stay local and are git-ignored (`*.db`, `*.csv`, `datos/`, `report.html`). Don't commit them.

## Tests

```
python -m unittest discover tests
```

## License

[MIT](LICENSE) © Panchorus

## Status

Personal project, used daily by its author. Use at your own risk and respect Instagram's terms of service.
