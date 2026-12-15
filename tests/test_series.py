import os
import tempfile

os.environ.setdefault("BRICKS_DATA_DIR", tempfile.mkdtemp())
os.environ["BRICKS_SYNC_ON_START"] = "0"
os.environ["BRICKS_SCHEDULER"] = "0"

from fastapi.testclient import TestClient  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import _natural, app  # noqa: E402
from app.models import BrickSet, Minifig, SetMinifig, Theme  # noqa: E402


def test_natural_sort_orders_series_numbers():
    labels = ["Series 29", "Series 3", "Series 100", "Series 4"]
    assert sorted(labels, key=_natural) == ["Series 3", "Series 4", "Series 29", "Series 100"]


def test_series_pages_filters_and_bulk_add():
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=700, name="Collectible Minifigures"), Theme(id=701, name="Series 29", parent_id=700),
                        Theme(id=702, name="Series 3", parent_id=700),
                        BrickSet(set_num="71045-1", name="Pack 29a", year=2024, theme_id=701),
                        BrickSet(set_num="71046-1", name="Pack 29b", year=2024, theme_id=701),
                        BrickSet(set_num="8803-1", name="Pack 3a", year=2010, theme_id=702)])
            db.commit()
            db.add_all([Minifig(fig_num="fig-7001", name="Cyclist"), Minifig(fig_num="fig-7002", name="Dino"),
                        Minifig(fig_num="fig-7003", name="Pirate")])
            db.commit()
            db.add_all([SetMinifig(set_num="71045-1", fig_num="fig-7001", quantity=1),
                        SetMinifig(set_num="71046-1", fig_num="fig-7002", quantity=1),
                        SetMinifig(set_num="8803-1", fig_num="fig-7003", quantity=1)])
            db.commit()
        # list: series filter, sort by series, series shown on cards
        page = c.get("/minifigs?theme=701").text
        assert "Cyclist" in page and "Dino" in page and "Pirate" not in page and "Collectible Minifigures › Series 29" in page
        page = c.get("/minifigs?theme=700&sort=series&dir=asc").text          # parent includes its sub-series
        assert page.index("Pirate") < page.index("Cyclist")                  # Series 3 before Series 29
        assert "By series" in page and "Add all minifigures of" in page
        # overview
        assert c.post("/api/collection", json={"kind": "minifig", "item_id": "fig-7001"}).status_code == 200
        ov = c.get("/series?q=series 29").text
        assert "1 / 2" in ov and "Series 3<" not in ov
        assert "Pirate" not in ov and "1 missing" in ov
        assert "1 / 2" not in c.get("/series?state=complete").text
        assert "Series 29" in c.get("/series?state=progress").text
        # detail
        det = c.get("/series/701?show=missing").text
        assert "Dino" in det and "Cyclist" not in det and "Missing" in det and "1 of 2" in det
        assert "Cyclist" in c.get("/series/701?show=owned").text
        assert c.get("/series/99999").status_code == 404
        assert "Series 29" in c.get("/minifigs/fig-7001").text
        # add all missing in the series
        r = c.post("/api/collection/series-minifigs", json={"theme_id": 701}).json()
        assert r["added"] == 1 and "Dino" in r["names"][0]
        assert "2 of 2" in c.get("/series/701").text and "complete" in c.get("/series?q=series 29").text


def test_minifig_packs_hidden_from_sets_list():
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=800, name="Speed Champions"), BrickSet(set_num="71049-1", name="F1 Racer Pack", year=2024, theme_id=800),
                        BrickSet(set_num="76999-1", name="Plain Racer", year=2024, theme_id=800)])
            db.commit()
            db.add_all([Minifig(fig_num="fig-8001", name="F1 Driver")])
            db.commit()
            db.add(SetMinifig(set_num="71049-1", fig_num="fig-8001", quantity=1))
            db.commit()
        assert "F1 Racer Pack" not in c.get("/sets?q=Racer").text
        assert "Plain Racer" in c.get("/sets?q=Racer").text
        assert "F1 Racer Pack" in c.get("/sets?q=Racer&packs=yes").text


