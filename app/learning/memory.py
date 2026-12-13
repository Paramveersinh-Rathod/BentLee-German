"""Learner memory: profile, mistakes, words, level checks, session reviews."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from ..core import db

LEVEL_CHECK_EVERY_DAYS = 21
MAX_INTERESTS = 15
MAX_NOTES = 20

CATEGORY_LABELS = {
    "article": "Articles (der/die/das)",
    "case": "Cases (dative/accusative)",
    "word_order": "Word order",
    "verb_form": "Verb forms",
    "tense": "Tenses",
    "preposition": "Prepositions",
    "vocabulary": "Word choice",
    "spelling": "Spelling/pronunciation",
    "naturalness": "Sounding natural",
    "other": "Other",
}


def _loads(text: str | None, default):
    try:
        return json.loads(text) if text else default
    except json.JSONDecodeError:
        return default


def get_profile(conn) -> dict:
    row = conn.execute("SELECT * FROM learner_profile WHERE id = 1").fetchone()
    return {
        "level": row["level"] if row else "",
        "level_checked_at": row["level_checked_at"] if row else None,
        "interests": _loads(row["interests_json"], []) if row else [],
        "notes": _loads(row["notes_json"], []) if row else [],
    }


def _save_lists(conn, interests: list[str], notes: list[str]) -> None:
    with conn:
        conn.execute("UPDATE learner_profile SET interests_json = ?, notes_json = ?, updated_at = ? WHERE id = 1",
                     (json.dumps(interests[-MAX_INTERESTS:], ensure_ascii=False),
                      json.dumps(notes[-MAX_NOTES:], ensure_ascii=False), db.now()))


def _merge(existing: list[str], new: list[str]) -> list[str]:
    seen = {x.lower().strip() for x in existing}
    out = list(existing)
    for item in new or []:
        item = (item or "").strip()
        if item and item.lower() not in seen:
            out.append(item)
            seen.add(item.lower())
    return out


def forget(conn, kind: str, value: str) -> dict:
    p = get_profile(conn)
    if kind == "interest":
        p["interests"] = [x for x in p["interests"] if x != value]
    elif kind == "note":
        p["notes"] = [x for x in p["notes"] if x != value]
    else:
        raise ValueError("kind must be 'interest' or 'note'")
    _save_lists(conn, p["interests"], p["notes"])
    return get_profile(conn)


def level_check_due(profile: dict) -> bool:
    if not profile["level_checked_at"]:
        return True
    checked = datetime.fromisoformat(profile["level_checked_at"])
    return datetime.now(timezone.utc) - checked > timedelta(days=LEVEL_CHECK_EVERY_DAYS)


def top_mistakes(conn, limit: int = 4) -> list[dict]:
    rows = conn.execute(
        "SELECT category, COUNT(*) AS n FROM mistakes GROUP BY category ORDER BY n DESC LIMIT ?", (limit,)
    ).fetchall()
    out = []
    for r in rows:
        ex = conn.execute("SELECT wrong, right FROM mistakes WHERE category = ? ORDER BY id DESC LIMIT 1",
                          (r["category"],)).fetchone()
        out.append({"category": r["category"], "label": CATEGORY_LABELS.get(r["category"], r["category"]),
                    "count": r["n"], "example_wrong": ex["wrong"], "example_right": ex["right"]})
    return out


# ---- per turn -------------------------------------------------------------

def record_turn(conn, session_id: int, turn_id: int, result) -> None:
    """Save this turn's corrections and new words."""
    with conn:
        for c in result.corrections:
            conn.execute(
                "INSERT INTO mistakes (session_id, turn_id, created_at, category, wrong, right, explanation)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, turn_id, db.now(), c.category, c.original, c.corrected, c.explanation))
        for w in result.new_words:
            db.upsert_word(conn, w.german, w.english, "gap")


# ---- prompt ---------------------------------------------------------------

def prompt_block(conn) -> str:
    """What the tutor should know about the learner. Empty string if nothing yet."""
    p = get_profile(conn)
    lines = []
    if p["level"]:
        lines.append(f"Estimated speaking level: {p['level']} (CEFR). Pitch your German just above this.")
    if p["interests"]:
        lines.append("Interests: " + ", ".join(p["interests"][-8:]) + ". Bring them up naturally when it fits.")
    if p["notes"]:
        lines.append("Facts about the learner: " + "; ".join(p["notes"][-10:]) + ".")
    tops = top_mistakes(conn, 4)
    if tops:
        lines.append("Recurring mistakes (prioritise these when correcting): " + "; ".join(
            f"{t['label']} ({t['count']}x, e.g. '{t['example_wrong']}' -> '{t['example_right']}')" for t in tops) + ".")
    if not lines:
        return ""
    return "\nTHE LEARNER\n" + "\n".join("- " + x for x in lines) + "\n"


# ---- level checks -----------------------------------------------------------

def save_level_check(conn, session_id: int, result) -> None:
    with conn:
        conn.execute("INSERT INTO level_checks (session_id, created_at, level, details_json) VALUES (?, ?, ?, ?)",
                     (session_id, db.now(), result.level, result.model_dump_json()))
        conn.execute("UPDATE learner_profile SET level = ?, level_checked_at = ?, updated_at = ? WHERE id = 1",
                     (result.level, db.now(), db.now()))
        conn.execute("UPDATE sessions SET reviewed_at = ?, summary_json = ? WHERE id = ?",
                     (db.now(), result.model_dump_json(), session_id))


def level_history(conn) -> list[dict]:
    rows = conn.execute("SELECT created_at, level FROM level_checks ORDER BY id DESC LIMIT 12").fetchall()
    return [{"date": r["created_at"][:10], "level": r["level"]} for r in rows]


# ---- session review ---------------------------------------------------------

def session_stats(conn, session_id: int) -> dict:
    row = conn.execute(
        "SELECT COALESCE(SUM(audio_seconds),0) AS secs,"
        " SUM(CASE WHEN input_kind != 'opening' THEN 1 ELSE 0 END) AS turns"
        " FROM turns WHERE session_id = ?", (session_id,)).fetchone()
    corrections = conn.execute("SELECT COUNT(*) FROM mistakes WHERE session_id = ?", (session_id,)).fetchone()[0]
    return {"speaking_seconds": round(row["secs"] or 0, 1), "user_turns": row["turns"] or 0,
            "corrections": corrections}


def session_transcript(conn, session_id: int) -> str:
    rows = conn.execute("SELECT id, user_text, tutor_text, input_kind FROM turns WHERE session_id = ? ORDER BY id",
                        (session_id,)).fetchall()
    lines = []
    for r in rows:
        if r["input_kind"] != "opening":
            lines.append(f"Learner: {r['user_text']}")
            for m in conn.execute("SELECT category, wrong, right FROM mistakes WHERE turn_id = ?", (r["id"],)):
                lines.append(f"   [correction/{m['category']}] '{m['wrong']}' -> '{m['right']}'")
        lines.append(f"Tutor: {r['tutor_text']}")
    return "\n".join(lines)


def save_review(conn, session_id: int, review) -> list[dict]:
    """Store the review, create drills, merge interests and notes. Returns drills."""
    p = get_profile(conn)
    with conn:
        conn.execute("UPDATE sessions SET reviewed_at = ?, summary_json = ? WHERE id = ?",
                     (db.now(), review.model_dump_json(), session_id))
        for d in review.drills[:3]:
            conn.execute("INSERT INTO drills (session_id, created_at, category, wrong, right, explanation)"
                         " VALUES (?, ?, ?, ?, ?, ?)",
                         (session_id, db.now(), d.category, d.wrong, d.right, d.explanation))
    _save_lists(conn, _merge(p["interests"], review.interests), _merge(p["notes"], review.learner_facts))
    return drills_for(conn, session_id)


def drills_for(conn, session_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM drills WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    return [dict(r) for r in rows]


def get_drill(conn, drill_id: int):
    return conn.execute("SELECT * FROM drills WHERE id = ?", (drill_id,)).fetchone()


def record_drill_attempt(conn, drill_id: int, passed: bool) -> dict:
    with conn:
        conn.execute("UPDATE drills SET attempts = attempts + 1, passed = MAX(passed, ?) WHERE id = ?",
                     (1 if passed else 0, drill_id))
    return dict(conn.execute("SELECT * FROM drills WHERE id = ?", (drill_id,)).fetchone())


def session_words(conn, session_id: int) -> list[dict]:
    rows = conn.execute("SELECT data_json FROM turns WHERE session_id = ?", (session_id,)).fetchall()
    out, seen = [], set()
    for r in rows:
        for w in _loads(r["data_json"], {}).get("new_words") or []:
            k = db.word_key(w.get("german", ""))
            if k and k not in seen:
                seen.add(k)
                out.append(w)
    return out


# ---- overview -------------------------------------------------------------

def overview(conn) -> dict:
    p = get_profile(conn)
    secs = conn.execute("SELECT COALESCE(SUM(audio_seconds),0) FROM turns").fetchone()[0]
    sessions = conn.execute("SELECT COUNT(*) FROM sessions WHERE EXISTS"
                            " (SELECT 1 FROM turns t WHERE t.session_id = sessions.id AND t.input_kind != 'opening')"
                            ).fetchone()[0]
    words = conn.execute("SELECT german, english, times_seen FROM vocabulary ORDER BY last_seen_at DESC LIMIT 60"
                         ).fetchall()
    word_count = conn.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0]
    return {
        **p,
        "level_check_due": level_check_due(p),
        "level_history": level_history(conn),
        "speaking_minutes": round((secs or 0) / 60, 1),
        "sessions": sessions,
        "word_count": word_count,
        "words": [dict(w) for w in words],
        "top_mistakes": top_mistakes(conn, 6),
    }
