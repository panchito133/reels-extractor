# How to get your saved Instagram reels

🌐 **English** · [Español](GUIA_EXPORT.md)

Reels Extractor starts from an **export of your Instagram data**: Instagram prepares a file with your saved posts and your messages, and the reel links are taken from it. It is official, free, and this tool never needs your password.

> Menu names change from time to time. If they don't match exactly, look for the equivalents.

## 1. Request the export

1. In Instagram (web or app) go to **Settings > Accounts Center**.
2. **Your information and permissions > Download your information** > **Download or transfer information**.
3. Choose your Instagram profile and tap **Some of your information**.
4. Tick:
   - **Saved**, under "Your Instagram activity": these are your saved reels.
   - **Messages**, only if you also want the reels people send you in chats.
5. **Export to device**. In the options choose:
   - **Format: JSON** (HTML also works, but JSON is more reliable).
   - **Date range: all time**.
6. Confirm. Instagram emails you when it is ready (from minutes to a few hours). Download the `.zip`.

## 2. Import it

You don't need to unzip it: pass the `.zip` as it is.

```
.venv\Scripts\python reels.py import "C:\path\to\instagram-yourusername-2026-12-10.zip"
```

(On Mac/Linux: `.venv/bin/python reels.py import path.zip`.)

You will see something like `Enlaces unicos encontrados: 600 | nuevos: 600` ("unique links found / new"; the tool's messages are in Spanish). If it says it found no links, check that you ticked **Saved** and/or **Messages** and that the format is JSON or HTML.

Useful options:

- See which chats you have and how many links each one holds: `reels.py import export.zip --list-chats`
- Import only one chat: `reels.py import export.zip --chat "chat name"`

### No export: a list of links

If you only have a few reels, write the links in a `links.txt` (one per line) and use `reels.py import links.txt`, or add a single one: `reels.py add <link>`.

## 3. Download and transcribe

```
.venv\Scripts\python reels.py auto
```

`auto` downloads **only the audio** of each reel, with pauses, and transcribes it on your PC. If Instagram blocks you, it waits and retries on its own; it has a cap of 150 downloads every 24 hours. You can leave it running in the background; to stop it, create a file `datos\auto.stop`.

**Important:**
- Don't use your own account or a VPN to get around blocks: that is how your account ends up limited. If it blocks you, wait a few hours or switch network (mobile data).
- With thousands of reels it takes days. Your PC must stay on; don't run it on two PCs at once.

## 4. View it

```
.venv\Scripts\python reels.py serve
```

The interface opens at <http://localhost:8765>. To give each reel its card (a useful summary), use Claude Code in this folder and type `/fichas` (see `FICHAS.md`).
