import os
import tempfile
from datetime import date, timedelta

os.environ.setdefault("BRICKS_DATA_DIR", tempfile.mkdtemp())
os.environ["BRICKS_SYNC_ON_START"] = "0"
os.environ["BRICKS_SCHEDULER"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app import charts, config, fx, prices, valuation  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import BrickSet, Meta, PriceHistory, Theme  # noqa: E402

RATES = {"PLN": 1.0, "EUR": 4.0, "USD": 3.5, "_date": "2026-12-14"}


@pytest.fixture
def nbp(monkeypatch):
    monkeypatch.setattr(fx, "_fetch", lambda: dict(RATES))
    fx._cache.update(rates=None, at=0.0)


def test_fx_convert_and_money(nbp, monkeypatch):
    monkeypatch.setattr(config, "CURRENCY", "EUR")
    assert fx.convert(10, "EUR", "PLN") == 40
    assert fx.convert(40, "PLN", "EUR") == 10
    assert fx.convert(5, "EUR", "EUR") == 5
    assert fx.convert(5, "EUR", "XXX") is None
    fx.use_currency("PLN")
    tip = str(fx.money(10))
    assert ">40.00 PLN<" in tip and "10.00 EUR → 40.00 PLN" in tip and "1 EUR = 4.0000 PLN · NBP" in tip
    assert fx.rate_note("PLN", "PLN") == ""
    fx.use_currency("EUR")
    assert fx.money(10) == "10.00 EUR" and fx.money(None) == "—"
    fx.use_currency(None)
    assert fx.display_currency() == "PLN"            # default, independent of the base currency


def test_money_falls_back_without_rates(monkeypatch):      # conftest: NBP offline
    monkeypatch.setattr(config, "CURRENCY", "EUR")
    with TestClient(app):
        with SessionLocal() as db:
            db.query(Meta).filter_by(key="nbp_rates").delete()
            db.commit()
        fx._cache.update(rates=None, at=0.0)
        fx.use_currency("PLN")
        assert fx.money(10) == "10.00 EUR"
        fx.use_currency(None)


def test_promoklocki_parse_and_number():
    P = prices.PromoKlockiProvider
    assert P.number("77777-1") == 77777 and P.number("77777") == 77777 and P.number("fig-0001") is None
    assert P.parse(799.99) == 799.99
    assert P.parse({"price": "1 299,90 zł"}) == 1299.90
    assert P.parse({"data": {"lowest_price": 49}}) == 49
    assert P.parse([{"price": 10}, {"price": 7.5}]) == 7.5
    assert P.parse({"foo": "bar"}) is None


def test_promoklocki_fetch(monkeypatch):
    class R:
        ok = True
        def json(self): return {"price": 123.45}
    seen = {}
    monkeypatch.setattr(prices.requests, "get", lambda url, **k: seen.update(url=url, **k) or R())
    monkeypatch.setattr(prices.time, "sleep", lambda s: None)
    p = prices.PromoKlockiProvider()
    assert p.fetch("set", "77777-1", "new") == (123.45, "PLN")
    assert seen["url"].endswith("/price/77777") and "BrickCellar" in seen["headers"]["User-Agent"]
    assert p.fetch("set", "77777-1", "used") is None and p.fetch("minifig", "fig-1", "new") is None


def test_history_best_price_and_charts(nbp, monkeypatch):
    monkeypatch.setattr(config, "CURRENCY", "EUR")
    with TestClient(app):
        with SessionLocal() as db:
            prices.set_price(db, "set", "1-1", "bricklink", "new", 100, "EUR")
            prices.set_price(db, "set", "1-1", "bricklink", "new", 110, "EUR")   # same day: replaced
            assert db.query(PriceHistory).filter_by(item_id="1-1").count() == 1
            prices.set_price(db, "set", "1-1", "promoklocki", "new", 40, "PLN")   # excluded from valuation
            assert prices.best_price(db, "set", "1-1", "new") == 110
            prices.set_price(db, "set", "2-1", "bricklink", "new", 400, "PLN")    # converted to base
            assert prices.best_price(db, "set", "2-1", "new") == 100
            prices.set_price(db, "set", "1-1", "manual", "new", 90, "EUR")
            assert prices.best_price(db, "set", "1-1", "new") == 90
            snap = valuation.take_snapshot(db)
            assert snap.day == date.today()
    pts = [(date.today() - timedelta(days=i), 10 + i) for i in range(5, -1, -1)]
    assert "<svg" in charts.line_chart(pts, "PLN")
    assert "Not enough data" in charts.line_chart(pts[:1])


def test_cheapest_and_currency_endpoints(nbp, monkeypatch):
    monkeypatch.setattr(config, "CURRENCY", "EUR")
    monkeypatch.setattr(prices.PROVIDERS_BY_NAME["promoklocki"], "lookup", lambda k, i, c: ((200.0, "PLN"), ""))
    with TestClient(app) as c:
        with SessionLocal() as db:
            if not db.get(BrickSet, "77777-1"):
                db.add_all([Theme(id=9, name="X"), BrickSet(set_num="77777-1", name="Test Cheap Set", year=2017, theme_id=9)])
                db.commit()
        assert c.post("/api/cheapest/check?set_num=99999").status_code == 404
        r = c.post("/api/cheapest/check?set_num=77777")
        assert r.status_code == 200 and r.json() == {"set_num": "77777-1", "value": 200.0, "currency": "PLN"}
        page = c.get("/deals").text
        assert "Test Cheap Set" in page and "200.00" in page
        assert "200.00 PLN" in c.get("/deals").text                          # default is PLN, no cookie needed
        assert c.post("/api/settings/currency", json={"currency": "EUR"}).status_code == 200
        assert "50.00 EUR" in c.get("/deals").text                           # 200 PLN / 4.0, cookie remembered
        with TestClient(app) as fresh:                                          # another browser starts at PLN
            assert "200.00 PLN" in fresh.get("/deals").text
        assert c.post("/api/settings/currency", json={"currency": "JPY"}).status_code == 400
        assert "Best price in Polish shops" in c.get("/sets/77777-1").text
        for u in ("/", "/collection", "/settings"):
            assert c.get(u).status_code == 200
        assert c.delete("/api/cheapest/77777-1").json()["deleted"]
        assert "Test Cheap" not in c.get("/deals").text
        c.post("/api/settings/currency", json={"currency": "EUR"})


def test_bulk_minifigs_and_list_prices(nbp, monkeypatch):
    from app.models import CollectionItem, Minifig, SetMinifig
    monkeypatch.setattr(config, "CURRENCY", "EUR")
    with TestClient(app) as c:
        with SessionLocal() as db:
            db.add_all([Theme(id=50, name="Series X"), Theme(id=51, name="Sub X", parent_id=50),
                        BrickSet(set_num="900-1", name="Pack A", year=2020, theme_id=50),
                        BrickSet(set_num="901-1", name="Pack B", year=2020, theme_id=51),
                        Minifig(fig_num="fig-9001", name="A"), Minifig(fig_num="fig-9002", name="B"),
                        Minifig(fig_num="fig-9003", name="C")])
            db.commit()
            db.add_all([SetMinifig(set_num="900-1", fig_num="fig-9001", quantity=2),
                        SetMinifig(set_num="900-1", fig_num="fig-9002", quantity=1),
                        SetMinifig(set_num="901-1", fig_num="fig-9003", quantity=1)])
            db.add(CollectionItem(kind="minifig", item_id="fig-9002", quantity=1, condition="used"))
            db.commit()
        r = c.post("/api/collection/set-minifigs", json={"set_num": "900-1"}).json()
        assert r["added"] == 1 and r["already_owned"] == 1 and r["total"] == 2 and "A (fig-9001) ×2" in r["names"][0]
        assert c.post("/api/collection/set-minifigs", json={"set_num": "nope"}).status_code == 404
        d = c.post("/api/collection/series-minifigs", json={"theme_id": 50, "dry_run": True}).json()
        assert d["to_add"] == 1 and d["total"] == 3          # sub-theme included, owned skipped
        assert c.post("/api/collection/series-minifigs", json={"theme_id": 50}).json()["added"] == 1
        assert c.post("/api/collection/series-minifigs", json={"theme_id": 50, "dry_run": True}).json()["to_add"] == 0
        with SessionLocal() as db:
            prices.set_price(db, "set", "900-1", "promoklocki", "new", 80, "PLN")
        page = c.get("/sets?theme=50&q=Pack").text
        assert "PL" in page and "Add all minifigures of" in page and "80.00 PLN" in page
        assert c.post("/api/cheapest/batch", json={"set_nums": ["900-1"]}).json()["count"] == 1


def test_mocs_endpoint(monkeypatch):
    from app import mocs
    with TestClient(app) as c:
        with SessionLocal() as db:
            if not db.get(BrickSet, "902-1"):
                db.add(BrickSet(set_num="902-1", name="Moc Base", year=2020))
                db.commit()
        monkeypatch.setattr(config, "REBRICKABLE_API_KEY", "")
        assert c.get("/api/sets/902-1/mocs").status_code == 400
        monkeypatch.setattr(config, "REBRICKABLE_API_KEY", "k")

        class R:
            ok, status_code = True, 200
            def json(self): return {"next": None, "results": [{"name": "Cool", "moc_url": "https://x/m", "moc_img_url": None,
                                                                "num_parts": 10, "year": 2021, "designer_name": "D", "designer_url": "u"}]}
        seen = {}
        monkeypatch.setattr(mocs.requests, "get", lambda url, **k: seen.update(url=url, **k) or R())
        d = c.get("/api/sets/902-1/mocs").json()
        assert d["count"] == 1 and d["mocs"][0]["designer"] == "D" and seen["url"].endswith("/sets/902-1/alternates/")
        assert seen["headers"]["Authorization"] == "key k"
        monkeypatch.setattr(mocs.requests, "get", lambda *a, **k: 1 / 0)      # second call is served from the cache
        assert c.get("/api/sets/902-1/mocs").json()["count"] == 1
        assert "Rebrickable ↗" in c.get("/sets/902-1").text
        assert c.get("/api/sets/nope/mocs").status_code == 404


def test_collection_page_links_and_sorting(monkeypatch):
    from app.models import Minifig
    with TestClient(app) as c:
        with SessionLocal() as db:
            if not db.get(BrickSet, "903-1"):
                db.add_all([BrickSet(set_num="903-1", name="Zed Set", year=2020), Minifig(fig_num="fig-9031", name="Aaa Fig")])
                db.commit()
        c.post("/api/collection", json={"kind": "set", "item_id": "903-1"})
        c.post("/api/collection", json={"kind": "minifig", "item_id": "fig-9031", "quantity": 3})
        page = c.get("/collection").text
        assert 'href="/sets/903-1"' in page and 'href="/minifigs/fig-9031"' in page
        assert "filterCollection" in page and "Minifigures" in page
        for s in ("name", "value", "added", "bogus"):
            assert c.get(f"/collection?sort={s}").status_code == 200
        assert 'href="/minifigs/fig-9031"' in c.get("/collection?kind=minifig").text
        assert 'href="/sets/903-1"' not in c.get("/collection?kind=minifig").text


def test_missing_is_a_collection_tab(monkeypatch):
    from app.models import Minifig, SetMinifig
    with TestClient(app) as c:
        with SessionLocal() as db:
            if not db.get(BrickSet, "904-1"):
                db.add_all([BrickSet(set_num="904-1", name="Fig Pack", year=2020), Minifig(fig_num="fig-9041", name="Lost Fig")])
                db.commit()
                db.add(SetMinifig(set_num="904-1", fig_num="fig-9041", quantity=1))
                db.commit()
        c.post("/api/collection", json={"kind": "set", "item_id": "904-1"})
        page = c.get("/missing").text
        assert "Still to find" in page and "Lost Fig" in page and 'href="/minifigs/fig-9041"' in page
        assert 'href="/missing">Missing minifigs' not in page                # no longer a top-level nav item
        assert "Still to find" in c.get("/collection").text


def test_deals_refresh_status_clear_and_redirect(monkeypatch):
    from app import cheapest
    P = prices.PROVIDERS_BY_NAME["promoklocki"]
    answers = {"77777-1": ((10.0, "PLN"), ""), "905-1": (None, "HTTP 404")}
    monkeypatch.setattr(P, "lookup", lambda k, i, c: answers.get(i, (None, "no price")))
    with TestClient(app, follow_redirects=False) as c:
        with SessionLocal() as db:
            for sn in ("77777-1", "905-1"):
                if not db.get(BrickSet, sn):
                    db.add(BrickSet(set_num=sn, name=f"Deal {sn}", year=2020))
            db.commit()
        assert c.get("/cheapest").status_code == 301
        res = cheapest.run(["77777-1", "905-1", "nope-1"])
        assert res["ok"] == 1 and res["total"] == 3
        assert {f["set_num"]: f["reason"] for f in res["failed"]} == {"905-1": "HTTP 404", "nope-1": "not in the catalog"}
        st = c.get("/api/cheapest/status").json()
        assert st["running"] is False and st["last"]["ok"] == 1
        page = c.get("/deals").text
        assert "Last refresh" in page and "2 sets could not be updated" in page and "HTTP 404" in page
        assert c.post("/api/cheapest/check?set_num=905").status_code == 502
        assert c.delete("/api/cheapest").json()["deleted"] >= 1
        page = c.get("/deals").text
        assert "The list is empty" in page and "could not be updated" not in page
        with SessionLocal() as db:
            assert db.query(PriceHistory).filter_by(source="promoklocki").count() == 0


def test_theme_switch_present():
    with TestClient(app) as c:
        page = c.get("/settings").text
        assert 'id="themepick"' in page and 'localStorage.getItem("theme")' in page
        css = c.get("/static/style.css").text
        assert ":root[data-theme=dark]" in css and ":root:not([data-theme=light])" in css


def test_nav_shows_exchange_rate_for_foreign_currency(nbp):
    with TestClient(app) as c:
        c.cookies.set("bricks_cur", "EUR")
        assert "1 EUR = 4.0000 PLN" in c.get("/").text
        c.cookies.set("bricks_cur", "PLN")
        assert "fxnote" not in c.get("/").text


def test_local_filter_uses_warsaw_time():
    from datetime import datetime
    from app import timefmt
    assert timefmt.local(datetime(2026, 12, 15, 2, 30)) == "2026-12-15 03:30 CET"
    assert timefmt.local("2026-07-01T10:00:00") == "2026-07-01 12:00 CEST"
    assert timefmt.local(None) == "" and timefmt.local("") == ""
