"""Gemini calls: one structured call per turn (streamed), plus openings and hints."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterator, Literal

from pydantic import BaseModel, Field

from . import prompts

Category = Literal["article", "case", "word_order", "verb_form", "tense", "preposition",
                   "vocabulary", "spelling", "naturalness", "other"]
Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
EnglishUse = Literal["none", "vocab_gap", "asked_how_to_say", "grammar_question", "stuck", "other"]
GoalStatus = Literal["not_started", "in_progress", "completed"]


class Correction(BaseModel):
    category: Category
    original: str = Field(description="The learner's words containing the error, as said")
    corrected: str = Field(description="The corrected or more natural version")
    explanation: str = Field(description="One short sentence in English")


class Segment(BaseModel):
    lang: Literal["de", "en"]
    text: str


class NewWord(BaseModel):
    english: str
    german: str = Field(description="Natural German equivalent; nouns with article")


class TurnResult(BaseModel):
    # Field order = generation order. transcript and german_reply come early so the
    # reply can be spoken while the rest is still being generated.
    transcript: str = Field(description="Exactly what the learner said, mistakes kept")
    english_use: EnglishUse
    corrections: list[Correction] = Field(description="At most 2 corrections")
    german_reply: str = Field(description="In-character German reply")
    segments: list[Segment] = Field(description="Transcript split into de/en pieces")
    new_words: list[NewWord]
    reply_english: str = Field(description="English translation of german_reply")
    english_help: str = Field(description="Short English help with German in «guillemets», or empty")
    goal_status: GoalStatus


class Hint(BaseModel):
    english: str
    german: str


class Drill(BaseModel):
    category: Category
    wrong: str = Field(description="What the learner said (the faulty sentence or phrase)")
    right: str = Field(description="Full correct, natural sentence to practise saying")
    explanation: str = Field(description="One short English sentence")


class SessionReview(BaseModel):
    summary: str = Field(description="2 short sentences in English, encouraging and honest")
    went_well: list[str] = Field(description="1 to 3 specific things the learner did well")
    drills: list[Drill] = Field(description="Up to 3 most useful mistakes to practise, most important first")
    interests: list[str] = Field(description="Topics the learner showed interest in (short), may be empty")
    learner_facts: list[str] = Field(description="Durable facts the learner said about themselves, short, may be empty")


class LevelResult(BaseModel):
    level: Level
    confidence: Literal["low", "medium", "high"]
    summary: str = Field(description="2 sentences in English explaining the estimate")
    strengths: list[str]
    to_improve: list[str]


class DrillCheck(BaseModel):
    heard: str = Field(description="What the learner said")
    correct: bool
    feedback: str = Field(description="One short encouraging English sentence")


@dataclass
class Usage:
    model: str
    input_tokens: int
    output_tokens: int  # includes thinking tokens (billed as output)

    def cost(self, price_in_per_m: float, price_out_per_m: float) -> float:
        return (self.input_tokens * price_in_per_m + self.output_tokens * price_out_per_m) / 1_000_000


class GeminiError(RuntimeError):
    pass


def make_client(api_key: str):
    if not api_key:
        raise GeminiError("No Gemini API key. Add it in Settings.")
    from google import genai

    return genai.Client(api_key=api_key)


def _thinking_config(model: str):
    from google.genai import types

    # Low thinking keeps replies fast. 2.x models use a budget, newer ones a level.
    if model.startswith("gemini-2"):
        return types.ThinkingConfig(thinking_budget=0 if "flash" in model else 128)
    return types.ThinkingConfig(thinking_level="low")


def _config(system: str, schema, model: str, temperature: float = 0.7):
    from google.genai import types

    return types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temperature,
        thinking_config=_thinking_config(model),
    )


def build_contents(history, audio: bytes | None, text: str | None, opening: bool = False):
    from google.genai import types

    contents = []
    for row in history:
        user = row["user_text"] or ("(start the scene)" if row["input_kind"] == "opening" else "(silence)")
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user)]))
        contents.append(types.Content(role="model", parts=[types.Part.from_text(text=row["tutor_text"])]))
    if opening:
        parts = [types.Part.from_text(text=prompts.OPENING_INSTRUCTION)]
    elif audio:
        parts = [
            types.Part.from_bytes(data=audio, mime_type="audio/wav"),
            types.Part.from_text(text=prompts.TURN_INSTRUCTION_AUDIO),
        ]
    else:
        parts = [types.Part.from_text(text=prompts.TURN_INSTRUCTION_TEXT.format(text=text or ""))]
    contents.append(types.Content(role="user", parts=parts))
    return contents


def _usage(model: str, meta) -> Usage:
    return Usage(
        model=model,
        input_tokens=int(getattr(meta, "prompt_token_count", 0) or 0),
        output_tokens=int(getattr(meta, "candidates_token_count", 0) or 0)
        + int(getattr(meta, "thoughts_token_count", 0) or 0),
    )


def _call(client, model, contents, config):
    """generate_content with one retry without thinking config if the model rejects it."""
    try:
        return client.models.generate_content(model=model, contents=contents, config=config)
    except Exception as exc:
        if "thinking" in str(exc).lower():
            config.thinking_config = None
            try:
                return client.models.generate_content(model=model, contents=contents, config=config)
            except Exception as exc2:
                raise GeminiError(_friendly(exc2)) from exc2
        raise GeminiError(_friendly(exc)) from exc


def _parse(response, schema):
    result = getattr(response, "parsed", None)
    if isinstance(result, schema):
        return result
    try:
        return schema.model_validate_json(response.text or "")
    except Exception as exc:
        raise GeminiError("Gemini returned an unexpected answer. Please try again.") from exc


def _check_input(audio, text, opening):
    if not opening and not audio and not (text and text.strip()):
        raise GeminiError("Nothing to send: record audio or type a message.")


def run_turn(client, model: str, scenario: dict, history, audio: bytes | None = None,
             text: str | None = None, opening: bool = False, learner: str = ""):
    """Non-streaming turn. Returns (TurnResult, Usage)."""
    _check_input(audio, text, opening)
    config = _config(prompts.system_prompt(scenario, learner), TurnResult, model)
    response = _call(client, model, build_contents(history, audio, text, opening), config)
    return _parse(response, TurnResult), _usage(model, getattr(response, "usage_metadata", None))


_FIELD_RE = {
    name: re.compile(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % name)
    for name in ("transcript", "german_reply")
}


def extract_field(buffer: str, name: str) -> str | None:
    """Return a complete string field from partial JSON, or None if not finished yet."""
    m = _FIELD_RE[name].search(buffer)
    if not m:
        return None
    try:
        return json.loads('"' + m.group(1) + '"')
    except json.JSONDecodeError:
        return None


def stream_turn(client, model: str, scenario: dict, history, audio: bytes | None = None,
                text: str | None = None, learner: str = "") -> Iterator[tuple]:
    """Yields ("reply", {"transcript", "german_reply"}) as soon as the reply is complete,
    then ("done", TurnResult, Usage)."""
    _check_input(audio, text, False)
    config = _config(prompts.system_prompt(scenario, learner), TurnResult, model)
    contents = build_contents(history, audio, text)
    try:
        stream = client.models.generate_content_stream(model=model, contents=contents, config=config)
        buffer, meta, sent = "", None, False
        for chunk in stream:
            buffer += chunk.text or ""
            meta = getattr(chunk, "usage_metadata", None) or meta
            if not sent:
                reply = extract_field(buffer, "german_reply")
                if reply is not None:
                    sent = True
                    yield "reply", {"transcript": extract_field(buffer, "transcript") or "",
                                    "german_reply": reply}
    except GeminiError:
        raise
    except Exception as exc:
        raise GeminiError(_friendly(exc)) from exc
    try:
        result = TurnResult.model_validate_json(buffer)
    except Exception as exc:
        raise GeminiError("Gemini returned an unexpected answer. Please try again.") from exc
    if not sent:
        yield "reply", {"transcript": result.transcript, "german_reply": result.german_reply}
    yield "done", result, _usage(model, meta)


def run_hint(client, model: str, scenario: dict, history, level: int):
    from google.genai import types

    lines = []
    for row in history[-8:]:
        if row["user_text"]:
            lines.append(f"Learner: {row['user_text']}")
        lines.append(f"Partner: {row['tutor_text']}")
    prompt = (
        f"Scene: {scenario['setting']}\nPartner role: {scenario['role']}\n"
        f"Learner's goal: {scenario['goal']}\n\nConversation so far:\n" + "\n".join(lines)
        + f"\n\nGive a level {level} hint."
    )
    config = _config(prompts.HINT_SYSTEM, Hint, model, temperature=0.5)
    response = _call(client, model, [types.Content(role="user", parts=[types.Part.from_text(text=prompt)])], config)
    return _parse(response, Hint), _usage(model, getattr(response, "usage_metadata", None))


def _single(client, model, system, schema, parts, temperature=0.4):
    from google.genai import types

    config = _config(system, schema, model, temperature=temperature)
    response = _call(client, model, [types.Content(role="user", parts=parts)], config)
    return _parse(response, schema), _usage(model, getattr(response, "usage_metadata", None))


def run_review(client, model: str, scenario: dict, transcript: str, learner: str = ""):
    from google.genai import types

    text = (f"Scenario: {scenario['title']}. Goal: {scenario['goal']}\n{learner}\n"
            f"SESSION TRANSCRIPT (corrections already given are marked):\n{transcript}")
    return _single(client, model, prompts.REVIEW_SYSTEM, SessionReview, [types.Part.from_text(text=text)])


def run_level(client, model: str, transcript: str):
    from google.genai import types

    return _single(client, model, prompts.LEVEL_SYSTEM, LevelResult,
                   [types.Part.from_text(text="LEVEL CHECK TRANSCRIPT:\n" + transcript)], temperature=0.2)


def run_drill_check(client, model: str, target: str, audio: bytes | None = None, text: str | None = None):
    from google.genai import types

    if not audio and not (text and text.strip()):
        raise GeminiError("Say or type the sentence first.")
    parts = [types.Part.from_text(text=f"Target sentence: {target}")]
    if audio:
        parts.append(types.Part.from_bytes(data=audio, mime_type="audio/wav"))
        parts.append(types.Part.from_text(text="The learner's attempt is the attached audio."))
    else:
        parts.append(types.Part.from_text(text=f"The learner typed: {text}"))
    return _single(client, model, prompts.DRILL_SYSTEM, DrillCheck, parts, temperature=0.2)


def list_models(client) -> list[str]:
    names = []
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        name = (m.name or "").removeprefix("models/")
        if "generateContent" in actions and name.startswith("gemini") and not any(
            bad in name for bad in ("tts", "image", "live", "embedding", "transcribe", "robotics")
        ):
            names.append(name)
    return sorted(set(names))


def _friendly(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "api key" in low or "api_key" in low or "permission" in low or "401" in msg or "403" in msg:
        return "Gemini rejected the API key. Check it in Settings."
    if "429" in msg or "quota" in low or "resource_exhausted" in low:
        return "Gemini rate limit or quota reached. Wait a minute and try again."
    if "404" in msg or "not found" in low:
        return "That Gemini model was not found. Pick another model in Settings."
    return f"Gemini error: {msg[:300]}"