def test_packs_filter_only_and_retirement_and_ops_endpoints(monkeypatch):
    from datetime import date, timedelta
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=810, name="Collectible Minifigures"), BrickSet(set_num="71900-1", name="Zed Pack", year=2024, theme_id=810),
                        BrickSet(set_num="76901-1", name="Zed Racer", year=2024, theme_id=None)])
            db.commit()
        only = c.get("/sets?q=Zed&packs=only").text
        assert "Zed Pack" in only and "Zed Racer" not in only
        soon = (date.today() + timedelta(days=10)).isoformat()
        assert c.put("/api/sets/76901-1/retirement", json={"retiring_on": soon, "note": "x"}).status_code == 200
        assert "Zed Racer" in c.get("/retiring").text
        assert "retiring" in c.get("/sets/76901-1").text
        sent = []
        from app import alerts, config, retirement
        monkeypatch.setattr(config, "ALERT_URL", "http://alerts.invalid/t")
        monkeypatch.setattr(alerts.requests, "post", lambda *a, **k: sent.append((a, k)) or type("R", (), {"ok": True})())
        with SessionLocal() as db:
            assert retirement.alert_soon(db) >= 1
            assert retirement.alert_soon(db) == 0   # only once per set
        assert sent and b"76901-1" in sent[0][1]["data"]
        assert c.delete("/api/sets/76901-1/retirement").status_code == 200
        m = c.get("/metrics")
        assert m.status_code == 200 and "brickcellar_info" in m.text and "brickcellar_catalog_sets" in m.text
        assert c.get("/api/health").json()["db"] == "ok"
        assert c.get("/settings").status_code == 200


def test_update_compare_and_job_failure_alert(monkeypatch):
    from app import alerts, config, updates
    assert updates.newer("0.4.11", "0.4.9") and not updates.newer("0.4.9", "0.4.10") and not updates.newer("", "0.4.1")
    sent = []
    monkeypatch.setattr(alerts, "send", lambda t, m: sent.append((t, m)) or True)
    alerts._last_sent.clear()
    with TestClient(app):
        alerts.job_failed("unit", "boom")
        alerts.job_failed("unit", "boom again")   # throttled
        assert len(sent) == 1
        from app.db import SessionLocal
        with SessionLocal() as db:
            st = {j["job"]: j for j in alerts.job_states(db)}
        assert st["unit"]["error"] == "boom again"
        alerts.job_ok("unit")
        with SessionLocal() as db:
            assert {j["job"]: j for j in alerts.job_states(db)}["unit"]["error"] is None


def test_update_check_refresh_param_bypasses_cache(monkeypatch):
    from app import updates
    calls = []

    class R:
        def raise_for_status(self): pass
        def json(self): return {"tag_name": f"v0.9.{len(calls)}", "html_url": "u"}
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: calls.append(1) or R())
    updates._cache.update(at=0.0, data=None)
    with TestClient(app) as c:
        assert c.get("/api/update-check").json()["latest"] == "0.9.1"
        assert c.get("/api/update-check").json()["latest"] == "0.9.1"      # cached
        d = c.get("/api/update-check?refresh=1").json()
        assert d["latest"] == "0.9.2" and d["available"] is True
    updates._cache.update(at=0.0, data=None)


def test_sets_sorted_and_grouped_by_series():
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=820, name="Aaa Speed Series"), Theme(id=821, name="Zzz Space Series"),
                        BrickSet(set_num="90001-1", name="Grp Zebra", year=2020, theme_id=821),
                        BrickSet(set_num="90002-1", name="Grp Apple", year=2021, theme_id=820),
                        BrickSet(set_num="90003-1", name="Grp Mango", year=2023, theme_id=820)])
            db.commit()
        t = c.get("/sets?q=Grp&sort=theme&dir=asc").text.split('<div class="grid">')[1]
        assert t.index("Aaa Speed Series") < t.index("Grp Mango") < t.index("Grp Apple") < t.index("Zzz Space Series") < t.index("Grp Zebra")
        assert "Aaa Speed Series</h3>" in t
        assert "class=\"grp\"" not in c.get("/sets?q=Grp&sort=year").text


