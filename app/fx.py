"""Exchange rates from the National Bank of Poland (NBP, table A, mid rates in PLN) and display currency."""
import json
import logging
import threading
from contextvars import ContextVar
import time

import requests
from markupsafe import Markup

from . import config
from .db import SessionLocal
from .meta import get_meta, set_meta

log = logging.getLogger("fx")
NBP_URL = "https://api.nbp.pl/api/exchangerates/tables/A/?format=json"
TTL = 12 * 3600
_lock = threading.Lock()
_cache: dict = {"rates": None, "at": 0.0}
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


_current: ContextVar = ContextVar("display_currency", default=None)
COOKIE = "bricks_cur"


def use_currency(code: str | None) -> None:
    """Set the display currency for the current request (the browser keeps its choice in a cookie)."""
    _current.set(code if code in options() else None)


def display_currency() -> str:
    return _current.get() or config.DISPLAY_CURRENCY


def options() -> list[str]:
    seen, out = set(), []
    for c in [config.DISPLAY_CURRENCY, config.CURRENCY, *COMMON]:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def rate_note(src: str, dst: str) -> str:
    """'1 EUR = 4.2650 PLN · NBP table of 2026-12-14' (empty if no rate is known)."""
    r = rates()
    if not r or src not in r or dst not in r or src == dst:
        return ""
    day = r.get("_date", "")
    return f"1 {src} = {r[src] / r[dst]:.4f} {dst} · NBP{' table of ' + day if day else ''}"


def money(value, src: str | None = None):
    """Format `value` (in currency `src`, default the base currency) in the display currency.
    A converted amount carries a tooltip with the original amount and the NBP rate used."""
    if value is None:
        return "—"
    src = src or config.CURRENCY
    dst = display_currency()
    conv = convert(value, src, dst)
    if conv is None:          # no rate available: show the original rather than a wrong number
        return f"{value:,.2f} {src}"
    if src == dst:
        return f"{conv:,.2f} {dst}"
    tip = f"{value:,.2f} {src} → {conv:,.2f} {dst} ({rate_note(src, dst)})"
    return Markup('<span class="fx" title="{}">{:,.2f} {}</span>').format(tip, conv, dst)
