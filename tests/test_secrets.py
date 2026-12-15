import os
import tempfile

os.environ.setdefault("BRICKS_DATA_DIR", tempfile.mkdtemp())
os.environ["BRICKS_SYNC_ON_START"] = "0"
os.environ["BRICKS_SCHEDULER"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app import config, prices, secrets_store  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Secret  # noqa: E402


def test_encrypt_roundtrip_salted_and_bound_to_name(monkeypatch):
    monkeypatch.setattr(config, "MASTER_KEY", "m" * 32)
    s1, t1 = secrets_store.encrypt("REBRICKABLE_API_KEY", "abc123")
    s2, t2 = secrets_store.encrypt("REBRICKABLE_API_KEY", "abc123")
    assert (s1, t1) != (s2, t2) and "abc123" not in t1          # random salt and nonce, no plain text
    assert secrets_store.decrypt("REBRICKABLE_API_KEY", s1, t1) == "abc123"
    assert secrets_store.decrypt("BRICKLINK_TOKEN", s1, t1) is None            # bound to the name
    monkeypatch.setattr(config, "MASTER_KEY", "x" * 32)
    assert secrets_store.decrypt("REBRICKABLE_API_KEY", s1, t1) is None        # wrong master key


def test_secrets_api_stores_ciphertext_and_never_returns_value(monkeypatch):
    monkeypatch.setattr(config, "MASTER_KEY", "k" * 32)
    monkeypatch.setattr(config, "REBRICKABLE_API_KEY", "")
    with TestClient(app) as c:
        assert c.put("/api/secrets/NOPE", json={"value": "x"}).status_code == 404
        assert c.put("/api/secrets/REBRICKABLE_API_KEY", json={"value": "   "}).status_code in (400, 422)
        assert c.put("/api/secrets/REBRICKABLE_API_KEY", json={"value": "SUPERSECRETKEY"}).status_code == 200
        with SessionLocal() as db:
            row = db.get(Secret, "REBRICKABLE_API_KEY")
            assert "SUPERSECRETKEY" not in row.token and "SUPERSECRETKEY" not in row.salt
        assert secrets_store.get("REBRICKABLE_API_KEY") == "SUPERSECRETKEY"
        page = c.get("/settings").text
        assert ">saved<" in page and "How to get BrickLink API keys" in page and "SUPERSECRETKEY" not in page
        for n, v in zip(secrets_store.BRICKLINK_NAMES, "abcd"):
            c.put(f"/api/secrets/{n}", json={"value": v})
        assert prices.BrickLinkProvider().configured()
        assert c.delete("/api/secrets/REBRICKABLE_API_KEY").json()["deleted"]
        assert secrets_store.get("REBRICKABLE_API_KEY") == ""
        for n in secrets_store.BRICKLINK_NAMES:
            c.delete(f"/api/secrets/{n}")
        assert not prices.BrickLinkProvider().configured()


def test_env_fallback_and_missing_master_key(monkeypatch):
    monkeypatch.setattr(config, "MASTER_KEY", "")
    monkeypatch.setattr(config, "REBRICKABLE_API_KEY", "from-env")
    with TestClient(app) as c:
        assert secrets_store.get("REBRICKABLE_API_KEY") == "from-env"
        assert c.put("/api/secrets/REBRICKABLE_API_KEY", json={"value": "x"}).status_code == 400
        assert "Saving is disabled" in c.get("/settings").text
