# Development guide

How the code is organised, and the checklist for every change, so the app
stays easy to update as it grows.

## Layout

```
run.py                 launcher: starts the server, restarts after updates
VERSION                current version (read by the app and the updater)
FEATURES.md            every feature with an ID (keep it in sync!)
CHANGELOG.md           what changed in each release
app/
  main.py              builds the app from the routers (small, rarely changes)
  core/                foundation, no feature logic
    config.py          paths and settings.json
    db.py              connection, migration runner, backups, session/turn/usage queries
    migrations.py      database changes, in order (append only)
  ai/                  everything Gemini
    schemas.py         data shapes Gemini returns (pydantic)
    prompts.py         all prompt text
    gemini.py          the calls: turn, stream, hint, review, level, drill check
  learning/            teaching logic
    scenarios.py       scenario cards
    memory.py          profile, mistakes, words, reviews, level checks
  voice/tts.py         Piper voices
  system/updater.py    GitHub Releases updates
  api/                 HTTP routes, one file per area
    deps.py            shared helpers (db connection, Gemini client, errors, usage)
    system.py          status, settings, models, usage, updates
    conversation.py    scenarios, sessions, turns, hints
    learning.py        profile, reviews, drills, level checks
    voice.py           speech and voice downloads
  static/              web UI (no build step)
    index.html, style.css, recorder-worklet.js
    js/                ES modules, one per area
      core.js          state + helpers      home.js      start screen
      chat.js          conversation         recorder.js  microphone
      speech.js        voice queue          review.js    review, drills, level result
      profile.js       profile dialog       settings.js  settings dialog
      updates.js       update banner        main.js      startup + event wiring
evals/                 prompt test set (uses your API key)
tests/                 automated tests (no API key)
docs/                  this guide
```

## Principles

1. **One area per file.** If a file passes ~300 lines, split it by area.
2. **Routes stay thin.** `api/*.py` checks input, calls `learning/`, `ai/`, `core/`, and returns JSON.
   Logic lives in the packages.
3. **All prompt text lives in `ai/prompts.py`**, and all Gemini data shapes in `ai/schemas.py`.
4. **User data never lives in the app folder.** It is in `~/.german-voice-tutor/`, so updates can replace
   the whole app folder safely.
5. **Migrations are append-only.** Never edit an old one; users' databases already ran it.
6. **No build tools for the UI.** Plain ES modules, so there is nothing to compile.

## Checklist for every change

1. Code it in the right package (see the layout).
2. New data to store? Add a migration at the end of `core/migrations.py`.
3. New Gemini output? Add or extend a shape in `ai/schemas.py` and text in `ai/prompts.py`.
4. Add tests in `tests/`, then run `python -m pytest -q`.
5. Changed the teaching prompt? Run `python evals/run_eval.py` and compare the pass count.
6. UI changed? Lint: `npx eslint@8 --no-eslintrc -c .eslintrc.json app/static/js/`.
7. Update **FEATURES.md** (add, change, or move to "Removed").
8. Update **CHANGELOG.md** and bump **VERSION**.
9. Files moved or deleted? Add the old paths to `OBSOLETE_FILES` in `system/updater.py`.

## Releasing

Releases are automatic (`.github/workflows/release.yml`):

1. Bump `VERSION` and add the matching `## vX.Y.Z (date): Title` section to `CHANGELOG.md`.
2. Push to `main`. GitHub Actions runs the tests, then creates tag `vX.Y.Z` and a Release
   with that changelog section as its notes. Nothing is published if a test fails.
3. Users see "Update available" and click **Update now**.
   The updater backs up the database, installs the release, deletes files the release
   no longer has (inside `app/`, `tests/`, `evals/`, `docs/`), installs packages and restarts.
