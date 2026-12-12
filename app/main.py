"""FastAPI server: web UI + JSON API. Binds to localhost only (see run.py)."""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import asynccontextmanager, closing

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, gemini, memory, scenarios, tts, updater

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
        "tts": tts.status(_voice_names(s)),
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


def _voice_names(s: dict) -> dict:
    return {"de": s["voice_de"], "en": s["voice_en"]}


# ---- conversation ----------------------------------------------------------

@app.get("/api/scenarios")
def scenario_list():
    with conn() as c:
        last = db.last_scenario(c)
        p = memory.get_profile(c)
    if last == "placement":
        last = "free"
    return {"scenarios": scenarios.public_list(), "last": last,
            "profile": {"level": p["level"], "level_checked_at": p["level_checked_at"],
                        "level_check_due": memory.level_check_due(p)}}


@app.get("/api/profile")
def profile():
    with conn() as c:
        return memory.overview(c)


class ForgetIn(BaseModel):
    kind: str
    value: str


@app.post("/api/profile/forget")
def profile_forget(body: ForgetIn):
    with conn() as c:
        try:
            memory.forget(c, body.kind, body.value)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return memory.overview(c)


class SessionIn(BaseModel):
    scenario_id: str = "free"
    opening: bool = True


def _record_usage(c, session_id, usage, s) -> float:
    cost = usage.cost(float(s["price_input_per_m"]), float(s["price_output_per_m"]))
    db.add_usage(c, session_id, usage.model, usage.input_tokens, usage.output_tokens, cost)
    return cost


@app.post("/api/session/new")
def session_new(body: SessionIn | None = None):
    body = body or SessionIn()
    scenario = scenarios.get(body.scenario_id)
    s = config.load_settings()
    with conn() as c:
        kind = "placement" if scenario["id"] == "placement" else "chat"
        sid = db.new_session(c, scenario["id"], kind)
        out = {"session_id": sid, "scenario": {k: scenario[k] for k in ("id", "emoji", "title", "level", "goal")},
               "opening": None, "error": None}
        if body.opening and s["gemini_api_key"]:
            try:
                client = client_factory(s["gemini_api_key"])
                result, usage = gemini.run_turn(client, s["model"], scenario, [], opening=True,
                                                learner=memory.prompt_block(c))
                _record_usage(c, sid, usage, s)
                db.add_turn(c, sid, "opening", "", result.german_reply, 0.0, result.model_dump_json())
                out["opening"] = {"german_reply": result.german_reply, "reply_english": result.reply_english}
            except gemini.GeminiError as exc:
                out["error"] = str(exc)
        out["totals"] = db.usage_summary(c, sid)
    return out


def _load_turn_context(c, session_id: int):
    session = db.get_session(c, session_id)
    if session is None:
        raise HTTPException(404, "Session not found. Start a new conversation.")
    return session, scenarios.get(session["scenario_id"]), db.recent_turns(c, session_id)


def _user_turns(c, session_id: int) -> int:
    return c.execute("SELECT COUNT(*) FROM turns WHERE session_id = ? AND input_kind != 'opening'",
                     (session_id,)).fetchone()[0]


def _save_turn(c, session, audio_bytes, text, audio_seconds, result, usage, s) -> dict:
    sid = session["id"]
    cost = _record_usage(c, sid, usage, s)
    kind = "voice" if audio_bytes else "text"
    user_text = result.transcript if audio_bytes else (text.strip() or result.transcript)
    turn_id = db.add_turn(c, sid, kind, user_text, result.german_reply,
                          audio_seconds if audio_bytes else 0.0, result.model_dump_json())
    memory.record_turn(c, sid, turn_id, result)
    placement = None
    if session["kind"] == "placement":
        answered = _user_turns(c, sid)
        placement = {"answered": answered, "needed": scenarios.PLACEMENT_QUESTIONS,
                     "ready": answered >= scenarios.PLACEMENT_QUESTIONS}
    goal_just_completed = result.goal_status == "completed" and not session["goal_completed"] \
        and session["scenario_id"] not in ("free", "placement")
    if goal_just_completed:
        db.mark_goal_completed(c, sid)
    return {
        "result": result.model_dump(),
        "user_text": user_text,
        "goal_just_completed": goal_just_completed,
        "placement": placement,
        "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                  "cost_usd": round(cost, 6)},
        "totals": db.usage_summary(c, sid),
    }


async def _read_audio(audio: UploadFile | None) -> bytes | None:
    data = await audio.read() if audio else None
    if data and len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Recording too long. Keep turns under a few minutes.")
    return data


@app.post("/api/turn")
async def turn(
    session_id: int = Form(...),
    text: str = Form(""),
    audio_seconds: float = Form(0.0),
    audio: UploadFile | None = File(None),
):
    audio_bytes = await _read_audio(audio)
    s = config.load_settings()
    with conn() as c:
        session, scenario, history = _load_turn_context(c, session_id)
        try:
            client = client_factory(s["gemini_api_key"])
            result, usage = gemini.run_turn(client, s["model"], scenario, history, audio=audio_bytes, text=text,
                                            learner=memory.prompt_block(c))
        except gemini.GeminiError as exc:
            raise HTTPException(400, str(exc))
        return _save_turn(c, session, audio_bytes, text, audio_seconds, result, usage, s)


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/turn/stream")
async def turn_stream(
    session_id: int = Form(...),
    text: str = Form(""),
    audio_seconds: float = Form(0.0),
    audio: UploadFile | None = File(None),
):
    """Server-sent events: 'reply' (speak now), then 'done' (full result) or 'error'."""
    audio_bytes = await _read_audio(audio)
    s = config.load_settings()
    with conn() as c:
        _load_turn_context(c, session_id)  # 404 before streaming starts

    def events():
        with conn() as c:
            session, scenario, history = _load_turn_context(c, session_id)
            try:
                client = client_factory(s["gemini_api_key"])
                learner = memory.prompt_block(c)
                for item in gemini.stream_turn(client, s["model"], scenario, history, audio=audio_bytes,
                                               text=text, learner=learner):
                    if item[0] == "reply":
                        yield _sse("reply", item[1])
                    else:
                        _, result, usage = item
                        yield _sse("done", _save_turn(c, session, audio_bytes, text, audio_seconds, result, usage, s))
            except gemini.GeminiError as exc:
                yield _sse("error", {"detail": str(exc)})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


