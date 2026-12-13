"""Pluggable price providers. Add a class with `name`, `configured()` and `fetch()` to extend."""
import logging
from datetime import datetime

import requests
from requests_oauthlib import OAuth1
from sqlalchemy.orm import Session

from . import config
from .models import Price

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
        return all(config.BRICKLINK.values())

    def _auth(self):
        c = config.BRICKLINK
        return OAuth1(c["consumer_key"], c["consumer_secret"], c["token"], c["token_secret"])

    def _bricklink_minifig_id(self, fig_num: str) -> str | None:
        """Map Rebrickable fig id to BrickLink id via the Rebrickable API (needs key)."""
        if not config.REBRICKABLE_API_KEY:
            return None
        r = requests.get(f"https://rebrickable.com/api/v3/lego/minifigs/{fig_num}/",
                         headers={"Authorization": f"key {config.REBRICKABLE_API_KEY}"}, timeout=30)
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


PROVIDERS: list[PriceProvider] = [BrickLinkProvider()]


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
    db.commit()


def best_price(db, kind, item_id, condition) -> float | None:
    """Manual price wins, otherwise the most recent provider price."""
    rows = db.query(Price).filter_by(kind=kind, item_id=item_id, condition=condition).all()
    if not rows:
        return None
    manual = [r for r in rows if r.source == "manual"]
    return (manual or sorted(rows, key=lambda r: r.fetched_at, reverse=True))[0].value
