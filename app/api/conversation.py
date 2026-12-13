"""Scenarios, sessions, conversation turns (plain and streamed) and hints."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..ai import gemini
from ..core import db
from ..learning import memory, scenarios
from . import deps

router = APIRouter(prefix="/api")


@router.get("/scenarios")
def scenario_list():
    with deps.conn() as c:
        last = db.last_scenario(c)
        p = memory.get_profile(c)
    if last == "placement":
        last = "free"
    return {"scenarios": scenarios.public_list(), "last": last,
            "profile": {"level": p["level"], "level_checked_at": p["level_checked_at"],
                        "level_check_due": memory.level_check_due(p)}}


class SessionIn(BaseModel):
    scenario_id: str = "free"
    opening: bool = True


@router.post("/session/new")
def session_new(body: SessionIn | None = None):
    body = body or SessionIn()
    scenario = scenarios.get(body.scenario_id)
    s = deps.settings()
    with deps.conn() as c:
        kind = "placement" if scenario["id"] == "placement" else "chat"
        sid = db.new_session(c, scenario["id"], kind)
        out = {"session_id": sid, "scenario": scenarios.card(scenario), "opening": None, "error": None}
        if body.opening and s["gemini_api_key"]:
            try:
                result, usage = gemini.run_turn(deps.client(s), s["model"], scenario, [], opening=True,
                                                learner=memory.prompt_block(c))
                deps.record_usage(c, sid, usage, s)
                db.add_turn(c, sid, "opening", "", result.german_reply, 0.0, result.model_dump_json())
                out["opening"] = {"german_reply": result.german_reply, "reply_english": result.reply_english}
            except gemini.GeminiError as exc:
                out["error"] = str(exc)
        out["totals"] = db.usage_summary(c, sid)
    return out


# ---- turns ------------------------------------------------------------------

def load_context(c, session_id: int):
    session = db.get_session(c, session_id)
    if session is None:
        raise HTTPException(404, "Session not found. Start a new conversation.")
    return session, scenarios.get(session["scenario_id"]), db.recent_turns(c, session_id)


def save_turn(c, session, audio_bytes, text, audio_seconds, result, usage, s) -> dict:
    """Store a finished turn, feed memory, and build the response for the browser."""
    sid = session["id"]
    cost = deps.record_usage(c, sid, usage, s)
    kind = "voice" if audio_bytes else "text"
    user_text = result.transcript if audio_bytes else (text.strip() or result.transcript)
    turn_id = db.add_turn(c, sid, kind, user_text, result.german_reply,
                          audio_seconds if audio_bytes else 0.0, result.model_dump_json())
    memory.record_turn(c, sid, turn_id, result)

    placement = None
    if session["kind"] == "placement":
        answered = db.user_turn_count(c, sid)
        placement = {"answered": answered, "needed": scenarios.PLACEMENT_QUESTIONS,
                     "ready": answered >= scenarios.PLACEMENT_QUESTIONS}

    goal_just_completed = (result.goal_status == "completed" and not session["goal_completed"]
                           and session["scenario_id"] not in ("free", "placement"))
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


@router.post("/turn")
async def turn(session_id: int = Form(...), text: str = Form(""), audio_seconds: float = Form(0.0),
               audio: UploadFile | None = File(None)):
    """Non-streamed turn (kept for simple clients and tests)."""
    audio_bytes = await deps.read_audio(audio)
    s = deps.settings()
    with deps.conn() as c:
        session, scenario, history = load_context(c, session_id)
        with deps.gemini_errors():
            result, usage = gemini.run_turn(deps.client(s), s["model"], scenario, history, audio=audio_bytes,
                                            text=text, learner=memory.prompt_block(c))
        return save_turn(c, session, audio_bytes, text, audio_seconds, result, usage, s)


@router.post("/turn/stream")
async def turn_stream(session_id: int = Form(...), text: str = Form(""), audio_seconds: float = Form(0.0),
                      audio: UploadFile | None = File(None)):
    """Server-sent events: 'reply' (speak now), then 'done' (full result) or 'error'."""
    audio_bytes = await deps.read_audio(audio)
    s = deps.settings()
    with deps.conn() as c:
        load_context(c, session_id)  # 404 before streaming starts

    def events():
        with deps.conn() as c:
            session, scenario, history = load_context(c, session_id)
            try:
                stream = gemini.stream_turn(deps.client(s), s["model"], scenario, history, audio=audio_bytes,
                                            text=text, learner=memory.prompt_block(c))
                for item in stream:
                    if item[0] == "reply":
                        yield deps.sse("reply", item[1])
                    else:
                        _, result, usage = item
                        yield deps.sse("done", save_turn(c, session, audio_bytes, text, audio_seconds,
                                                         result, usage, s))
            except gemini.GeminiError as exc:
                yield deps.sse("error", {"detail": str(exc)})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ---- hints ------------------------------------------------------------------

class HintIn(BaseModel):
    session_id: int
    level: int = 1


@router.post("/hint")
def hint(body: HintIn):
    level = max(1, min(4, body.level))
    s = deps.settings()
    with deps.conn() as c:
        session, scenario, history = load_context(c, body.session_id)
        with deps.gemini_errors():
            result, usage = gemini.run_hint(deps.client(s), s["model"], scenario, history, level)
        deps.record_usage(c, session["id"], usage, s)
        db.add_hint(c, session["id"])
        return {"level": level, "hint": result.model_dump(), "totals": db.usage_summary(c, session["id"])}
