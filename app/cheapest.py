"""Cheapest prices in Polish shops (promoklocki.pl): refresh jobs with per-set results and a last-run record."""
import json
import logging
import threading
from datetime import datetime

from .db import SessionLocal
from .meta import get_meta, set_meta
from .models import BrickSet, CollectionItem, Price, PriceHistory
from . import alerts, prices

log = logging.getLogger("cheapest")
_lock = threading.Lock()
status: dict = {"running": False, "total": 0, "done": 0, "ok": 0, "failed": []}


def targets(db) -> list[str]:
    """Owned sets plus every set already on the list."""
    owned = {c.item_id for c in db.query(CollectionItem).filter_by(kind="set", condition="new")}
    listed = {p.item_id for p in db.query(Price).filter_by(source=prices.WATCH)}
    return sorted(owned | listed)


def last_run(db) -> dict | None:
    raw = get_meta(db, "cheapest_last_refresh")
    return json.loads(raw) if raw else None


def run(set_nums: list[str]) -> dict:
    """Fetch the given sets one after another (blocking). Records and returns the result."""
    provider = prices.PROVIDERS_BY_NAME[prices.WATCH]
    status.update(running=True, total=len(set_nums), done=0, ok=0, failed=[])
    try:
        with SessionLocal() as db:
            for sn in set_nums:
                if not db.get(BrickSet, sn):
                    status["failed"].append({"set_num": sn, "reason": "not in the catalog"})
                else:
                    res, err = provider.lookup("set", sn, "new")
                    if res:
                        prices.set_price(db, "set", sn, prices.WATCH, "new", res[0], res[1])
                        status["ok"] += 1
                    else:
                        status["failed"].append({"set_num": sn, "reason": err})
                status["done"] += 1
            result = {"at": datetime.utcnow().isoformat(timespec="seconds"), "total": len(set_nums),
                      "ok": status["ok"], "failed": status["failed"][:50]}
            set_meta(db, "cheapest_last_refresh", json.dumps(result))
        if set_nums and not status["ok"]:   # nothing worked: the API is down or its format changed
            first = status["failed"][0]["reason"] if status["failed"] else "unknown"
            alerts.job_failed("promoklocki", f"all {len(set_nums)} lookups failed, e.g. {first}")
        elif set_nums:
            alerts.job_ok("promoklocki")
        return result
    finally:
        status["running"] = False


def start(set_nums: list[str]) -> bool:
    """Run in the background. False if a refresh is already running."""
    with _lock:
        if status["running"]:
            return False
        status.update(running=True, total=len(set_nums), done=0, ok=0, failed=[])
    threading.Thread(target=run, args=(set_nums,), daemon=True, name="cheapest").start()
    return True


def clear(db) -> int:
    n = db.query(Price).filter_by(source=prices.WATCH).delete()
    db.query(PriceHistory).filter_by(source=prices.WATCH).delete()
    set_meta(db, "cheapest_last_refresh", "")
    db.commit()
    return n
