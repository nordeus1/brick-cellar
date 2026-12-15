"""Pluggable price providers. Add a class with `name`, `configured()` and `fetch()` to extend."""
import logging
import re
import threading
import time
from datetime import date, datetime

import requests
from requests_oauthlib import OAuth1
from sqlalchemy.orm import Session

from . import config, fx, secrets_store
from .models import Price, PriceHistory

log = logging.getLogger("prices")


class PriceProvider:
    name = "base"

    def configured(self) -> bool:
        return False

    def fetch(self, kind: str, item_id: str, condition: str) -> tuple[float, str] | None:
        """Return (value, currency) or None."""
        raise NotImplementedError


class BrickLinkProvider(PriceProvider):
    """BrickLink price guide (avg of last 6 months sold). Needs the 4 OAuth1 credentials."""
    name = "bricklink"
    base = "https://api.bricklink.com/api/store/v1"

    def configured(self):
        return all(secrets_store.get(n) for n in secrets_store.NAMES[1:])

    def _auth(self):
        g = secrets_store.get
        return OAuth1(g("BRICKLINK_CONSUMER_KEY"), g("BRICKLINK_CONSUMER_SECRET"), g("BRICKLINK_TOKEN"),
                      g("BRICKLINK_TOKEN_SECRET"))

    def _bricklink_minifig_id(self, fig_num: str) -> str | None:
        """Map Rebrickable fig id to BrickLink id via the Rebrickable API (needs key)."""
        key = secrets_store.get("REBRICKABLE_API_KEY")
        if not key:
            return None
        r = requests.get(f"https://rebrickable.com/api/v3/lego/minifigs/{fig_num}/",
                         headers={"Authorization": f"key {key}"}, timeout=30)
        if not r.ok:
            return None
        ids = (r.json().get("external_ids") or {}).get("BrickLink") or []
        return ids[0] if ids else None

    def fetch(self, kind, item_id, condition):
        if kind == "set":
            typ, no = "SET", item_id
        else:
            typ, no = "MINIFIG", self._bricklink_minifig_id(item_id)
            if not no:
                return None
        r = requests.get(f"{self.base}/items/{typ}/{no}/price", auth=self._auth(), timeout=30, params={
            "guide_type": "sold", "new_or_used": "N" if condition == "new" else "U",
            "currency_code": config.CURRENCY})
        if not r.ok:
            log.warning("bricklink %s -> %s", no, r.status_code)
            return None
        d = r.json().get("data", {})
        val = float(d.get("avg_price") or 0)
        return (val, d.get("currency_code", config.CURRENCY)) if val else None


class PromoKlockiProvider(PriceProvider):
    """Lowest current price in Polish shops (api.promoklocki.pl, PLN). Sets only, new condition only.
    The API publishes no response schema, so the parsing is deliberately tolerant."""
    name = "promoklocki"
    url = "https://api.promoklocki.pl/price/{}"
    KEYS = ("price", "min_price", "minimal_price", "lowest_price", "lowest", "cena", "value")
    _lock = threading.Lock()
    _last = 0.0
    last_error = ""

    def configured(self):
        return True

    @staticmethod
    def number(item_id: str) -> int | None:
        m = re.match(r"^(\d+)(?:-\d+)?$", item_id.strip())
        return int(m.group(1)) if m else None

    @classmethod
    def parse(cls, data) -> float | None:
        def num(v):
            if isinstance(v, bool):
                return None
            if isinstance(v, (int, float)):
                return float(v)
            if isinstance(v, str):
                m = re.search(r"\d+(?:[.,]\d+)?", v.replace(" ", "").replace("\u00a0", ""))
                return float(m.group(0).replace(",", ".")) if m else None
            return None
        if isinstance(data, dict):
            for k in cls.KEYS:
                if k in data and num(data[k]) is not None:
                    return num(data[k])
            for v in data.values():          # nested object, e.g. {"data": {"price": ..}}
                if isinstance(v, (dict, list)):
                    r = cls.parse(v)
                    if r:
                        return r
            return next((num(v) for v in data.values() if num(v)), None)
        if isinstance(data, list):
            vals = [r for r in (cls.parse(x) for x in data) if r]
            return min(vals) if vals else None
        return num(data)

    def fetch(self, kind, item_id, condition):
        n = self.number(item_id) if kind == "set" and condition == "new" else None
        if n is None:
            return None
        with self._lock:                      # be polite: at most one request per second
            wait = 1.0 - (time.time() - PromoKlockiProvider._last)
            if wait > 0:
                time.sleep(wait)
            PromoKlockiProvider._last = time.time()
            r = requests.get(self.url.format(n), timeout=15,
                             headers={"User-Agent": f"BrickCellar/{config.VERSION}", "Accept": "application/json"})
        PromoKlockiProvider.last_error = ""
        if not r.ok:
            log.warning("promoklocki %s -> %s", n, r.status_code)
            PromoKlockiProvider.last_error = f"HTTP {r.status_code}"
            return None
        try:
            data = r.json()
        except ValueError:
            data = r.text
        val = self.parse(data)
        if not (val and val > 0):
            body = (r.text or "")[:200]
            log.warning("promoklocki %s: no price in response: %s", n, body)
            PromoKlockiProvider.last_error = f"unrecognised answer: {body}"
            return None
        return val, "PLN"


