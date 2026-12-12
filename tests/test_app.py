"""Run with:  python -m pytest -q   (no API key or network needed)."""
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

TMP = tempfile.mkdtemp()
os.environ["GT_DATA_DIR"] = TMP

from fastapi.testclient import TestClient  # noqa: E402

from app import config, db, gemini, main, updater  # noqa: E402


class FakeModels:
    def __init__(self):
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config))
        result = gemini.TurnResult(
            transcript="Ich habe gestern in Prag gewesen",
            corrections=[gemini.Correction(original="habe … gewesen", corrected="bin … gewesen",
                                           explanation="'sein' takes 'sein' in the perfect tense.")],
            german_reply="Ah, du warst gestern in Prag! Was hast du da gemacht?",
            reply_english="Ah, you were in Prague yesterday! What did you do there?",
            english_help="",
        )
        return SimpleNamespace(parsed=result, text=result.model_dump_json(),
                               usage_metadata=SimpleNamespace(prompt_token_count=1000,
                                                              candidates_token_count=200,
                                                              thoughts_token_count=50))

    def list(self):
        return [SimpleNamespace(name="models/gemini-3.8-flash", supported_actions=["generateContent"]),
                SimpleNamespace(name="models/gemini-3.8-flash-tts", supported_actions=["generateContent"]),
                SimpleNamespace(name="models/text-embedding", supported_actions=["embedContent"])]


fake_models = FakeModels()
main.client_factory = lambda key: SimpleNamespace(models=fake_models)


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


def test_migrations_and_backup():
    conn = db.connect()
    assert db.migrate(conn) == len(db.MIGRATIONS)
    assert db.migrate(conn) == len(db.MIGRATIONS)  # idempotent
    sid = db.new_session(conn)
    db.add_turn(conn, sid, "text", "hallo", "Hallo!", 0, "{}")
    path = db.backup("test")
    assert path and sqlite3.connect(path).execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 1


def test_settings_masking(client):
    r = client.post("/api/settings", json={"gemini_api_key": "  AIzaSECRET1234 ",
                                            "github_repo": "https://github.com/me/german-voice-tutor/"})
    body = r.json()
    assert body["gemini_api_key"].endswith("1234") and "SECRET" not in body["gemini_api_key"]
    assert body["github_repo"] == "me/german-voice-tutor"
    # Sending the masked value back keeps the real key.
    client.post("/api/settings", json={"gemini_api_key": body["gemini_api_key"]})
    assert config.load_settings()["gemini_api_key"] == "AIzaSECRET1234"


def test_voice_turn_and_cost(client):
    client.post("/api/settings", json={"price_input_per_m": 1.0, "price_output_per_m": 4.0})
    sid = client.post("/api/session/new").json()["session_id"]
    wav = b"RIFF" + b"\x00" * 100
    r = client.post("/api/turn", data={"session_id": sid, "audio_seconds": "3.2"},
                    files={"audio": ("t.wav", wav, "audio/wav")})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["result"]["corrections"][0]["corrected"] == "bin … gewesen"
    assert data["usage"]["output_tokens"] == 250
    assert data["usage"]["cost_usd"] == pytest.approx((1000 * 1.0 + 250 * 4.0) / 1e6)
    assert data["totals"]["session"]["calls"] == 1
    call = fake_models.calls[-1]
    assert call.contents[-1].parts[0].inline_data.mime_type == "audio/wav"
    assert call.config.response_mime_type == "application/json"

    # Second turn sends history.
    client.post("/api/turn", data={"session_id": sid, "text": "Ich war im Kino."})
    contents = fake_models.calls[-1].contents
    assert len(contents) == 3 and contents[1].role == "model"
    with sqlite3.connect(config.DB_FILE) as c:
        row = c.execute("SELECT audio_seconds FROM turns WHERE session_id=? ORDER BY id LIMIT 1", (sid,)).fetchone()
    assert row[0] == pytest.approx(3.2)


def test_turn_errors(client):
    assert client.post("/api/turn", data={"session_id": 99999, "text": "hi"}).status_code == 404
    sid = client.post("/api/session/new").json()["session_id"]
    assert client.post("/api/turn", data={"session_id": sid, "text": "  "}).status_code == 400


def test_models_filter(client):
    assert client.get("/api/models").json()["models"] == ["gemini-3.8-flash"]


def test_status_and_static(client):
    st = client.get("/api/status").json()
    assert st["version"] == config.version() and st["configured"]
    assert "German Voice Tutor" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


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
    (tmp_path / "app" / "old.py").write_text("keep")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("mine")
    updater.install_zip(_zipball("0.2.0"), tmp_path)
    assert (tmp_path / "VERSION").read_text().strip() == "0.2.0"
    assert (tmp_path / "app" / "new_module.py").exists()
    assert (tmp_path / "app" / "old.py").read_text() == "keep"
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
        if "releases/latest" in url:
            return SimpleNamespace(status_code=200, json=lambda: {
                "tag_name": self.tag, "name": self.tag, "body": "- New stuff",
                "zipball_url": "https://example/zip"}, text="")
        return SimpleNamespace(status_code=200, content=_zipball(self.tag.lstrip("v")))


def test_check_update():
    info = updater.check("me/repo", http=FakeHTTP("v9.0.0"))
    assert info["update_available"] and info["notes"] == "- New stuff"
    assert not updater.check("me/repo", http=FakeHTTP("v0.0.1"))["update_available"]
    assert updater.check("", http=FakeHTTP("v9.0.0"))["configured"] is False
