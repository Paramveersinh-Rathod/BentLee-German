# Changelog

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
