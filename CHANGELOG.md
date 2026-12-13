# Changelog

## v0.3.2 (2026-12-13): Updates work out of the box

- The update source defaults to the official repo (github.com/Paramveersinh-Rathod/BentLee-German), so **Update now** works without any setup

## v0.3.1 (2026-12-13): Cleaner code

No change to what the app does. The code is reorganised so it stays easy to update:
- Backend split into packages by area (`core`, `ai`, `learning`, `voice`, `system`, `api`), with one route file per area
- Browser code split from one 900-line file into 10 small modules
- New **FEATURES.md**: every feature with an ID, so features are easy to review or remove
- New **docs/DEVELOPMENT.md**: layout, principles and a checklist for every change
- Updates now delete files a new release no longer contains, and old leftover files are cleaned up on start
- UI files are always revalidated, so the browser never runs old code after an update

## v0.3.0 (2026-12-12): Memory

- **Level check:** 6 questions that get harder, then an estimated CEFR speaking level with strengths and points to work on. It reminds you every 3 weeks, with no endpoint (A1 to C2)
- **Learner profile (👤):** level history, speaking minutes, sessions, recurring mistakes, interests, facts the tutor remembers, and collected words. Click × to make it forget something
- **The tutor uses your profile:** it pitches German at your level, brings up your interests, and prioritises your recurring mistakes
- **Mistake categories:** articles, cases, word order, verb forms, tenses, prepositions, word choice, pronunciation, naturalness
- **Finish & review:** speaking time, a summary, what went well, new words, and up to 3 drills
- **Drills:** say the corrected sentence out loud (or type it) and get it checked
- "New chat" offers a review first if the session isn't reviewed yet
- Database upgrade 3: profile, mistakes, words, level checks and drills. Mistakes and words from your v0.2 conversations are imported automatically

## v0.2.0 (2026-12-12): Real conversations

- **One-click start:** "Start talking" opens your last scenario, and the tutor speaks first
- **12 scenario cards with goals:** bakery, café, directions, supermarket, train ticket, doctor's appointment, broken heating, flat viewing, new colleagues, restaurant complaint, party small talk, free chat
- **Goal tracking:** the bar shows Not started → In progress → ✓ Goal reached
- **Mixed English/German:** English parts of what you say are highlighted
- **Smart switching:** the tutor knows *why* you used English (missing word, "how do I say", grammar question, stuck) and reacts accordingly
- **Word chips:** missing words appear as "receipt → die Quittung". Click to hear them
- **English voice:** help is spoken in English, with the German parts in the German voice
- **Hint ladder (🆘 Stuck?):** idea → key words → sentence start → full sentence
- **Streaming:** the tutor starts speaking before the full answer has arrived
- **Prompt test set:** `evals/run_eval.py` checks the teaching prompt against 20 sample turns
- Database upgrade 2: scenario, goal and hint count per session (automatic, with backup)

## v0.1.0 (2026-12-12): Foundation

- Web app (FastAPI) with mic button, hold-Space push-to-talk, and text mode
- One Gemini call per turn: transcript, up to 2 corrections, German reply, English translation and help
- Natural spoken-German teaching prompt (Germany), recasting, "more natural" suggestions
- Local Piper German voice (Thorsten) with a slower option; browser voice fallback
- Settings: API key, model picker, prices, voice download, update source
- Cost meter for session, today and all time
- In-app updates from GitHub Releases with automatic database backup and restart
- SQLite storage with versioned migrations; speaking time recorded for later progress stats
