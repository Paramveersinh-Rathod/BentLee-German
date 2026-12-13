"""Paths and user settings.

App code lives in APP_DIR (replaced by updates).
User data lives in DATA_DIR (never touched by updates).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]  # project root (contains VERSION)
DATA_DIR = Path(os.environ.get("GT_DATA_DIR", Path.home() / ".german-voice-tutor"))
SETTINGS_FILE = DATA_DIR / "settings.json"
DB_FILE = DATA_DIR / "tutor.db"
BACKUP_DIR = DATA_DIR / "backups"
VOICE_DIR = DATA_DIR / "voices"

# Exit code that tells run.py to restart the server (used after an update).
RESTART_CODE = 42

DEFAULTS: dict = {
    "gemini_api_key": "",
    "model": "gemini-3.8-flash",
    # USD per 1M tokens, editable in Settings. Defaults match Gemini 3.8 Flash
    # paid tier as of Dec 2026 (price doubles from 1 Jan 2027).
    "price_input_per_m": 0.75,
    "price_output_per_m": 3.75,
    "tts_engine": "piper",  # "piper" or "browser"
    "voice_de": "de_DE-thorsten-medium",
    "voice_en": "en_US-lessac-medium",
    "github_repo": "Paramveersinh-Rathod/BentLee-German",  # where updates come from
    "github_token": "",  # only needed for a private repo
}

_lock = threading.Lock()


def version() -> str:
    try:
        return (APP_DIR / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def ensure_dirs() -> None:
    for d in (DATA_DIR, BACKUP_DIR, VOICE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict:
    ensure_dirs()
    data = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    # Older versions saved an empty repo; fall back to the official one so updates keep working.
    if not data.get("github_repo"):
        data["github_repo"] = DEFAULTS["github_repo"]
    return data


def save_settings(changes: dict) -> dict:
    with _lock:
        data = load_settings()
        for key, value in changes.items():
            if key in DEFAULTS:
                data[key] = value
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)
        return data


def public_settings(data: dict | None = None) -> dict:
    """Settings safe to send to the browser (secrets masked)."""
    data = data or load_settings()
    out = dict(data)
    for secret in ("gemini_api_key", "github_token"):
        value = out.get(secret) or ""
        out[secret] = ("•" * 8 + value[-4:]) if value else ""
        out[secret + "_set"] = bool(value)
    return out
