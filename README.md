# Reels Extractor

🌐 **English** · [Español](README.es.md)

Turn the Instagram reels you saved (or that friends sent you in a chat) into short, searchable **cards**, so you never have to rewatch hundreds of videos to remember which tool, repo or tip was worth keeping.

Everything runs on your own PC. No API keys, no cloud: audio is transcribed locally with `faster-whisper`, and the cards are written by your own Claude Code subscription.

> **Language:** English by default. For a Spanish interface, help and cards run `python reels.py lang es` (or set `REELS_LANG=es`). The tool works with reels in any language (the transcription language is auto-detected).

## What it does

1. **Imports** your saved reels or the links from a chat, from an Instagram data export, a JSON file or a plain `links.txt`.
2. **Downloads audio only** (slowly, with pauses and automatic back-off when Instagram rate-limits you) and **transcribes** it locally. Reels with no speech get a few frames extracted instead, so the on-screen text can be read.
3. **Classifies** each reel (rules + Naive Bayes; your manual corrections are never overwritten).
4. **Writes the cards:** `python reels.py lote` prepares a batch, then Claude Code reads it and writes one card per reel (what it says, what to do with it, tools mentioned, a value from 0 to 3).
5. **Browse** everything in a local web UI (`python reels.py serve`), including a *Skills* view: every tool listed once, grouped by project, with its link, your verdict and a "hype vs. real value" signal (mentions, GitHub stars, last commit).

## Screenshots

Demo data (made-up reels):

![Cards view with the To do queue](docs/ui-cards.png)

![Triage mode: one card at a time, keyboard only](docs/ui-triage.png)

![Skills tab: every tool once, grouped by project, with a hype vs. value signal](docs/ui-skills.png)

## A quick tour of the interface

- **Two tabs.** *Reels* (your cards) and *Skills* (every tool once). In Reels, *To do* is the default queue: useful reels you haven't marked done or dismissed yet.
- **Triage mode** (`▶ Triage` or the `t` key): one card at a time, keyboard only. `d` done · `x` dismiss · `f` favorite · `j` skip · `k` back · `z` undo. Marking 200 reels takes minutes.
- **Every card** keeps only what you use most visible (done, dismiss, favorite); category, notes, tags and the rest live in the `⋯` menu. Marking a card done or dismissed offers an *Undo*.
- **Skills** opens on *Undecided*, so deciding "useful to me / installed it / not useful" becomes a short queue.
- **Settings** (`⚙`): language (English/Spanish), light/dark/auto theme, comfortable/compact density. Press `?` for all keyboard shortcuts.

## Install with Claude Code (no terminal needed)

If you already use [Claude Code](https://claude.com/claude-code) (the VS Code extension or the app), you can ask it to install this for you. Create an empty folder where you want the project, open it in Claude Code and paste this:

```
Install Reels Extractor from https://github.com/panchito133/reels-extractor into this folder.
Steps: clone the repository (if I don't have git, install it with winget); check that I have
Python 3.10 or newer and FFmpeg (if missing, install them with winget: Python.Python.3.12 and
Gyan.FFmpeg); run `python instalar.py` and confirm it finishes OK with `doctor`.
If you installed anything with winget, tell me I must close and reopen Claude Code or the
terminal before continuing. At the end, tell me what I need to do myself: request my
Instagram data export (explain it using EXPORT_GUIDE.md) and how to start the interface.
Ask my permission before installing anything.
```

What Claude **cannot** do for you: request the data export from your Instagram account (it arrives as a link after a while) or log in for you. Everything else, it can.

Good to know:
- The first time audio is transcribed, a speech model (a few hundred MB) is downloaded; this takes a while.
- The cards are written by Claude Code reading the batches (`/fichas`), so you need Claude Code, not just the regular Claude chat.
- After installing Python or FFmpeg with winget, open a new terminal (or restart Claude Code) so it can find them. If the installer still says it can't find FFmpeg even though you have it, restart your PC: sometimes the `PATH` points to an old version after a winget update.

## Installation

You need Python 3.10+ and [FFmpeg](https://ffmpeg.org/) on your `PATH`. Then:

```
python instalar.py
```

It creates a `.venv`, installs everything and runs a health check (`doctor`). From then on, use the environment's Python (`.venv\Scripts\python` on Windows, `.venv/bin/python` elsewhere).

Tested on Windows 11 with Python 3.10+. Other systems should work but are untested.

## Getting started

1. Request your Instagram data export (saved posts and/or messages, as JSON). Step by step in [EXPORT_GUIDE.md](EXPORT_GUIDE.md).
2. `python reels.py import export.zip` (or try it with fake data: `python reels.py import sample/`)
3. `python reels.py auto`: downloads audio slowly and transcribes it locally, waiting out blocks and the daily cap.
4. `python reels.py lote`, then `/fichas` in Claude Code to write the cards (see [FICHAS.md](FICHAS.md); cards are written in the language you chose).
5. `python reels.py serve` and open the interface at http://localhost:8765

A single reel: `python reels.py add <reel-link>`. A manual batch: `python reels.py tanda --limit 10`.

## Make it yours: categories and projects

- **Categories** (the topic of each reel): `python reels.py categories --init` creates `categorias.json` with the factory defaults. Edit the names and keywords to taste and run `python reels.py classify`. Your manual corrections in the interface teach the classifier.
- **Projects** (your own goals, an optional layer on top of categories): copy `proyectos.ejemplo.json` to `proyectos.json` and write your projects with their keywords. Without that file there are simply no projects.

Both files are in `.gitignore`, so your configuration stays yours.

## Being polite to Instagram

Downloads are capped (150 per rolling 24 h by default), spaced out, and stop after several blocks in a row. If you get blocked, wait a few hours or switch network; don't use your own account or a VPN to get around it. Don't run `auto` on two machines at once.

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
