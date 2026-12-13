"""Local speech (Piper) and voice downloads."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from ..voice import tts
from . import deps

router = APIRouter(prefix="/api")


class TTSIn(BaseModel):
    text: str
    slow: bool = False
    lang: str = "de"


@router.post("/tts")
def speak(body: TTSIn):
    s = deps.settings()
    if not body.text.strip():
        raise HTTPException(400, "Empty text")
    voice = s["voice_en"] if body.lang == "en" else s["voice_de"]
    try:
        wav = tts.synthesize(body.text, voice, length_scale=1.35 if body.slow else 1.0)
    except Exception as exc:
        raise HTTPException(503, f"Piper unavailable: {exc}")
    return Response(content=wav, media_type="audio/wav")


@router.post("/voice/download")
def voice_download():
    return tts.start_download(list(deps.voice_names(deps.settings()).values()))


@router.get("/voice/status")
def voice_status():
    return tts.status(deps.voice_names(deps.settings()))
