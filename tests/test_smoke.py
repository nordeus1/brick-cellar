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
        for col in ("purchase_date", "store", "box_condition", "status"):   # columns added after v0.1.x
            c.execute(sa.text(f"ALTER TABLE collection DROP COLUMN {col}"))
        c.execute(sa.text("DROP TABLE price_history"))      # tables added after v0.1.x
        c.execute(sa.text("DROP TABLE value_snapshots"))
        c.execute(sa.text("DROP TABLE secrets"))
        c.execute(sa.text("DROP TABLE set_retirement"))
        c.execute(sa.text("DROP TABLE set_extra"))
        c.execute(sa.text("DROP TABLE deal_items"))
        c.execute(sa.text("INSERT INTO sets (set_num, name) VALUES ('1-1', 'Old set')"))
    monkeypatch.setattr(dbmod, "engine", legacy)
    dbmod.init_db()
    with legacy.connect() as c:
        assert c.execute(sa.text("SELECT name FROM sets")).scalar() == "Old set"
        assert c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == "0006"   # stamped 0001, then upgraded
        assert "store" in [r[1] for r in c.execute(sa.text("PRAGMA table_info(collection)"))]
    # fresh
    fresh = sa.create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    monkeypatch.setattr(dbmod, "engine", fresh)
    dbmod.init_db()
    assert "collection" in sa.inspect(fresh).get_table_names()


def test_filters_items_and_completeness():
    from app.models import BrickSet as S, Minifig as M, SetMinifig as SM
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([S(set_num="1-1", name="Old Castle", year=1990, theme_id=1, num_parts=100),
                        S(set_num="2-1", name="New Castle", year=2020, theme_id=1, num_parts=900),
                        M(fig_num="fig-a", name="Knight", num_parts=3), M(fig_num="fig-b", name="Archer", num_parts=3)])
            db.commit()
            db.add_all([SM(set_num="2-1", fig_num="fig-a", quantity=1), SM(set_num="2-1", fig_num="fig-b", quantity=2)])
            db.commit()
        # filters and sorting
        t = c.get("/sets?q=castle&year_from=2000").text
        assert "New Castle" in t and "Old Castle" not in t
        t = c.get("/sets?q=castle&sort=parts&dir=asc").text
        assert t.index("Old Castle") < t.index("New Castle")
        assert "Old Castle" in c.get("/sets?q=castle&year_to=2000&owned=no").text
        assert c.get("/sets?sort=bogus&dir=sideways&year_from=abc").status_code == 200
        assert c.get("/minifigs?owned=no&sort=parts").status_code == 200 and c.get("/minifigs?sort=price").status_code == 200
        assert c.get("/sets?sort=price").status_code == 200
        # own the set (new) -> missing minifigs page and set page
        sid = c.post("/api/collection", json={"kind": "set", "item_id": "2-1", "quantity": 2}).json()["id"]
        miss = c.get("/missing").text
        assert "Knight" in miss and "Archer" in miss and "0 of 6 minifigures owned" in miss     # (1+2) per copy x 2
        assert "0 of 6" in c.get("/sets/2-1").text
        c.post("/api/collection", json={"kind": "minifig", "item_id": "fig-a", "quantity": 2})
        assert "2 of 6" in c.get("/sets/2-1").text and "Knight" not in c.get("/missing").text.split("Archer")[0].split("find")[-1]
        assert "Owned" in c.get("/sets?owned=yes").text and "Old Castle" not in c.get("/sets?q=castle&owned=yes").text
        # edit item details
        r = c.patch(f"/api/collection/{sid}", json={"store": "Shop", "purchase_date": "2026-03-01",
                                                      "box_condition": "mint", "status": "sealed", "notes": "gift"})
        assert r.status_code == 200
        assert c.patch(f"/api/collection/{sid}", json={"status": "weird"}).status_code == 422
        page = c.get("/collection").text
        assert "Shop" in page and "2026-03-01" in page and "sealed" in page and "Minifigs 2/6" in page
        assert "2026-03-01" in c.get("/api/export.csv").text
        # condition change colliding with an existing row -> 409
        c.post("/api/collection", json={"kind": "set", "item_id": "2-1", "condition": "used"})
        assert c.patch(f"/api/collection/{sid}", json={"condition": "used"}).status_code == 409
        assert c.get("/").status_code == 200
