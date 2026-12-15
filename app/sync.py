"""Catalog sync from Rebrickable's public CSV dumps (no API key needed)."""
import csv
import gzip
import io
import logging
import threading
from datetime import datetime

import requests
from sqlalchemy import delete
from sqlalchemy.dialects.sqlite import insert

from . import alerts, config
from .db import SessionLocal
from .models import BrickSet, Meta, Minifig, SetMinifig, Theme

log = logging.getLogger("sync")
status = {"running": False, "step": "", "error": None}
_lock = threading.Lock()


def _rows(name: str):
    url = f"{config.REBRICKABLE_CDN}/{name}.csv.gz"
    r = requests.get(url, timeout=120, headers={"User-Agent": "brick-cellar"})
    r.raise_for_status()
    with gzip.open(io.BytesIO(r.content), "rt", encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _upsert(db, model, rows, pk):
    for i in range(0, len(rows), 2000):
        chunk = rows[i:i + 2000]
        stmt = insert(model).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=pk, set_={k: stmt.excluded[k] for k in chunk[0] if k not in pk})
        db.execute(stmt)
    db.commit()


def sync_themes(db):
    _upsert(db, Theme, [{"id": int(r["id"]), "name": r["name"], "parent_id": _int(r["parent_id"])}
                        for r in _rows("themes")], ["id"])


def sync_sets(db):
    _upsert(db, BrickSet, [{"set_num": r["set_num"], "name": r["name"], "year": _int(r["year"]),
                           "theme_id": _int(r["theme_id"]), "num_parts": _int(r["num_parts"]),
                           "img_url": r.get("img_url") or None} for r in _rows("sets")], ["set_num"])


def sync_minifigs(db):
    _upsert(db, Minifig, [{"fig_num": r["fig_num"], "name": r["name"], "num_parts": _int(r["num_parts"]),
                           "img_url": r.get("img_url") or None} for r in _rows("minifigs")], ["fig_num"])


def sync_set_minifigs(db):
    # Use the highest inventory version per set.
    latest: dict[str, tuple[int, str]] = {}
    for r in _rows("inventories"):
        v, inv = int(r["version"]), r["id"]
        if r["set_num"] not in latest or v > latest[r["set_num"]][0]:
            latest[r["set_num"]] = (v, inv)
    inv_to_set = {inv: s for s, (_, inv) in latest.items()}
    known_sets = {s for (s,) in db.query(BrickSet.set_num)}
    known_figs = {f for (f,) in db.query(Minifig.fig_num)}
    agg: dict[tuple[str, str], int] = {}
    for r in _rows("inventory_minifigs"):
        s = inv_to_set.get(r["inventory_id"])
        if s and s in known_sets and r["fig_num"] in known_figs:
            agg[(s, r["fig_num"])] = agg.get((s, r["fig_num"]), 0) + int(r["quantity"])
    db.execute(delete(SetMinifig))
    rows = [{"set_num": s, "fig_num": f, "quantity": q} for (s, f), q in agg.items()]
    for i in range(0, len(rows), 5000):
        db.execute(insert(SetMinifig).values(rows[i:i + 5000]))
    db.commit()


def run_sync():
    if not _lock.acquire(blocking=False):
        return
    status.update(running=True, error=None)
    try:
        with SessionLocal() as db:
            for step, fn in [("themes", sync_themes), ("sets", sync_sets), ("minifigs", sync_minifigs),
                             ("set contents", sync_set_minifigs)]:
                status["step"] = step
                fn(db)
            stmt = insert(Meta).values(key="last_sync", value=datetime.utcnow().isoformat(timespec="seconds"))
            db.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value}))
            db.commit()
        status["step"] = "done"
        alerts.job_ok("catalog_sync")
    except Exception as e:  # noqa: BLE001
        log.exception("sync failed")
        status["error"] = str(e)
        alerts.job_failed("catalog_sync", e)
    finally:
        status["running"] = False
        _lock.release()


def start_sync_thread():
    threading.Thread(target=run_sync, daemon=True).start()
