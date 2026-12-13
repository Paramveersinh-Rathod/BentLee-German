"""Structured data shapes Gemini returns. Field order = generation order."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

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