def test_minifigs_grouped_by_series_headings():
    with TestClient(app) as c:
        t = c.get("/minifigs?sort=series").text
        assert "Sort: Series (grouped)" in t
        assert 'class="grp"' not in c.get("/minifigs?sort=name").text


def test_collection_sorted_by_series():
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=830, name="Coll Speed"), Theme(id=831, name="Coll Space"),
                        BrickSet(set_num="91001-1", name="Coll Racer", year=2022, theme_id=830),
                        BrickSet(set_num="91002-1", name="Coll Rocket", year=2021, theme_id=831),
                        BrickSet(set_num="91003-1", name="Coll Truck", year=2020, theme_id=830)])
            db.commit()
        for n in ("91001-1", "91002-1", "91003-1"):
            assert c.post("/api/collection", json={"kind": "set", "item_id": n}).status_code == 200
        t = c.get("/collection?sort=series").text
        assert t.index("Coll Space</h3>") < t.index("Coll Rocket") < t.index("Coll Speed</h3>") < t.index("Coll Racer") < t.index("Coll Truck")
        assert 'class="grp"' not in c.get("/collection?sort=name").text


def test_release_year_shown_for_sets_and_minifigs():
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=840, name="Yr Theme"), BrickSet(set_num="92001-1", name="Yr Old", year=2015, theme_id=840),
                        BrickSet(set_num="92002-1", name="Yr New", year=2022, theme_id=840)])
            db.commit()
            db.add_all([Minifig(fig_num="fig-9201", name="Yr Fig A"), Minifig(fig_num="fig-9202", name="Yr Fig B")])
            db.commit()
            db.add_all([SetMinifig(set_num="92001-1", fig_num="fig-9201", quantity=1),
                        SetMinifig(set_num="92002-1", fig_num="fig-9201", quantity=1),
                        SetMinifig(set_num="92002-1", fig_num="fig-9202", quantity=1)])
            db.commit()
        t = c.get("/minifigs?q=Yr Fig&sort=year&dir=asc").text
        assert "2015 ·" in t and t.index("Yr Fig A") < t.index("Yr Fig B")      # earliest appearance wins
        assert "first released 2015" in c.get("/minifigs/fig-9201").text
        for kind, i in (("set", "92002-1"), ("minifig", "fig-9201")):
            assert c.post("/api/collection", json={"kind": kind, "item_id": i}).status_code == 200
        t = c.get("/collection?sort=year").text
        assert "· 2022 ·" in t and "· 2015 ·" in t


def test_collection_theme_filter_buttons():
    from urllib.parse import quote
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=850, name="Flt Speed"), Theme(id=851, name="Flt Space"),
                        BrickSet(set_num="93001-1", name="Flt Racer", year=2022, theme_id=850),
                        BrickSet(set_num="93002-1", name="Flt Rocket", year=2021, theme_id=851)])
            db.commit()
        for n in ("93001-1", "93002-1"):
            assert c.post("/api/collection", json={"kind": "set", "item_id": n}).status_code == 200
        t = c.get("/collection").text
        assert "All themes" in t and "theme=Flt+Speed" in t and "theme=Flt+Space" in t
        t = c.get("/collection?theme=Flt+Speed").text
        grid = t.split('<div class="cgrid">')[1]
        assert "Flt Racer" in grid and "Flt Rocket" not in grid
        assert "Flt Rocket" not in c.get("/collection?kind=set&theme=Flt+Speed&sort=name").text.split('<div class="cgrid">')[1]
        assert "Flt Rocket" in c.get("/collection?theme=Does+Not+Exist").text.split('<div class="cgrid">')[1]   # unknown theme is ignored
