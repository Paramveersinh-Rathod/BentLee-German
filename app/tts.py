"""Local text-to-speech with Piper. Falls back to the browser's voice if unavailable."""
from __future__ import annotations

import io
import threading
import wave

import httpx

from . import config

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
VOICES = {
    "de_DE-thorsten-medium": "de/de_DE/thorsten/medium",
}

_voices: dict = {}
_load_lock = threading.Lock()
_download = {"state": "idle", "progress": 0.0, "error": ""}


def piper_installed() -> bool:
    try:
        _piper_voice_class()
        return True
    except ImportError:
        return False


def _piper_voice_class():
    try:
        from piper_tts import PiperVoice  # piper-tts >= 1.4
    except ImportError:
        from piper import PiperVoice  # older releases
    return PiperVoice


def voice_files(name: str):
    return config.VOICE_DIR / f"{name}.onnx", config.VOICE_DIR / f"{name}.onnx.json"


def voice_ready(name: str) -> bool:
    model, cfg = voice_files(name)
    return model.exists() and cfg.exists() and model.stat().st_size > 1_000_000


def status(name: str) -> dict:
    return {
        "piper_installed": piper_installed(),
        "voice": name,
        "voice_ready": voice_ready(name),
        "download": dict(_download),
    }


def start_download(name: str) -> dict:
    if name not in VOICES:
        raise ValueError(f"Unknown voice {name}")
    if _download["state"] == "running":
        return dict(_download)
    _download.update(state="running", progress=0.0, error="")
    threading.Thread(target=_download_voice, args=(name,), daemon=True).start()
    return dict(_download)


def _download_voice(name: str) -> None:
    config.ensure_dirs()
    try:
        model, cfg = voice_files(name)
        base = f"{HF_BASE}/{VOICES[name]}/{name}"
        with httpx.Client(follow_redirects=True, timeout=60) as client:
            cfg_resp = client.get(base + ".onnx.json")
            cfg_resp.raise_for_status()
            tmp = model.with_suffix(".part")
            with client.stream("GET", base + ".onnx") as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length", 0)) or 1
                done = 0
                with open(tmp, "wb") as fh:
                    for chunk in resp.iter_bytes(1 << 16):
                        fh.write(chunk)
                        done += len(chunk)
                        _download["progress"] = min(done / total, 1.0)
            tmp.replace(model)
            cfg.write_bytes(cfg_resp.content)
        _download.update(state="done", progress=1.0)
    except Exception as exc:  # network errors, disk errors
        _download.update(state="error", error=str(exc)[:300])


def _load(name: str):
    with _load_lock:
        if name not in _voices:
            model, cfg = voice_files(name)
            _voices[name] = _piper_voice_class().load(str(model), config_path=str(cfg))
        return _voices[name]


def synthesize(text: str, name: str, length_scale: float = 1.0) -> bytes:
    """Return WAV bytes. length_scale > 1 speaks slower."""
    if not voice_ready(name):
        raise RuntimeError("German voice not downloaded yet. Download it in Settings.")
    voice = _load(name)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        syn_config = None
        if length_scale != 1.0:
            try:
                from piper_tts.config import SynthesisConfig
            except ImportError:
                from piper.config import SynthesisConfig
            syn_config = SynthesisConfig(length_scale=length_scale)
        if hasattr(voice, "synthesize_wav"):
            voice.synthesize_wav(text, wav, syn_config=syn_config)
        else:  # piper-tts < 1.3
            voice.synthesize(text, wav)
    return buf.getvalue()
