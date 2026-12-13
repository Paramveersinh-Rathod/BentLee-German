"""Status, settings, model list, usage and updates."""
from __future__ import annotations

import os
import threading
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..ai import gemini
from ..core import config, db
from ..system import updater
from ..voice import tts
from . import deps

router = APIRouter(prefix="/api")


@router.get("/status")
def status():
    s = deps.settings()
    return {
        "version": config.version(),
        "configured": bool(s["gemini_api_key"]),
        "model": s["model"],
        "tts_engine": s["tts_engine"],
        "tts": tts.status(deps.voice_names(s)),
        "update_configured": bool(s["github_repo"]),
    }


class SettingsIn(BaseModel):
    gemini_api_key: str | None = None
    model: str | None = None
    price_input_per_m: float | None = None
    price_output_per_m: float | None = None
    tts_engine: str | None = None
    github_repo: str | None = None
    github_token: str | None = None


@router.get("/settings")
def get_settings():
    return config.public_settings()


@router.post("/settings")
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


@router.get("/models")
def models():
    s = deps.settings()
    try:
        return {"models": gemini.list_models(deps.client(s))}
    except gemini.GeminiError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(400, gemini._friendly(exc))


@router.get("/usage")
def usage(session_id: int | None = None):
    with deps.conn() as c:
        return db.usage_summary(c, session_id)


@router.get("/update/check")
def update_check():
    s = deps.settings()
    try:
        return updater.check(s["github_repo"], s["github_token"])
    except Exception as exc:
        raise HTTPException(502, f"Could not check for updates: {exc}")


@router.post("/update/apply")
def update_apply():
    s = deps.settings()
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