PROVIDERS: list[PriceProvider] = [BrickLinkProvider(), PromoKlockiProvider()]
WATCH = "promoklocki"


def refresh_item(db: Session, kind: str, item_id: str, condition: str) -> list[str]:
    """Refresh one item from every configured provider. Returns sources updated."""
    updated = []
    for p in PROVIDERS:
        if not p.configured():
            continue
        try:
            res = p.fetch(kind, item_id, condition)
        except Exception:  # noqa: BLE001
            log.exception("provider %s failed", p.name)
            continue
        if res:
            set_price(db, kind, item_id, p.name, condition, res[0], res[1])
            updated.append(p.name)
    return updated


def set_price(db, kind, item_id, source, condition, value, currency=None):
    row = db.query(Price).filter_by(kind=kind, item_id=item_id, source=source, condition=condition).first()
    if not row:
        row = Price(kind=kind, item_id=item_id, source=source, condition=condition)
        db.add(row)
    row.value, row.currency, row.fetched_at = value, currency or config.CURRENCY, datetime.utcnow()
    h = db.query(PriceHistory).filter_by(kind=kind, item_id=item_id, source=source, condition=condition,
                                         day=date.today()).first()
    if not h:
        h = PriceHistory(kind=kind, item_id=item_id, source=source, condition=condition, day=date.today())
        db.add(h)
    h.value, h.currency = value, row.currency
    db.commit()


def best_price(db, kind, item_id, condition) -> float | None:
    """Value in the base currency. Manual price wins, otherwise the most recent provider price.
    The promoklocki shop price is an offer, not a valuation, so it is kept out of the collection value."""
    rows = [r for r in db.query(Price).filter_by(kind=kind, item_id=item_id, condition=condition).all()
            if r.source != WATCH]
    if not rows:
        return None
    manual = [r for r in rows if r.source == "manual"]
    r = (manual or sorted(rows, key=lambda r: r.fetched_at, reverse=True))[0]
    return fx.convert(r.value, r.currency or config.CURRENCY, config.CURRENCY) if r.currency != config.CURRENCY else r.value


PROVIDERS_BY_NAME = {p.name: p for p in PROVIDERS}


def refresh_item_from(db, source: str, kind: str, item_id: str, condition: str) -> bool:
    p = PROVIDERS_BY_NAME[source]
    try:
        res = p.fetch(kind, item_id, condition)
    except Exception:  # noqa: BLE001
        log.exception("provider %s failed", source)
        return False
    if res:
        set_price(db, kind, item_id, source, condition, res[0], res[1])
    return bool(res)


def watch_price(db, set_num: str) -> Price | None:
    return db.query(Price).filter_by(kind="set", item_id=set_num, source=WATCH, condition="new").first()


def refresh_all(db: Session) -> int:
    """Refresh every owned item, plus every set on the promoklocki watchlist."""
    from .models import CollectionItem
    seen = set()
    n = 0
    for c in db.query(CollectionItem).all():
        seen.add((c.kind, c.item_id, c.condition))
    for p in db.query(Price).filter_by(source=WATCH).all():
        seen.add((p.kind, p.item_id, p.condition))
    for kind, iid, cond in sorted(seen):
        n += bool(refresh_item(db, kind, iid, cond))
    return n
