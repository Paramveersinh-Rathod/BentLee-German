# Features

Every feature in the app, with a stable ID. To remove or change one, just say
"remove F11" or "change F21". IDs are never reused, and removed features move
to the bottom table so the history stays clear.

Current version: **0.3.2**

## Conversation

| ID | Feature | Since | Main code |
|---|---|---|---|
| F01 | Mic button: tap to talk, tap again to send | 0.1 | `static/js/recorder.js`, `static/js/chat.js` |
| F02 | Hold **Space** to talk, release to send | 0.1 | `static/js/main.js` |
| F03 | Text mode: type in German, English or a mix | 0.1 | `static/js/main.js`, `api/conversation.py` |
| F04 | Up to 2 corrections per turn, including "more natural" versions of correct but stiff sentences | 0.1 | `ai/prompts.py` |
| F05 | "Show English" translation of each reply | 0.1 | `static/js/chat.js` |
| F06 | 🔊 Replay and 🐢 slower replay of replies | 0.1 | `static/js/chat.js`, `static/js/speech.js` |
| F07 | Streaming: the tutor starts speaking before the full answer arrives | 0.2 | `ai/gemini.py`, `api/conversation.py` |
| F08 | English parts of what you say are highlighted | 0.2 | `static/js/chat.js` |
| F09 | Smart switching: the tutor reacts to *why* you used English (missing word, "how do I say", grammar question, stuck) | 0.2 | `ai/prompts.py` |
| F10 | Word chips for missing words ("receipt → die Quittung"), click to hear | 0.2 | `static/js/chat.js` |
| F11 | 🆘 Hint ladder: idea → key words → sentence start → full sentence | 0.2 | `api/conversation.py`, `static/js/chat.js` |
| F12 | Tutor uses *du* or *Sie* to fit the scene | 0.2 | `ai/prompts.py` |

## Scenarios

| ID | Feature | Since | Main code |
|---|---|---|---|
| F13 | One-click "Start talking": opens your last scenario, and the tutor speaks first | 0.2 | `static/js/home.js`, `api/conversation.py` |
| F14 | 12 scenario cards (bakery, café, directions, supermarket, train, doctor, heating, flat viewing, colleagues, complaint, party, free chat) | 0.2 | `learning/scenarios.py` |
| F15 | Scenario goals with a progress chip (Not started → In progress → Goal reached) | 0.2 | `api/conversation.py`, `static/js/chat.js` |

## Memory and learning

| ID | Feature | Since | Main code |
|---|---|---|---|
| F16 | 🎯 Level check: 6 questions that get harder, then a CEFR speaking level with strengths and points to work on | 0.3 | `api/learning.py`, `ai/prompts.py` |
| F17 | Level check reminder every 3 weeks, with no upper limit (A1 to C2) | 0.3 | `learning/memory.py` |
| F18 | 👤 Profile: level history, speaking minutes, recurring mistakes, interests, facts, words; × to forget | 0.3 | `learning/memory.py`, `static/js/profile.js` |
| F19 | Personalised tutor: pitches German at your level, uses your interests, prioritises your recurring mistakes | 0.3 | `learning/memory.py` (`prompt_block`) |
| F20 | Mistake categories (articles, cases, word order, verb forms, tenses, prepositions, word choice, pronunciation, naturalness) | 0.3 | `ai/schemas.py` |
| F21 | Finish & review: speaking time, summary, what went well, new words | 0.3 | `api/learning.py`, `static/js/review.js` |
| F22 | Drills: say (or type) up to 3 corrected sentences and get them checked | 0.3 | `api/learning.py`, `static/js/review.js` |
| F23 | "New chat" offers a review first if the session isn't reviewed | 0.3 | `static/js/home.js` |
| F24 | Speaking time recorded for every spoken turn | 0.1 | `core/db.py` |

## Voice

| ID | Feature | Since | Main code |
|---|---|---|---|
| F25 | Local German voice (Piper, Thorsten) | 0.1 | `voice/tts.py` |
| F26 | Local English voice for help; German words inside help use the German voice | 0.2 | `voice/tts.py`, `static/js/speech.js` |
| F27 | Browser voice fallback when Piper isn't available | 0.1 | `static/js/speech.js` |
| F28 | One-click voice download in Settings | 0.1 | `voice/tts.py`, `static/js/settings.js` |

## App and system

| ID | Feature | Since | Main code |
|---|---|---|---|
| F29 | Settings: Gemini key, model picker (Load list), token prices | 0.1 | `api/system.py`, `static/js/settings.js` |
| F30 | Cost meter: session, today, all time | 0.1 | `core/db.py`, `static/js/core.js` |
| F31 | In-app updates from GitHub Releases ("What's new", one-click update, auto restart); preset to the official repo | 0.1 | `system/updater.py`, `static/js/updates.js` |
| F32 | Automatic database backups before updates and upgrades (last 10 kept) | 0.1 | `core/db.py` |
| F33 | Automatic database upgrades that keep your history | 0.1 | `core/migrations.py` |
| F34 | Server only reachable from this computer (127.0.0.1) | 0.1 | `run.py` |
| F35 | One-click launcher with first-run setup (`start.bat`, `start.sh`) | 0.1 | `start.bat`, `start.sh` |
| F36 | Dark mode (follows your system setting) | 0.1 | `static/style.css` |

## For development

| ID | Feature | Since | Main code |
|---|---|---|---|
| F37 | Prompt test set: 20 sample turns checked against the teaching prompt | 0.2 | `evals/` |
| F38 | Automated tests (no API key needed) | 0.1 | `tests/` |
| F39 | Automatic GitHub Releases when the version changes (tests must pass first) | 0.3.2 | `.github/workflows/release.yml` |

## Removed features

| ID | Feature | Removed in | Why |
|---|---|---|---|
| – | (none yet) | | |
