"""SQLite connection, migrations runner, backups and core queries.

Migrations live in migrations.py. PRAGMA user_version records how many have
run, so updates upgrade the database in place without losing history.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from . import config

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
    from .migrations import MIGRATIONS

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


def user_turn_count(conn, session_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM turns WHERE session_id = ? AND input_kind != 'opening'",
                        (session_id,)).fetchone()[0]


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