class HintIn(BaseModel):
    session_id: int
    level: int = 1


@app.post("/api/hint")
def hint(body: HintIn):
    level = max(1, min(4, body.level))
    s = config.load_settings()
    with conn() as c:
        session, scenario, history = _load_turn_context(c, body.session_id)
        try:
            client = client_factory(s["gemini_api_key"])
            result, usage = gemini.run_hint(client, s["model"], scenario, history, level)
        except gemini.GeminiError as exc:
            raise HTTPException(400, str(exc))
        _record_usage(c, session["id"], usage, s)
        db.add_hint(c, session["id"])
        return {"level": level, "hint": result.model_dump(), "totals": db.usage_summary(c, session["id"])}


@app.get("/api/usage")
def usage(session_id: int | None = None):
    with conn() as c:
        return db.usage_summary(c, session_id)


# ---- review, drills, level check -------------------------------------------

@app.post("/api/session/{session_id}/review")
def session_review(session_id: int):
    s = config.load_settings()
    with conn() as c:
        session = db.get_session(c, session_id)
        if session is None:
            raise HTTPException(404, "Session not found.")
        if session["kind"] == "placement":
            raise HTTPException(400, "Level checks are assessed with /api/level/assess.")
        stats = memory.session_stats(c, session_id)
        words = memory.session_words(c, session_id)
        if session["reviewed_at"] and session["summary_json"]:
            review = json.loads(session["summary_json"])
        else:
            if stats["user_turns"] == 0:
                raise HTTPException(400, "Say something first. There is nothing to review yet.")
            scenario = scenarios.get(session["scenario_id"])
            try:
                client = client_factory(s["gemini_api_key"])
                result, usage = gemini.run_review(client, s["model"], scenario,
                                                  memory.session_transcript(c, session_id),
                                                  memory.prompt_block(c))
            except gemini.GeminiError as exc:
                raise HTTPException(400, str(exc))
            _record_usage(c, session_id, usage, s)
            memory.save_review(c, session_id, result)
            review = result.model_dump()
        return {"review": review, "drills": memory.drills_for(c, session_id), "stats": stats,
                "words": words, "totals": db.usage_summary(c, session_id)}


@app.post("/api/drill/{drill_id}/check")
async def drill_check(drill_id: int, text: str = Form(""), audio: UploadFile | None = File(None)):
    audio_bytes = await _read_audio(audio)
    s = config.load_settings()
    with conn() as c:
        row = c.execute("SELECT * FROM drills WHERE id = ?", (drill_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Drill not found.")
        try:
            client = client_factory(s["gemini_api_key"])
            result, usage = gemini.run_drill_check(client, s["model"], row["right"], audio=audio_bytes, text=text)
        except gemini.GeminiError as exc:
            raise HTTPException(400, str(exc))
        _record_usage(c, row["session_id"], usage, s)
        drill = memory.record_drill_attempt(c, drill_id, result.correct)
        return {"check": result.model_dump(), "drill": drill, "totals": db.usage_summary(c, row["session_id"])}


class LevelIn(BaseModel):
    session_id: int


@app.post("/api/level/assess")
def level_assess(body: LevelIn):
    s = config.load_settings()
    with conn() as c:
        session = db.get_session(c, body.session_id)
        if session is None or session["kind"] != "placement":
            raise HTTPException(400, "Not a level-check session.")
        if _user_turns(c, body.session_id) < 3:
            raise HTTPException(400, "Answer at least 3 questions first.")
        try:
            client = client_factory(s["gemini_api_key"])
            result, usage = gemini.run_level(client, s["model"], memory.session_transcript(c, body.session_id))
        except gemini.GeminiError as exc:
            raise HTTPException(400, str(exc))
        _record_usage(c, body.session_id, usage, s)
        memory.save_level_check(c, body.session_id, result)
        return {"result": result.model_dump(), "history": memory.level_history(c),
                "totals": db.usage_summary(c, body.session_id)}


# ---- voice ----------------------------------------------------------------

class TTSIn(BaseModel):
    text: str
    slow: bool = False
    lang: str = "de"


@app.post("/api/tts")
def speak(body: TTSIn):
    s = config.load_settings()
    if not body.text.strip():
        raise HTTPException(400, "Empty text")
    voice = s["voice_en"] if body.lang == "en" else s["voice_de"]
    try:
        wav = tts.synthesize(body.text, voice, length_scale=1.35 if body.slow else 1.0)
    except Exception as exc:
        raise HTTPException(503, f"Piper unavailable: {exc}")
    return Response(content=wav, media_type="audio/wav")


@app.post("/api/voice/download")
def voice_download():
    s = config.load_settings()
    return tts.start_download(list(_voice_names(s).values()))


@app.get("/api/voice/status")
def voice_status():
    return tts.status(_voice_names(config.load_settings()))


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
