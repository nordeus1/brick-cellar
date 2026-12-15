"""Exchange rates from the National Bank of Poland (NBP, table A, mid rates in PLN) and display currency."""
import json
import logging
import threading
import time

import requests

from . import config
from .db import SessionLocal
from .meta import get_meta, set_meta

log = logging.getLogger("fx")
NBP_URL = "https://api.nbp.pl/api/exchangerates/tables/A/?format=json"
TTL = 12 * 3600
_lock = threading.Lock()
_cache: dict = {"rates": None, "at": 0.0, "display": None, "display_at": 0.0}
COMMON = ["PLN", "EUR", "USD", "GBP", "CHF", "CZK"]


def _fetch() -> dict[str, float]:
    r = requests.get(NBP_URL, timeout=15, headers={"User-Agent": f"BrickCellar/{config.VERSION}"})
    r.raise_for_status()
    table = r.json()[0]
    rates = {x["code"]: float(x["mid"]) for x in table["rates"]}
    rates["PLN"] = 1.0
    rates["_date"] = table.get("effectiveDate", "")
    return rates


def rates() -> dict | None:
    """PLN per 1 unit of each currency. Cached in memory and in the database; None if never available."""
    with _lock:
        now = time.time()
        if _cache["rates"] and now - _cache["at"] < TTL:
            return _cache["rates"]
        try:
            fresh = _fetch()
            _cache.update(rates=fresh, at=now)
            with SessionLocal() as db:
                set_meta(db, "nbp_rates", json.dumps(fresh))
            return fresh
        except Exception as e:  # noqa: BLE001
            log.warning("NBP rates unavailable: %s", e)
            if not _cache["rates"]:
                with SessionLocal() as db:
                    saved = get_meta(db, "nbp_rates")
                if saved:
                    _cache["rates"] = json.loads(saved)
            _cache["at"] = now - TTL + 300   # retry in 5 minutes
            return _cache["rates"]


def convert(value: float, src: str, dst: str) -> float | None:
    """Convert via PLN. None if a rate is not available."""
    if value is None:
        return None
    if src == dst:
        return value
    r = rates()
    if not r or src not in r or dst not in r:
        return None
    return value * r[src] / r[dst]


def rate_date() -> str:
    r = _cache["rates"] or {}
    return r.get("_date", "")


def display_currency() -> str:
    now = time.time()
    if _cache["display"] and now - _cache["display_at"] < 3:
        return _cache["display"]
    with SessionLocal() as db:
        cur = get_meta(db, "display_currency") or config.CURRENCY
    _cache.update(display=cur, display_at=now)
    return cur


def set_display_currency(code: str) -> None:
    with SessionLocal() as db:
        set_meta(db, "display_currency", code)
    _cache.update(display=code, display_at=time.time())


def options() -> list[str]:
    seen, out = set(), []
    for c in [config.CURRENCY, *COMMON]:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def money(value, src: str | None = None) -> str:
    """Format `value` (in currency `src`, default the base currency) in the display currency."""
    if value is None:
        return "—"
    src = src or config.CURRENCY
    dst = display_currency()
    conv = convert(value, src, dst)
    if conv is None:          # no rate available: show the original rather than a wrong number
        return f"{value:,.2f} {src}"
    return f"{conv:,.2f} {dst}"
