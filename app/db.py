"""SQLite storage with versioned migrations.

Never edit an old migration: add a new one to the end of MIGRATIONS.
PRAGMA user_version records how many have run, so updates upgrade the
database in place without losing learning history.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Callable, Union
from datetime import datetime, timezone

from . import config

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


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations. Backs up the database first if it has data."""
    current = schema_version(conn)
    if current >= len(MIGRATIONS):
        return current
    if current > 0:
        backup("pre-migration")
    for number in range(current, len(MIGRATIONS)):
        step = MIGRATIONS[number]
        with conn:
            if callable(step):
                step(conn)
            else:
                conn.executescript(step)
            conn.execute(f"PRAGMA user_version = {number + 1}")
    return schema_version(conn)


def backup(label: str = "backup") -> str | None:
    if not config.DB_FILE.exists():
        return None
    config.ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = config.BACKUP_DIR / f"tutor-{stamp}-{label}.db"
    src = sqlite3.connect(config.DB_FILE)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    _prune_backups(keep=10)
    return str(target)


def _prune_backups(keep: int) -> None:
    files = sorted(config.BACKUP_DIR.glob("tutor-*.db"))
    for old in files[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass


# ---- queries -------------------------------------------------------------

def new_session(conn, scenario_id: str = "free", kind: str = "chat") -> int:
    with conn:
        cur = conn.execute("INSERT INTO sessions (started_at, scenario_id, kind) VALUES (?, ?, ?)",
                           (now(), scenario_id, kind))
    return cur.lastrowid


def word_key(german: str) -> str:
    return " ".join(german.lower().split())


def upsert_word(conn, german: str, english: str, source: str = "gap", when: str | None = None) -> None:
    german, english = (german or "").strip(), (english or "").strip()
    if not german:
        return
    when = when or now()
    conn.execute(
        "INSERT INTO vocabulary (german, german_key, english, source, times_seen, created_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, 1, ?, ?)"
        " ON CONFLICT(german_key) DO UPDATE SET times_seen = times_seen + 1, last_seen_at = excluded.last_seen_at",
        (german, word_key(german), english, source, when, when))


def get_session(conn, session_id: int):
    return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()


def session_exists(conn, session_id: int) -> bool:
    return get_session(conn, session_id) is not None


def last_scenario(conn) -> str:
    row = conn.execute("SELECT scenario_id FROM sessions s WHERE EXISTS"
                       " (SELECT 1 FROM turns t WHERE t.session_id = s.id AND t.input_kind != 'opening')"
                       " ORDER BY id DESC LIMIT 1").fetchone()
    return row["scenario_id"] if row else "free"


def mark_goal_completed(conn, session_id: int) -> None:
    with conn:
        conn.execute("UPDATE sessions SET goal_completed = 1 WHERE id = ?", (session_id,))


def add_hint(conn, session_id: int) -> None:
    with conn:
        conn.execute("UPDATE sessions SET hints_used = hints_used + 1 WHERE id = ?", (session_id,))


def recent_turns(conn, session_id: int, limit: int = 12) -> list[sqlite3.Row]:
    rows = conn.execute(
        "SELECT id, user_text, tutor_text, input_kind FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT ?",
        (session_id, limit),
    ).fetchall()
    return list(reversed(rows))


def add_turn(conn, session_id, input_kind, user_text, tutor_text, audio_seconds, data_json) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO turns (session_id, created_at, input_kind, user_text, tutor_text, audio_seconds, data_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, now(), input_kind, user_text, tutor_text, audio_seconds, data_json),
        )
        conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now(), session_id))
    return cur.lastrowid


def add_usage(conn, session_id, model, input_tokens, output_tokens, cost_usd) -> None:
    with conn:
        conn.execute(
            "INSERT INTO usage (created_at, session_id, model, input_tokens, output_tokens, cost_usd)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (now(), session_id, model, input_tokens, output_tokens, cost_usd),
        )


def usage_summary(conn, session_id: int | None = None) -> dict:
    def total(where: str, args: tuple) -> dict:
        row = conn.execute(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens),0) AS inp,"
            " COALESCE(SUM(output_tokens),0) AS outp, COALESCE(SUM(cost_usd),0) AS cost"
            f" FROM usage {where}",
            args,
        ).fetchone()
        return {"calls": row["calls"], "input_tokens": row["inp"],
                "output_tokens": row["outp"], "cost_usd": round(row["cost"], 6)}

    today = datetime.now(timezone.utc).date().isoformat()
    return {
        "session": total("WHERE session_id = ?", (session_id,)) if session_id else None,
        "today": total("WHERE substr(created_at, 1, 10) = ?", (today,)),
        "all_time": total("", ()),
    }
