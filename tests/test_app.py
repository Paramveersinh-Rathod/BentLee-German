"""Run with:  python -m pytest -q   (no API key or network needed)."""
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from types import SimpleNamespace

import pytest

TMP = tempfile.mkdtemp()
os.environ["GT_DATA_DIR"] = TMP

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.ai import gemini, prompts  # noqa: E402
from app.ai import schemas as S  # noqa: E402
from app.api import deps  # noqa: E402
from app.core import config, db, migrations  # noqa: E402
from app.learning import memory, scenarios  # noqa: E402
from app.system import updater  # noqa: E402


def make_result(**over):
    base = dict(
        transcript="Ich habe gestern in Prag gewesen. How do I say receipt?",
        english_use="asked_how_to_say",
        corrections=[S.Correction(category="tense", original="habe … gewesen", corrected="bin … gewesen",
                                       explanation="'sein' takes 'sein' in the perfect tense.")],
        german_reply="Ah, du warst gestern in Prag! Brauchst du eine Quittung?",
        segments=[S.Segment(lang="de", text="Ich habe gestern in Prag gewesen."),
                  S.Segment(lang="en", text="How do I say receipt?")],
        new_words=[S.NewWord(english="receipt", german="die Quittung")],
        reply_english="Ah, you were in Prague yesterday! Do you need a receipt?",
        english_help="You can say «die Quittung».",
        goal_status="in_progress",
    )
    base.update(over)
    return S.TurnResult(**base)


META = SimpleNamespace(prompt_token_count=1000, candidates_token_count=200, thoughts_token_count=50)


class FakeModels:
    def __init__(self):
        self.calls = []
        self.next_result = None

    def _result(self):
        r = self.next_result or make_result()
        self.next_result = None
        return r

    def generate_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config, stream=False))
        schema = config.response_schema
        if schema is S.Hint:
            parsed = S.Hint(english="Ask about the price.", german="Was kostet …")
        elif schema is S.SessionReview:
            parsed = S.SessionReview(
                summary="Nice session. Watch the perfect tense.", went_well=["Clear greeting"],
                drills=[S.Drill(category="tense", wrong="Ich habe gestern in Prag gewesen",
                                     right="Ich bin gestern in Prag gewesen.", explanation="sein + gewesen")] * 4,
                interests=["football", "coding"], learner_facts=["studies in Prague"])
        elif schema is S.LevelResult:
            parsed = S.LevelResult(level="A2", confidence="medium", summary="Solid basics.",
                                        strengths=["greetings"], to_improve=["past tense"])
        elif schema is S.DrillCheck:
            said = contents[0].parts[-1].text
            parsed = S.DrillCheck(heard=said, correct="bin" in said, feedback="Good!" if "bin" in said else "Use 'bin'.")
        else:
            parsed = self._result()
        return SimpleNamespace(parsed=parsed, text=parsed.model_dump_json(), usage_metadata=META)

    def generate_content_stream(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config, stream=True))
        text = self._result().model_dump_json()
        for i in range(0, len(text), 17):  # deliberately awkward chunk size
            yield SimpleNamespace(text=text[i:i + 17], usage_metadata=None)
        yield SimpleNamespace(text="", usage_metadata=META)

    def list(self):
        return [SimpleNamespace(name="models/gemini-3.8-flash", supported_actions=["generateContent"]),
                SimpleNamespace(name="models/gemini-3.8-flash-tts", supported_actions=["generateContent"]),
                SimpleNamespace(name="models/text-embedding", supported_actions=["embedContent"])]


fake = FakeModels()
deps.client_factory = lambda key: SimpleNamespace(models=fake)


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        c.post("/api/settings", json={"gemini_api_key": "AIzaTEST9999",
                                      "price_input_per_m": 1.0, "price_output_per_m": 4.0})
        yield c


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        ev = data = None
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        events.append((ev, data))
    return events


# ---- database ------------------------------------------------------------

def test_upgrade_from_v01_database(tmp_path, monkeypatch):
    """A v0.1 database (migration 1 only, with data) upgrades without losing anything."""
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "tutor.db")
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    conn = db.connect()
    conn.executescript(migrations.MIGRATIONS[0]); conn.execute("PRAGMA user_version = 1")
    conn.execute("INSERT INTO sessions (started_at) VALUES ('2026-12-12T10:00:00+00:00')")
    conn.execute("INSERT INTO turns (session_id, created_at, input_kind, user_text, tutor_text, audio_seconds, data_json)"
                 " VALUES (1, 'x', 'voice', 'Hallo', 'Hallo!', 2.5, '{}')")
    conn.commit()
    assert db.migrate(conn) == len(migrations.MIGRATIONS)
    s = db.get_session(conn, 1)
    assert s["scenario_id"] == "free" and s["goal_completed"] == 0 and s["hints_used"] == 0
    assert conn.execute("SELECT audio_seconds FROM turns").fetchone()[0] == 2.5
    assert list((tmp_path / "backups").glob("*pre-migration.db")), "backup taken before migrating"


