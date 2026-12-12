"""One Gemini call per conversation turn, returning structured JSON."""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field

from . import prompts


class Correction(BaseModel):
    original: str = Field(description="The learner's words containing the error, as said")
    corrected: str = Field(description="The corrected or more natural version")
    explanation: str = Field(description="One short sentence in English")


class TurnResult(BaseModel):
    transcript: str = Field(description="Exactly what the learner said, mistakes kept")
    corrections: list[Correction] = Field(description="At most 2 corrections")
    german_reply: str = Field(description="Your German reply ending with a follow-up question")
    reply_english: str = Field(description="English translation of german_reply")
    english_help: str = Field(description="Short English help, or empty string")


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


def build_contents(history, audio: bytes | None, text: str | None):
    from google.genai import types

    contents = []
    for row in history:
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=row["user_text"] or "(silence)")]))
        contents.append(types.Content(role="model", parts=[types.Part.from_text(text=row["tutor_text"])]))
    if audio:
        parts = [
            types.Part.from_bytes(data=audio, mime_type="audio/wav"),
            types.Part.from_text(text=prompts.TURN_INSTRUCTION_AUDIO),
        ]
    else:
        parts = [types.Part.from_text(text=prompts.TURN_INSTRUCTION_TEXT.format(text=text or ""))]
    contents.append(types.Content(role="user", parts=parts))
    return contents


def run_turn(client, model: str, history, audio: bytes | None = None, text: str | None = None):
    """Returns (TurnResult, Usage). Raises GeminiError with a readable message."""
    from google.genai import types

    if not audio and not (text and text.strip()):
        raise GeminiError("Nothing to send: record audio or type a message.")

    config = types.GenerateContentConfig(
        system_instruction=prompts.SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=TurnResult,
        temperature=0.7,
        thinking_config=_thinking_config(model),
    )
    contents = build_contents(history, audio, text)
    try:
        response = client.models.generate_content(model=model, contents=contents, config=config)
    except Exception as exc:  # retry once without thinking config (older/odd models reject it)
        if "thinking" in str(exc).lower():
            config.thinking_config = None
            try:
                response = client.models.generate_content(model=model, contents=contents, config=config)
            except Exception as exc2:
                raise GeminiError(_friendly(exc2)) from exc2
        else:
            raise GeminiError(_friendly(exc)) from exc

    result = getattr(response, "parsed", None)
    if not isinstance(result, TurnResult):
        try:
            result = TurnResult.model_validate_json(response.text or "")
        except Exception as exc:
            raise GeminiError("Gemini returned an unexpected answer. Please try again.") from exc

    meta = getattr(response, "usage_metadata", None)
    usage = Usage(
        model=model,
        input_tokens=int(getattr(meta, "prompt_token_count", 0) or 0),
        output_tokens=int(getattr(meta, "candidates_token_count", 0) or 0)
        + int(getattr(meta, "thoughts_token_count", 0) or 0),
    )
    return result, usage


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
