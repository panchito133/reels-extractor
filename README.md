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

## Requirements

- Python 3.10+
- [FFmpeg](https://ffmpeg.org/) on your `PATH`
- `pip install -r requirements.txt`
- Optional but recommended: a Firefox profile logged into Instagram (for cookies)

Check your setup with:

```
python reels.py doctor
```

## Quick start

```
python reels.py import sample/        # try it with the included fake export
python reels.py add <reel-link>       # or add single reels by link
python reels.py tanda --limit 10      # a batch: audio -> transcription -> frames
python reels.py auto                  # repeat batches by itself, waiting out blocks and the daily cap
python reels.py lote                  # prepare a batch for Claude Code to summarize
python reels.py serve                 # open the UI at http://localhost:8765
```

In Claude Code, run `/fichas` inside this folder to write the cards for the prepared batch (see [FICHAS.md](FICHAS.md) for the card format).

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
