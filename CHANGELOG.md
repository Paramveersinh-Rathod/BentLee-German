# Changelog

## v0.1.0 (2026-12-12): Foundation

- Web app (FastAPI) with mic button, hold-Space push-to-talk, and text mode
- One Gemini call per turn: transcript, up to 2 corrections, German reply, English translation and help
- Natural spoken-German teaching prompt (Germany), recasting, "more natural" suggestions
- Local Piper German voice (Thorsten) with a slower option; browser voice fallback
- Settings: API key, model picker, prices, voice download, update source
- Cost meter for session, today and all time
- In-app updates from GitHub Releases with automatic database backup and restart
- SQLite storage with versioned migrations; speaking time recorded for later progress stats
