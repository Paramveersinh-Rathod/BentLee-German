"""SQLite storage with versioned migrations.

Never edit an old migration: add a new one to the end of MIGRATIONS.
PRAGMA user_version records how many have run, so updates upgrade the
database in place without losing learning history.
"""
from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timezone

from . import config

MIGRATIONS: list[str] = [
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
        with conn:
            conn.executescript(MIGRATIONS[number])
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

def new_session(conn, scenario_id: str = "free") -> int:
    with conn:
        cur = conn.execute("INSERT INTO sessions (started_at, scenario_id) VALUES (?, ?)", (now(), scenario_id))
    return cur.lastrowid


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
        "SELECT user_text, tutor_text, input_kind FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT ?",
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
