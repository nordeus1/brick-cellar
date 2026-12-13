import os, tempfile
os.environ["LEGO_DATA_DIR"] = tempfile.mkdtemp()
os.environ["LEGO_SYNC_ON_START"] = "0"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import LegoSet, Minifig, SetMinifig, Theme  # noqa: E402


def seed():
    with SessionLocal() as db:
        db.add_all([Theme(id=1, name="Star Wars"),
                    LegoSet(set_num="75192-1", name="Millennium Falcon", year=2017, theme_id=1, num_parts=7541),
                    Minifig(fig_num="fig-000001", name="Han Solo", num_parts=4)])
        db.commit()
        db.add(SetMinifig(set_num="75192-1", fig_num="fig-000001", quantity=1))
        db.commit()


def test_flow():
    with TestClient(app) as c:
        seed()
        assert c.get("/api/health").json()["status"] == "ok"
        for p in ["/", "/sets", "/minifigs", "/collection", "/settings", "/sets/75192-1", "/sets?q=falcon"]:
            assert c.get(p).status_code == 200, p
        assert "Millennium" in c.get("/sets?q=falcon").text
        r = c.post("/api/collection", json={"kind": "set", "item_id": "75192-1", "purchase_price": 500})
        assert r.status_code == 200
        cid = r.json()["id"]
        assert c.post("/api/collection", json={"kind": "set", "item_id": "nope"}).status_code == 404
        assert c.patch(f"/api/collection/{cid}", json={"manual_price": 800}).status_code == 200
        assert "800.00" in c.get("/collection").text
        assert "75192-1" in c.get("/api/export.csv").text
        assert c.patch(f"/api/collection/{cid}", json={"quantity": 0}).json()["deleted"]