def test_migrations_idempotent():
    conn = db.connect()
    assert db.migrate(conn) == db.migrate(conn) == len(migrations.MIGRATIONS)


# ---- settings & status ---------------------------------------------------

def test_settings_masking(client):
    body = client.post("/api/settings", json={"github_repo": "https://github.com/me/german-voice-tutor/"}).json()
    assert body["gemini_api_key"].endswith("9999") and "TEST" not in body["gemini_api_key"]
    assert body["github_repo"] == "me/german-voice-tutor"
    client.post("/api/settings", json={"gemini_api_key": body["gemini_api_key"]})
    assert config.load_settings()["gemini_api_key"] == "AIzaTEST9999"


def test_status_and_static(client):
    st = client.get("/api/status").json()
    assert st["version"] == config.version() and st["configured"]
    assert set(st["tts"]["ready"]) == {"de", "en"}
    assert "German Voice Tutor" in client.get("/").text
    r = client.get("/static/js/main.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert client.get("/static/app.js").status_code == 404  # old single file removed


def test_models_filter(client):
    assert client.get("/api/models").json()["models"] == ["gemini-3.8-flash"]


# ---- scenarios & opening -------------------------------------------------

def test_scenarios_and_opening(client):
    data = client.get("/api/scenarios").json()
    ids = [s["id"] for s in data["scenarios"]]
    assert ids[0] == "free" and "bakery" in ids and len(ids) >= 10
    fake.next_result = make_result(transcript="", english_use="none", corrections=[], segments=[],
                                   new_words=[], english_help="", goal_status="not_started",
                                   german_reply="Guten Morgen! Was darf's sein?")
    r = client.post("/api/session/new", json={"scenario_id": "bakery"}).json()
    assert r["scenario"]["id"] == "bakery" and r["opening"]["german_reply"].startswith("Guten Morgen")
    system = fake.calls[-1].config.system_instruction
    assert "bakery" in system and "Was macht das?" in system
    with sqlite3.connect(config.DB_FILE) as c:
        kind = c.execute("SELECT input_kind FROM turns WHERE session_id=?", (r["session_id"],)).fetchone()[0]
    assert kind == "opening"


def test_unknown_scenario_falls_back_to_free(client):
    r = client.post("/api/session/new", json={"scenario_id": "nope", "opening": False}).json()
    assert r["scenario"]["id"] == "free" and r["opening"] is None


# ---- turns ----------------------------------------------------------------

def test_stream_turn_voice(client):
    sid = client.post("/api/session/new", json={"scenario_id": "bakery", "opening": False}).json()["session_id"]
    wav = b"RIFF" + b"\x00" * 100
    r = client.post("/api/turn/stream", data={"session_id": sid, "audio_seconds": "3.2"},
                    files={"audio": ("t.wav", wav, "audio/wav")})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    assert [e for e, _ in events] == ["reply", "done"]
    reply, done = events[0][1], events[1][1]
    assert reply["german_reply"].startswith("Ah, du warst") and reply["transcript"].startswith("Ich habe")
    assert done["result"]["new_words"][0]["german"] == "die Quittung"
    assert done["usage"]["output_tokens"] == 250
    assert done["usage"]["cost_usd"] == pytest.approx((1000 * 1.0 + 250 * 4.0) / 1e6)
    call = fake.calls[-1]
    assert call.stream and call.contents[-1].parts[0].inline_data.mime_type == "audio/wav"
    with sqlite3.connect(config.DB_FILE) as c:
        assert c.execute("SELECT audio_seconds FROM turns WHERE session_id=?", (sid,)).fetchone()[0] == pytest.approx(3.2)


def test_history_includes_opening(client):
    r = client.post("/api/session/new", json={"scenario_id": "cafe"}).json()
    client.post("/api/turn/stream", data={"session_id": r["session_id"], "text": "Einen Kaffee, bitte."})
    contents = fake.calls[-1].contents
    assert contents[0].parts[0].text == "(start the scene)" and contents[1].role == "model"
    assert "Einen Kaffee" in contents[-1].parts[0].text


def test_goal_completion_reported_once(client):
    sid = client.post("/api/session/new", json={"scenario_id": "bakery", "opening": False}).json()["session_id"]
    fake.next_result = make_result(goal_status="completed")
    first = parse_sse(client.post("/api/turn/stream", data={"session_id": sid, "text": "Was macht das?"}).text)[-1][1]
    fake.next_result = make_result(goal_status="completed")
    second = parse_sse(client.post("/api/turn/stream", data={"session_id": sid, "text": "Danke!"}).text)[-1][1]
    assert first["goal_just_completed"] is True and second["goal_just_completed"] is False


def test_free_chat_never_completes(client):
    sid = client.post("/api/session/new", json={"scenario_id": "free", "opening": False}).json()["session_id"]
    fake.next_result = make_result(goal_status="completed")
    done = parse_sse(client.post("/api/turn/stream", data={"session_id": sid, "text": "Hallo"}).text)[-1][1]
    assert done["goal_just_completed"] is False


def test_non_stream_turn_still_works(client):
    sid = client.post("/api/session/new", json={"opening": False}).json()["session_id"]
    r = client.post("/api/turn", data={"session_id": sid, "text": "Hallo"})
    assert r.status_code == 200 and r.json()["user_text"] == "Hallo"


def test_turn_errors(client):
    assert client.post("/api/turn/stream", data={"session_id": 99999, "text": "hi"}).status_code == 404
    sid = client.post("/api/session/new", json={"opening": False}).json()["session_id"]
    events = parse_sse(client.post("/api/turn/stream", data={"session_id": sid, "text": "  "}).text)
    assert events[0][0] == "error"


def test_stream_error_mid_way(client, monkeypatch):
    sid = client.post("/api/session/new", json={"opening": False}).json()["session_id"]

    def broken(**kw):
        yield SimpleNamespace(text='{"transcript": "x"', usage_metadata=None)
        raise RuntimeError("429 RESOURCE_EXHAUSTED")
    monkeypatch.setattr(fake, "generate_content_stream", broken)
    events = parse_sse(client.post("/api/turn/stream", data={"session_id": sid, "text": "Hallo"}).text)
    assert events[-1][0] == "error" and "rate limit" in events[-1][1]["detail"]


# ---- hints ------------------------------------------------------------------

def test_hint_ladder(client):
    sid = client.post("/api/session/new", json={"scenario_id": "bakery"}).json()["session_id"]
    r = client.post("/api/hint", json={"session_id": sid, "level": 9}).json()
    assert r["level"] == 4 and r["hint"]["german"].startswith("Was kostet")
    assert "level 4 hint" in fake.calls[-1].contents[0].parts[0].text
    with sqlite3.connect(config.DB_FILE) as c:
        assert c.execute("SELECT hints_used FROM sessions WHERE id=?", (sid,)).fetchone()[0] == 1


# ---- gemini helpers -----------------------------------------------------------

def test_extract_field_partial_json():
    full = make_result().model_dump_json()
    cut = full.index('"segments"')
    assert gemini.extract_field(full[:cut], "german_reply").startswith("Ah, du warst")
    half = full[: full.index('"german_reply"') + 25]
    assert gemini.extract_field(half, "german_reply") is None
    assert gemini.extract_field('{"german_reply": "Er sagt \\"Hallo\\" – schön"', "german_reply") == 'Er sagt "Hallo" – schön'


def test_schema_order_reply_before_slow_fields():
    order = list(S.TurnResult.model_fields)
    assert order.index("german_reply") < order.index("segments") < order.index("english_help")


def test_every_scenario_builds_a_prompt():
    for sc in scenarios.SCENARIOS:
        assert sc["goal"] in prompts.system_prompt(sc)


def test_eval_checker():
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_eval", config.APP_DIR / "evals" / "run_eval.py")
    ev = importlib.util.module_from_spec(spec); spec.loader.exec_module(ev)
    samples = json.loads((config.APP_DIR / "evals" / "samples.json").read_text(encoding="utf-8"))
    assert len(samples) == 20
    s09 = next(x for x in samples if x["id"].startswith("09"))
    good = make_result(english_use="asked_how_to_say", english_help="Say «Hafermilch».")
    assert ev.check(s09, good) == []
    bad = make_result(english_use="none", english_help="", new_words=[])
    assert len(ev.check(s09, bad)) == 3


# ---- v0.3 memory -------------------------------------------------------------

def test_upgrade_from_v02_backfills_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "tutor.db")
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    conn = db.connect()
    conn.executescript(migrations.MIGRATIONS[0]); conn.executescript(migrations.MIGRATIONS[1]); conn.execute("PRAGMA user_version = 2")
    old = json.dumps({"corrections": [{"original": "der Kaffee", "corrected": "einen Kaffee", "explanation": "acc"}],
                      "new_words": [{"english": "receipt", "german": "die Quittung"}]})
    conn.execute("INSERT INTO sessions (started_at, scenario_id) VALUES ('2026-12-12T10:00:00+00:00', 'bakery')")
    for _ in range(2):
        conn.execute("INSERT INTO turns (session_id, created_at, input_kind, user_text, tutor_text, audio_seconds, data_json)"
                     " VALUES (1, '2026-12-12T10:01:00+00:00', 'voice', 'x', 'y', 1, ?)", (old,))
    conn.commit()
    assert db.migrate(conn) == len(migrations.MIGRATIONS)
    assert conn.execute("SELECT COUNT(*) FROM mistakes WHERE category='other'").fetchone()[0] == 2
    w = conn.execute("SELECT german, times_seen FROM vocabulary").fetchall()
    assert [(r[0], r[1]) for r in w] == [("die Quittung", 2)]
    assert db.get_session(conn, 1)["kind"] == "chat"
    assert memory.get_profile(conn)["level"] == "" and memory.level_check_due(memory.get_profile(conn))


