import os
import tempfile
from datetime import date, datetime, timedelta

os.environ.setdefault("BRICKS_DATA_DIR", tempfile.mkdtemp())
os.environ["BRICKS_SYNC_ON_START"] = "0"
os.environ["BRICKS_SCHEDULER"] = "0"

from fastapi.testclient import TestClient  # noqa: E402
from app import auth, backup, config, scheduler  # noqa: E402
from app.main import app  # noqa: E402


def test_login_flow(monkeypatch):
    monkeypatch.setattr(config, "PASSWORD", "s3cret")
    with TestClient(app, follow_redirects=False) as c:
        assert c.get("/api/health").status_code == 200                      # always open
        assert c.get("/manifest.webmanifest").status_code == 200
        assert c.get("/sw.js").status_code == 200
        r = c.get("/sets")
        assert r.status_code == 303 and r.headers["location"].startswith("/login")
        assert c.get("/api/export.csv").status_code == 401                  # API: 401, not a redirect
        assert c.post("/login", data={"password": "nope", "next": "/"}).status_code == 401
        r = c.post("/login", data={"password": "s3cret", "next": "/sets"})
        assert r.status_code == 303 and r.headers["location"] == "/sets"
        assert c.get("/sets").status_code == 200                            # cookie set by the client
        assert "Sign out" in c.get("/").text
        c.post("/logout")
        assert c.get("/sets").status_code == 303


def test_login_helpers(monkeypatch):
    monkeypatch.setattr(config, "PASSWORD", "pw")
    assert auth.safe_next("//evil.example") == "/" and auth.safe_next("https://x") == "/" and auth.safe_next("/sets") == "/sets"
    assert auth.valid_token(auth.make_token()) and not auth.valid_token("1.deadbeef") and not auth.valid_token(None)
    monkeypatch.setattr(config, "SESSION_DAYS", -1)
    assert not auth.valid_token(auth.make_token())                           # expired
    for _ in range(5):
        auth.record_failure("1.2.3.4")
    assert auth.throttled("1.2.3.4") and not auth.throttled("5.6.7.8")


def test_no_login_when_password_empty(monkeypatch):
    monkeypatch.setattr(config, "PASSWORD", "")
    with TestClient(app) as c:
        assert c.get("/sets").status_code == 200


def test_backup_download_and_rotation(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "b")
    monkeypatch.setattr(config, "BACKUP_KEEP", 2)
    monkeypatch.setattr(config, "PASSWORD", "")
    with TestClient(app) as c:
        r = c.get("/api/backup")
        assert r.status_code == 200 and r.content.startswith(b"SQLite format 3")
        for d in (1, 2, 3):
            assert backup.auto_backup(date(2026, 1, d)) is not None
        assert backup.auto_backup(date(2026, 1, 3)) is None                  # one per day
        names = sorted(p.name for p in (tmp_path / "b").glob("bricks-auto-*.db"))
        assert names == ["bricks-auto-20260102.db", "bricks-auto-20260103.db"]
        assert c.post("/api/backup/now").status_code == 200
        assert "Download backup" in c.get("/settings").text


def test_scheduler_due():
    now = datetime(2026, 1, 10)
    assert scheduler.due(None, 7, now)
    assert not scheduler.due((now - timedelta(days=3)).isoformat(), 7, now)
    assert scheduler.due((now - timedelta(days=8)).isoformat(), 7, now)
    assert not scheduler.due(None, 0, now)                                    # 0 = off
