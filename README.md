# German Voice Tutor

A speaking tutor for natural, everyday German. You talk, it listens, corrects you
gently, and answers out loud. Gemini does the thinking; your laptop records,
stores your progress and speaks.

**Version 0.1.0: Foundation**

## What it does now

- Talk with the mic button, or hold **Space** to talk. Release to send.
- Type instead when you can't speak aloud (German, English or a mix).
- Up to 2 gentle corrections per turn, including "more natural" suggestions.
- German replies spoken by a local Piper voice, with a 🐢 slower option.
- English translation on demand, plus short English help when you ask.
- Cost meter: Gemini spend for this session, today and all time.
- **Update button:** installs new versions from GitHub with one click.

## Install (Windows)

1. Install **Python 3.10 or newer** from python.org and tick *"Add Python to PATH"*.
2. Unzip this folder somewhere permanent, e.g. `Documents\german-voice-tutor`.
3. Double-click **`start.bat`**. The first run takes a few minutes to set up.
4. The app opens in your browser at http://127.0.0.1:8765.
5. Open **⚙ Settings**:
   - paste your Gemini API key ([get one here](https://aistudio.google.com/apikey)),
   - click **Download German voice** (about 60 MB, once),
   - click **Save**.
6. Allow microphone access when the browser asks, and say *"Hallo!"*

Linux, macOS or WSL: run `./start.sh` instead.

From then on, just double-click `start.bat`.

## Where your data lives

Everything personal is stored in `%USERPROFILE%\.german-voice-tutor\`
(`~/.german-voice-tutor/` on Linux/macOS):

| File | Contents |
|---|---|
| `settings.json` | API key, model, prices, update settings |
| `tutor.db` | Conversations and usage (SQLite) |
| `backups/` | Automatic database backups (last 10) |
| `voices/` | The downloaded Piper voice |

Updates replace only the app folder, never this data folder. The database is
backed up before every update and every database upgrade.

## Updates

In Settings, enter the GitHub repository (e.g. `yourname/german-voice-tutor`).
If the repo is private, also add a GitHub token with read access to it.
When a new release exists, a banner appears: **What's new** shows the notes,
**Update now** backs up your data, installs the new version and restarts.

For maintainers, the release process is:
1. Bump `VERSION`.
2. Add a `CHANGELOG.md` entry.
3. Add database changes as a **new** entry at the end of `MIGRATIONS` in `app/db.py`. Never edit old ones.
4. Tag and publish a GitHub Release named `vX.Y.Z`, with the changelog entry as its notes.

## Model and cost

The default is `gemini-3.8-flash` at $0.75 / $3.75 per 1M input/output tokens
(paid tier, Dec 2026). Google lists that price doubling on 1 Jan 2027.
Click **Load list** in Settings to choose any model your key can use, and update
the prices to match, because they only drive the cost meter. The free tier also works,
within its rate limits.

## Privacy

Your voice recordings and messages are sent to Google's Gemini API for each turn.
Your progress, settings and history stay on your computer. The server only
listens on `127.0.0.1`, so other devices on your network can't reach it.

## Development

```
python -m pip install -r requirements.txt pytest
python -m pytest -q      # no API key needed; Gemini is faked
python run.py            # or: python -m uvicorn app.main:app --reload --port 8765
```

| Path | Role |
|---|---|
| `app/main.py` | FastAPI routes |
| `app/gemini.py` | One structured Gemini call per turn |
| `app/prompts.py` | Teaching rules (the tutor's "personality") |
| `app/db.py` | SQLite, migrations, backups |
| `app/tts.py` | Piper voice download and speech |
| `app/updater.py` | GitHub Releases update |
| `app/static/` | Web UI (recording to 16 kHz WAV in the browser) |
| `run.py` | Launcher that restarts after updates |