def test_turns_feed_memory_and_prompt(client):
    sid = client.post("/api/session/new", json={"scenario_id": "bakery", "opening": False}).json()["session_id"]
    client.post("/api/turn/stream", data={"session_id": sid, "text": "Ich habe gestern in Prag gewesen."})
    prof = client.get("/api/profile").json()
    assert prof["word_count"] >= 1 and any(w["german"] == "die Quittung" for w in prof["words"])
    assert prof["top_mistakes"][0]["category"] == "tense"
    client.post("/api/turn/stream", data={"session_id": sid, "text": "Noch was"})
    system = fake.calls[-1].config.system_instruction
    assert "THE LEARNER" in system and "Tenses" in system


def test_review_and_drills(client):
    sid = client.post("/api/session/new", json={"scenario_id": "bakery", "opening": False}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/review").status_code == 400  # nothing said yet
    client.post("/api/turn/stream", data={"session_id": sid, "audio_seconds": "4.0"},
                files={"audio": ("t.wav", b"RIFF" + b"\x00" * 50, "audio/wav")})
    r = client.post(f"/api/session/{sid}/review").json()
    assert r["review"]["summary"].startswith("Nice") and len(r["drills"]) == 3  # capped at 3
    assert r["stats"]["speaking_seconds"] == 4.0 and r["stats"]["user_turns"] == 1
    assert r["words"][0]["german"] == "die Quittung"
    calls_before = len(fake.calls)
    again = client.post(f"/api/session/{sid}/review").json()  # stored, no new Gemini call
    assert len(fake.calls) == calls_before and again["review"]["summary"] == r["review"]["summary"]
    prof = client.get("/api/profile").json()
    assert "football" in prof["interests"] and "studies in Prague" in prof["notes"]

    d = r["drills"][0]["id"]
    bad = client.post(f"/api/drill/{d}/check", data={"text": "Ich habe in Prag gewesen."}).json()
    assert bad["check"]["correct"] is False and bad["drill"]["attempts"] == 1 and bad["drill"]["passed"] == 0
    good = client.post(f"/api/drill/{d}/check", data={"text": "Ich bin gestern in Prag gewesen."}).json()
    assert good["drill"]["passed"] == 1 and good["drill"]["attempts"] == 2
    assert client.post("/api/drill/99999/check", data={"text": "x"}).status_code == 404


def test_forget_interest_and_note(client):
    prof = client.get("/api/profile").json()
    assert "coding" in prof["interests"]
    prof = client.post("/api/profile/forget", json={"kind": "interest", "value": "coding"}).json()
    assert "coding" not in prof["interests"]
    prof = client.post("/api/profile/forget", json={"kind": "note", "value": "studies in Prague"}).json()
    assert "studies in Prague" not in prof["notes"]
    assert client.post("/api/profile/forget", json={"kind": "x", "value": "y"}).status_code == 400


def test_placement_flow(client):
    r = client.post("/api/session/new", json={"scenario_id": "placement", "opening": False}).json()
    sid = r["session_id"]
    assert client.post("/api/level/assess", json={"session_id": sid}).status_code == 400  # too few answers
    last = None
    for i in range(6):
        last = parse_sse(client.post("/api/turn/stream", data={"session_id": sid, "text": f"Antwort {i}"}).text)[-1][1]
    assert last["placement"] == {"answered": 6, "needed": 6, "ready": True}
    assert "LEVEL CHECK RULES" in fake.calls[-1].config.system_instruction
    res = client.post("/api/level/assess", json={"session_id": sid}).json()
    assert res["result"]["level"] == "A2" and res["history"][0]["level"] == "A2"
    sc = client.get("/api/scenarios").json()
    assert sc["profile"]["level"] == "A2" and sc["profile"]["level_check_due"] is False
    assert "placement" not in [x["id"] for x in sc["scenarios"]] and sc["last"] != "placement"
    assert client.post(f"/api/session/{sid}/review").status_code == 400
    chat = client.post("/api/session/new", json={"scenario_id": "free", "opening": False}).json()["session_id"]
    assert client.post("/api/level/assess", json={"session_id": chat}).status_code == 400
    client.post("/api/turn/stream", data={"session_id": chat, "text": "Hallo"})
    assert "Estimated speaking level: A2" in fake.calls[-1].config.system_instruction


def test_level_due_after_three_weeks():
    old = {"level": "A2", "level_checked_at": "2026-01-01T00:00:00+00:00", "interests": [], "notes": []}
    assert memory.level_check_due(old)
    assert memory.level_check_due({**old, "level_checked_at": None})


# ---- updater ---------------------------------------------------------------

def test_version_compare():
    assert updater.is_newer("v0.2.0", "0.1.0")
    assert updater.is_newer("v0.10.0", "0.9.3")
    assert not updater.is_newer("v0.1.0", "0.1.0")
    assert not updater.is_newer("", "0.1.0")


def _zipball(version: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("me-german-voice-tutor-abc123/VERSION", version + "\n")
        z.writestr("me-german-voice-tutor-abc123/app/new_module.py", "X = 1\n")
        z.writestr("me-german-voice-tutor-abc123/.git/HEAD", "should be skipped")
    return buf.getvalue()


def test_install_zip(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "old.py").write_text("removed in release")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("mine")
    updater.install_zip(_zipball("0.2.0"), tmp_path)
    assert (tmp_path / "VERSION").read_text().strip() == "0.2.0"
    assert (tmp_path / "app" / "new_module.py").exists()
    assert not (tmp_path / "app" / "old.py").exists()  # removed in the new release
    assert (tmp_path / ".git" / "HEAD").read_text() == "mine"


def test_install_zip_rejects_foreign_archive(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x/readme.txt", "hi")
    with pytest.raises(updater.UpdateError):
        updater.install_zip(buf.getvalue(), tmp_path)


class FakeHTTP:
    def __init__(self, tag):
        self.tag = tag

    def get(self, url, headers=None):
        return SimpleNamespace(status_code=200, json=lambda: {
            "tag_name": self.tag, "name": self.tag, "body": "- New stuff",
            "zipball_url": "https://example/zip"}, text="")


def test_install_zip_deletes_files_removed_from_release(tmp_path):
    (tmp_path / "app" / "old_pkg").mkdir(parents=True)
    (tmp_path / "app" / "old_pkg" / "gone.py").write_text("old")
    (tmp_path / "app" / "__pycache__").mkdir()
    (tmp_path / "app" / "__pycache__" / "x.pyc").write_text("cache")
    (tmp_path / "notes.txt").write_text("user file outside managed folders")
    updater.install_zip(_zipball("0.4.0"), tmp_path)
    assert not (tmp_path / "app" / "old_pkg").exists()
    assert (tmp_path / "app" / "new_module.py").exists()
    assert (tmp_path / "app" / "__pycache__" / "x.pyc").exists()
    assert (tmp_path / "notes.txt").exists()


def test_remove_obsolete_files(tmp_path):
    (tmp_path / "app" / "static").mkdir(parents=True)
    (tmp_path / "app" / "gemini.py").write_text("old")
    (tmp_path / "app" / "static" / "app.js").write_text("old")
    (tmp_path / "app" / "keep.py").write_text("new")
    removed = updater.remove_obsolete_files(tmp_path)
    assert sorted(removed) == ["app/gemini.py", "app/static/app.js"] and (tmp_path / "app" / "keep.py").exists()


def test_update_repo_defaults_to_official(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    (tmp_path / "settings.json").write_text('{"github_repo": "", "model": "x"}')  # saved by an old version
    assert config.load_settings()["github_repo"] == "Paramveersinh-Rathod/BentLee-German"


def test_check_update():
    info = updater.check("me/repo", http=FakeHTTP("v9.0.0"))
    assert info["update_available"] and info["notes"] == "- New stuff"
    assert not updater.check("me/repo", http=FakeHTTP("v0.0.1"))["update_available"]
    assert updater.check("", http=FakeHTTP("v9.0.0"))["configured"] is False
