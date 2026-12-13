"""Learner profile, session reviews, drills and level checks."""
from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..ai import gemini
from ..core import db
from ..learning import memory, scenarios
from . import deps

router = APIRouter(prefix="/api")


@router.get("/profile")
def profile():
    with deps.conn() as c:
        return memory.overview(c)


class ForgetIn(BaseModel):
    kind: str
    value: str


@router.post("/profile/forget")
def profile_forget(body: ForgetIn):
    with deps.conn() as c:
        try:
            memory.forget(c, body.kind, body.value)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return memory.overview(c)


@router.post("/session/{session_id}/review")
def session_review(session_id: int):
    """Review a session once; later calls return the stored review without a new Gemini call."""
    s = deps.settings()
    with deps.conn() as c:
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
            with deps.gemini_errors():
                result, usage = gemini.run_review(deps.client(s), s["model"], scenarios.get(session["scenario_id"]),
                                                  memory.session_transcript(c, session_id), memory.prompt_block(c))
            deps.record_usage(c, session_id, usage, s)
            memory.save_review(c, session_id, result)
            review = result.model_dump()
        return {"review": review, "drills": memory.drills_for(c, session_id), "stats": stats,
                "words": words, "totals": db.usage_summary(c, session_id)}


@router.post("/drill/{drill_id}/check")
async def drill_check(drill_id: int, text: str = Form(""), audio: UploadFile | None = File(None)):
    audio_bytes = await deps.read_audio(audio)
    s = deps.settings()
    with deps.conn() as c:
        row = memory.get_drill(c, drill_id)
        if row is None:
            raise HTTPException(404, "Drill not found.")
        with deps.gemini_errors():
            result, usage = gemini.run_drill_check(deps.client(s), s["model"], row["right"],
                                                   audio=audio_bytes, text=text)
        deps.record_usage(c, row["session_id"], usage, s)
        drill = memory.record_drill_attempt(c, drill_id, result.correct)
        return {"check": result.model_dump(), "drill": drill, "totals": db.usage_summary(c, row["session_id"])}


class LevelIn(BaseModel):
    session_id: int


@router.post("/level/assess")
def level_assess(body: LevelIn):
    s = deps.settings()
    with deps.conn() as c:
        session = db.get_session(c, body.session_id)
        if session is None or session["kind"] != "placement":
            raise HTTPException(400, "Not a level-check session.")
        if db.user_turn_count(c, body.session_id) < 3:
            raise HTTPException(400, "Answer at least 3 questions first.")
        with deps.gemini_errors():
            result, usage = gemini.run_level(deps.client(s), s["model"],
                                             memory.session_transcript(c, body.session_id))
        deps.record_usage(c, body.session_id, usage, s)
        memory.save_level_check(c, body.session_id, result)
        return {"result": result.model_dump(), "history": memory.level_history(c),
                "totals": db.usage_summary(c, body.session_id)}
