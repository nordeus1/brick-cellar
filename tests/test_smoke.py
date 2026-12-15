import os, tempfile
os.environ["BRICKS_DATA_DIR"] = tempfile.mkdtemp()
os.environ["BRICKS_SYNC_ON_START"] = "0"
os.environ["BRICKS_SCHEDULER"] = "0"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import BrickSet, Minifig, SetMinifig, Theme  # noqa: E402


def seed():
    with SessionLocal() as db:
        db.add_all([Theme(id=1, name="Star Wars"),
                    BrickSet(set_num="75192-1", name="Millennium Falcon", year=2017, theme_id=1, num_parts=7541),
                    BrickSet(set_num="30752-1", name="Future Batmobile", year=2099, theme_id=1, num_parts=0),
                    Minifig(fig_num="fig-000001", name="Han Solo", num_parts=4)])
        db.commit()
        db.add(SetMinifig(set_num="75192-1", fig_num="fig-000001", quantity=1))
        db.commit()


def test_flow():
    with TestClient(app) as c:
        seed()
        assert c.get("/api/health").json()["status"] == "ok"
        for p in ["/", "/sets", "/minifigs", "/collection", "/settings", "/sets/75192-1", "/sets?q=falcon",
                  "/sets?q=&theme=&page=1", "/sets?theme=1", "/minifigs/fig-000001"]:
            assert c.get(p).status_code == 200, p
        assert "Millennium" in c.get("/sets?q=falcon").text
        assert "Millennium" in c.get("/minifigs/fig-000001").text  # minifig page lists its sets
        assert c.get("/minifigs/nope").status_code == 404
        released = c.get("/sets").text
        assert "Millennium" in released and "Future Batmobile" not in released   # upcoming sets are not in the default tab
        upcoming = c.get("/sets?tab=upcoming").text
        assert "2099 (upcoming) · parts n/a" in upcoming and "Millennium" not in upcoming and "0 pcs" not in upcoming
        assert "Future Batmobile" in c.get("/sets?tab=upcoming&q=batmobile&theme=&page=1").text
        body = c.get("/sets?q=falcon").text
        assert "75192 ·" in body and "75192-1 ·" not in body          # number shown without the -1 suffix
        assert "cdn.rebrickable.com/media/sets/75192-1.jpg" in body    # image fallback when img_url is empty
        assert "images.brickset.com/sets/images/75192-1.jpg" in body and "img.bricklink.com/ItemImage/SN/0/75192-1.png" in body
        assert "fig-000001" in c.get("/minifigs").text
        assert "/sets?q=75192" and "Millennium" in c.get("/sets?q=75192").text   # search by bare number
        r = c.post("/api/collection", json={"kind": "set", "item_id": "75192-1", "purchase_price": 500})
        assert r.status_code == 200
        cid = r.json()["id"]
        assert c.post("/api/collection", json={"kind": "set", "item_id": "nope"}).status_code == 404
        assert c.patch(f"/api/collection/{cid}", json={"manual_price": 800}).status_code == 200
        assert "800.00" in c.get("/collection").text
        assert "75192-1" in c.get("/api/export.csv").text
        assert c.patch(f"/api/collection/{cid}", json={"quantity": 0}).json()["deleted"]


def test_fresh_and_legacy_db_migrate(tmp_path, monkeypatch):
    """Fresh DB gets the schema; a pre-Alembic (v0.1.x) DB is stamped and keeps its data."""
    import sqlalchemy as sa
    from app import db as dbmod
    # legacy: tables from create_all, no alembic_version
    legacy = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    dbmod.Base.metadata.create_all(legacy)
    with legacy.begin() as c:
        c.execute(sa.text("INSERT INTO sets (set_num, name) VALUES ('1-1', 'Old set')"))
    monkeypatch.setattr(dbmod, "engine", legacy)
    dbmod.init_db()
    with legacy.connect() as c:
        assert c.execute(sa.text("SELECT name FROM sets")).scalar() == "Old set"
        assert c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == "0001"
    # fresh
    fresh = sa.create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    monkeypatch.setattr(dbmod, "engine", fresh)
    dbmod.init_db()
    assert "collection" in sa.inspect(fresh).get_table_names()
