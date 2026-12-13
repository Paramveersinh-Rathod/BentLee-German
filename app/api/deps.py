"""Shared helpers for the API routers."""
from __future__ import annotations

import json
from contextlib import closing, contextmanager

from fastapi import HTTPException, UploadFile

from ..ai import gemini
from ..core import config, db

MAX_AUDIO_BYTES = 15 * 1024 * 1024  # ~7 min of 16 kHz WAV; Gemini's inline limit is 20 MB

# Creates the Gemini client. Tests replace this with a fake.
client_factory = gemini.make_client


def conn():
    """Database connection for one request: `with conn() as c: ...`"""
    return closing(db.connect())


def settings() -> dict:
    return config.load_settings()


def client(s: dict):
    return client_factory(s["gemini_api_key"])


@contextmanager
def gemini_errors():
    """Turn Gemini failures into a readable 400 response."""
    try:
        yield
    except gemini.GeminiError as exc:
        raise HTTPException(400, str(exc))


def record_usage(c, session_id, usage, s: dict) -> float:
    cost = usage.cost(float(s["price_input_per_m"]), float(s["price_output_per_m"]))
    db.add_usage(c, session_id, usage.model, usage.input_tokens, usage.output_tokens, cost)
    return cost


async def read_audio(audio: UploadFile | None) -> bytes | None:
    data = await audio.read() if audio else None
    if data and len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Recording too long. Keep turns under a few minutes.")
    return data


def sse(event: str, data) -> str:
    """One server-sent event."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def voice_names(s: dict) -> dict:
    return {"de": s["voice_de"], "en": s["voice_en"]}
