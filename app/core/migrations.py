"""Database migrations, applied in order by db.migrate().

RULES
- Never edit or reorder an existing migration: users' databases already ran it.
- Add new changes as a NEW entry at the end of MIGRATIONS.
- A migration is SQL text, or a function(conn) for data changes (backfills).
"""
from __future__ import annotations

import json
import sqlite3
from typing import Callable, Union

from .db import upsert_word


def _migration_3(conn: sqlite3.Connection) -> None:
    """v0.3.0: learner memory. Also backfills mistakes and words from v0.2 turns."""
    conn.executescript("""
    CREATE TABLE learner_profile (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        level TEXT NOT NULL DEFAULT '',
        level_checked_at TEXT,
        interests_json TEXT NOT NULL DEFAULT '[]',
        notes_json TEXT NOT NULL DEFAULT '[]',
        updated_at TEXT
    );
    INSERT INTO learner_profile (id) VALUES (1);
    CREATE TABLE mistakes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        turn_id INTEGER,
        created_at TEXT NOT NULL,
        category TEXT NOT NULL,
        wrong TEXT NOT NULL,
        right TEXT NOT NULL,
        explanation TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX idx_mistakes_category ON mistakes(category);
    CREATE TABLE vocabulary (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        german TEXT NOT NULL,
        german_key TEXT NOT NULL UNIQUE,
        english TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'gap',
        times_seen INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL
    );
    CREATE TABLE level_checks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER,
        created_at TEXT NOT NULL,
        level TEXT NOT NULL,
        details_json TEXT NOT NULL
    );
    CREATE TABLE drills (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        category TEXT NOT NULL,
        wrong TEXT NOT NULL,
        right TEXT NOT NULL,
        explanation TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        passed INTEGER NOT NULL DEFAULT 0
    );
    ALTER TABLE sessions ADD COLUMN kind TEXT NOT NULL DEFAULT 'chat';
    ALTER TABLE sessions ADD COLUMN reviewed_at TEXT;
    ALTER TABLE sessions ADD COLUMN summary_json TEXT;
    """)
    rows = conn.execute("SELECT id, session_id, created_at, data_json FROM turns").fetchall()
    for row in rows:
        try:
            data = json.loads(row["data_json"] or "{}")
        except json.JSONDecodeError:
            continue
        for c in data.get("corrections") or []:
            conn.execute(
                "INSERT INTO mistakes (session_id, turn_id, created_at, category, wrong, right, explanation)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (row["session_id"], row["id"], row["created_at"], c.get("category") or "other",
                 c.get("original", ""), c.get("corrected", ""), c.get("explanation", "")))
        for w in data.get("new_words") or []:
            upsert_word(conn, w.get("german", ""), w.get("english", ""), "gap", row["created_at"])


Migration = Union[str, Callable[[sqlite3.Connection], None]]

MIGRATIONS: list[Migration] = [
    # 1 (v0.1.0): sessions, turns, API usage
    """
    CREATE TABLE sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        ended_at TEXT
    );
    CREATE TABLE turns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL REFERENCES sessions(id),
        created_at TEXT NOT NULL,
        input_kind TEXT NOT NULL,          -- 'voice' or 'text'
        user_text TEXT NOT NULL,           -- transcript of what I said
        tutor_text TEXT NOT NULL,          -- tutor's German reply
        audio_seconds REAL NOT NULL DEFAULT 0,
        data_json TEXT NOT NULL            -- full structured result
    );
    CREATE INDEX idx_turns_session ON turns(session_id);
    CREATE TABLE usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        session_id INTEGER,
        model TEXT NOT NULL,
        input_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        cost_usd REAL NOT NULL
    );
    """,
    # 2 (v0.2.0): scenarios, goal tracking, hint counter
    """
    ALTER TABLE sessions ADD COLUMN scenario_id TEXT NOT NULL DEFAULT 'free';
    ALTER TABLE sessions ADD COLUMN goal_completed INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE sessions ADD COLUMN hints_used INTEGER NOT NULL DEFAULT 0;
    """,
    # 3 (v0.3.0): learner memory
    _migration_3,
]
