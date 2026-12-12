"""FastAPI server: web UI + JSON API. Binds to localhost only (see run.py)."""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import asynccontextmanager, closing

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, gemini, tts, updater

STATIC_DIR = config.APP_DIR / "app" / "static"
MAX_AUDIO_BYTES = 15 * 1024 * 1024  # ~7 min of 16 kHz WAV; Gemini inline limit is 20 MB

# Swappable in tests.
client_factory = gemini.make_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with closing(db.connect()) as conn:
        db.migrate(conn)
    yield


app = FastAPI(title="German Voice Tutor", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def conn():
    return closing(db.connect())


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/status")
def status():
    s = config.load_settings()
    return {
        "version": config.version(),
        "configured": bool(s["gemini_api_key"]),
        "model": s["model"],
        "tts_engine": s["tts_engine"],
        "tts": tts.status(s["voice_de"]),
        "update_configured": bool(s["github_repo"]),
    }


# ---- settings -------------------------------------------------------------

class SettingsIn(BaseModel):
    gemini_api_key: str | None = None
    model: str | None = None
    price_input_per_m: float | None = None
    price_output_per_m: float | None = None
    tts_engine: str | None = None
    github_repo: str | None = None
    github_token: str | None = None


@app.get("/api/settings")
def get_settings():
    return config.public_settings()


@app.post("/api/settings")
def post_settings(body: SettingsIn):
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    # Masked secrets coming back from the form mean "unchanged".
    for secret in ("gemini_api_key", "github_token"):
        if secret in changes and changes[secret].startswith("•"):
            changes.pop(secret)
        elif secret in changes:
            changes[secret] = changes[secret].strip()
    if "tts_engine" in changes and changes["tts_engine"] not in ("piper", "browser"):
        raise HTTPException(400, "tts_engine must be 'piper' or 'browser'")
    if "github_repo" in changes:
        changes["github_repo"] = changes["github_repo"].strip().removeprefix("https://github.com/").strip("/")
    return config.public_settings(config.save_settings(changes))


@app.get("/api/models")
def models():
    s = config.load_settings()
    try:
        return {"models": gemini.list_models(client_factory(s["gemini_api_key"]))}
    except gemini.GeminiError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(400, gemini._friendly(exc))


# ---- conversation ----------------------------------------------------------

@app.post("/api/session/new")
def session_new():
    with conn() as c:
        return {"session_id": db.new_session(c)}


@app.post("/api/turn")
async def turn(
    session_id: int = Form(...),
    text: str = Form(""),
    audio_seconds: float = Form(0.0),
    audio: UploadFile | None = File(None),
):
    audio_bytes = await audio.read() if audio else None
    if audio_bytes and len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Recording too long. Keep turns under a few minutes.")
    s = config.load_settings()
    with conn() as c:
        if not db.session_exists(c, session_id):
            raise HTTPException(404, "Session not found. Start a new conversation.")
        history = db.recent_turns(c, session_id)
        try:
            client = client_factory(s["gemini_api_key"])
            result, usage = gemini.run_turn(client, s["model"], history, audio=audio_bytes, text=text)
        except gemini.GeminiError as exc:
            raise HTTPException(400, str(exc))
        cost = usage.cost(float(s["price_input_per_m"]), float(s["price_output_per_m"]))
        db.add_usage(c, session_id, usage.model, usage.input_tokens, usage.output_tokens, cost)
        kind = "voice" if audio_bytes else "text"
        user_text = result.transcript if audio_bytes else (text.strip() or result.transcript)
        db.add_turn(c, session_id, kind, user_text, result.german_reply,
                    audio_seconds if audio_bytes else 0.0, result.model_dump_json())
        summary = db.usage_summary(c, session_id)
    return {
        "result": result.model_dump(),
        "user_text": user_text,
        "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                  "cost_usd": round(cost, 6)},
        "totals": summary,
    }


@app.get("/api/usage")
def usage(session_id: int | None = None):
    with conn() as c:
        return db.usage_summary(c, session_id)


# ---- voice ----------------------------------------------------------------

class TTSIn(BaseModel):
    text: str
    slow: bool = False


@app.post("/api/tts")
def speak(body: TTSIn):
    s = config.load_settings()
    if not body.text.strip():
        raise HTTPException(400, "Empty text")
    try:
        wav = tts.synthesize(body.text, s["voice_de"], length_scale=1.35 if body.slow else 1.0)
    except Exception as exc:
        raise HTTPException(503, f"Piper unavailable: {exc}")
    return Response(content=wav, media_type="audio/wav")


@app.post("/api/voice/download")
def voice_download():
    s = config.load_settings()
    return tts.start_download(s["voice_de"])


@app.get("/api/voice/status")
def voice_status():
    return tts.status(config.load_settings()["voice_de"])


# ---- updates --------------------------------------------------------------

@app.get("/api/update/check")
def update_check():
    s = config.load_settings()
    try:
        return updater.check(s["github_repo"], s["github_token"])
    except Exception as exc:
        raise HTTPException(502, f"Could not check for updates: {exc}")


@app.post("/api/update/apply")
def update_apply():
    s = config.load_settings()
    try:
        result = updater.apply(s["github_repo"], s["github_token"])
    except updater.UpdateError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(500, f"Update failed: {exc}")
    # Let the response reach the browser, then exit so run.py restarts on the new code.
    threading.Thread(target=_restart_soon, daemon=True).start()
    return {**result, "restarting": True}


def _restart_soon() -> None:
    time.sleep(1.5)
    os._exit(config.RESTART_CODE)
