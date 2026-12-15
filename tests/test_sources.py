import os
import tempfile

os.environ.setdefault("BRICKS_DATA_DIR", tempfile.mkdtemp())
os.environ["BRICKS_SYNC_ON_START"] = "0"
os.environ["BRICKS_SCHEDULER"] = "0"

from datetime import date  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app import brickeconomy, brickset, feeds  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import BrickSet, DealItem, SetExtra, SetRetirement  # noqa: E402

BS_SET = {"number": "75192", "numberVariant": 1, "name": "Millennium Falcon", "rating": 4.6, "instructionsCount": 2,
          "barcode": {"EAN": "5702016914405"}, "exitDate": "2026-12-31T00:00:00Z",
          "LEGOCom": {"UK": {"retailPrice": 649.99, "dateFirstAvailable": "2017-10-01T00:00:00Z"},
                      "DE": {"retailPrice": 799.99, "dateFirstAvailable": "2017-10-01T00:00:00Z"}}}

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>LEGO 75192 Millennium Falcon for 3999 z\xc5\x82</title><link>https://example.com/1</link><guid>g1</guid><pubDate>Mon, 14 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Unrelated post</title><link>https://example.com/2</link><guid>g2</guid></item></channel></rss>"""
ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>[US] 10300 DeLorean $149</title>
<link href="https://reddit.com/r/x/1"/><id>t3_a</id><updated>2026-12-14T09:00:00+00:00</updated></entry></feed>"""


def test_brickset_parse_and_store_fills_retirement():
    v = brickset.parse_set(BS_SET)
    assert v["ean"] == "5702016914405" and v["retail_price"] == 799.99 and v["retail_currency"] == "EUR"   # DE first
    assert v["exit_date"] == date(2026, 12, 31) and v["instructions"] == 2
    with TestClient(app):
        with SessionLocal() as db:
            if not db.get(BrickSet, "75192-1"):
                db.add(BrickSet(set_num="75192-1", name="Millennium Falcon", year=2017))
                db.commit()
            db.query(SetRetirement).filter_by(set_num="75192-1").delete()
            db.commit()
            brickset.store(db, {"75192-1": v})
            assert db.get(SetExtra, "75192-1").rating == 4.6
            r = db.get(SetRetirement, "75192-1")
            assert r.retiring_on == date(2026, 12, 31) and r.note == "Brickset exit date"
            r.retiring_on, r.note = date(2027, 1, 1), "my own date"      # a manual date must survive a refresh
            db.commit()
            brickset.store(db, {"75192-1": v})
            assert db.get(SetRetirement, "75192-1").retiring_on == date(2027, 1, 1)


def test_brickset_key_never_in_url(monkeypatch):
    seen = {}

    class R:
        def json(self): return {"status": "success", "sets": [BS_SET]}
    monkeypatch.setattr(brickset.secrets_store, "get", lambda n: "SECRETKEY")
    monkeypatch.setattr(brickset.requests, "post", lambda url, **k: seen.update(url=url, **k) or R())
    out = brickset.fetch(["75192-1"])
    assert "75192-1" in out and "SECRETKEY" not in seen["url"] and seen["data"]["apiKey"] == "SECRETKEY"


def test_brickeconomy_tolerant_parse():
    data = {"set": {"name": "x", "valuation": {"current_value_new": "$1,234.50"}, "retail_price": 849.99,
                    "growth": {"yearly_growth": 12.5}, "retirement_date": "2026-12-31"}}
    p = brickeconomy.parse(data)
    assert p["eco_value"] == 1234.5 and p["eco_retail"] == 849.99 and p["eco_growth"] == 12.5 and p["eco_retired"] == "2026-12-31"
    assert brickeconomy.parse({"foo": 1}) == {"eco_value": None, "eco_retail": None, "eco_growth": None, "eco_retired": None}


def test_feed_parsing_rss_atom_and_matching():
    posts = feeds.parse(RSS)
    assert [p["guid"] for p in posts] == ["g1", "g2"] and posts[0]["published"].year == 2026
    assert feeds.parse(ATOM)[0]["url"] == "https://reddit.com/r/x/1"
    assert feeds.price_text("LEGO 75192 for 3999 zł") == "3999 zł" and feeds.price_text("DeLorean $149") == "$149"
    assert feeds.price_text("no price here") is None
    import pytest
    with pytest.raises(Exception):      # XML entity bombs are rejected
        feeds.parse(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><rss><channel><item><title>&b;</title></item></channel></rss>')


def test_feed_refresh_deals_page_and_alert(monkeypatch):
    monkeypatch.setattr(feeds.config, "DEAL_FEEDS", "Good|https://good.example/rss;Bad|https://bad.example/rss")
    monkeypatch.setattr(feeds, "fetch_feed", lambda url: feeds.parse(RSS) if "good" in url else (_ for _ in ()).throw(OSError("down")))
    with TestClient(app) as c:
        with SessionLocal() as db:
            if not db.get(BrickSet, "75192-1"):
                db.add(BrickSet(set_num="75192-1", name="Millennium Falcon", year=2017))
                db.commit()
            db.query(DealItem).delete()
            db.commit()
        r = c.post("/api/feeds/refresh").json()
        assert r["new"] == 2 and list(r["errors"]) == ["Bad"]
        assert c.post("/api/feeds/refresh").json()["new"] == 0          # same posts are not stored twice
        t = c.get("/deals").text
        assert "Community deals" in t and "3999 zł" in t and "/sets/75192-1" in t
        assert "Unrelated post" not in c.get("/deals?feed=mine").text
        assert c.get("/settings").status_code == 200


def test_extra_endpoints_need_a_key(monkeypatch):
    monkeypatch.setattr(brickset, "configured", lambda: False)
    monkeypatch.setattr(brickeconomy, "configured", lambda: False)
    with TestClient(app) as c:
        with SessionLocal() as db:
            if not db.get(BrickSet, "75192-1"):
                db.add(BrickSet(set_num="75192-1", name="Millennium Falcon", year=2017))
                db.commit()
        assert c.post("/api/sets/75192-1/extra").status_code == 400
        assert "Fetch data" not in c.get("/sets/75192-1").text
