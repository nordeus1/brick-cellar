"""Failure alerts and job health. Every background job reports success or failure here; failures are
remembered in the meta table (shown in /metrics) and pushed to BRICKS_ALERT_URL if one is set."""
import logging
import time
from datetime import datetime

import requests

from . import config
from .db import SessionLocal
from .meta import get_meta, set_meta

log = logging.getLogger("alerts")
REPEAT_AFTER = 6 * 3600     # don't repeat the same job's alert more often than this
_last_sent: dict[str, float] = {}


def send(title: str, message: str) -> bool:
    """Push a notification. Returns False when no alert URL is set or the push failed."""
    if not config.ALERT_URL:
        return False
    try:
        if config.ALERT_FORMAT == "json":
            r = requests.post(config.ALERT_URL, json={"title": title, "message": message}, timeout=10)
        else:   # ntfy-compatible: plain body, Title header (ASCII only)
            r = requests.post(config.ALERT_URL, data=message.encode(), timeout=10,
                              headers={"Title": title.encode("ascii", "replace").decode(), "Tags": "warning"})
        return r.ok
    except requests.RequestException as e:
        log.warning("alert push failed: %s", e)
        return False


def _now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


def job_ok(job: str, db=None) -> None:
    def go(d):
        set_meta(d, f"job_ok:{job}", _now())
        set_meta(d, f"job_err:{job}", "")
    if db is not None:
        go(db)
    else:
        with SessionLocal() as d:
            go(d)


def job_failed(job: str, error: object, db=None) -> None:
    msg = str(error)[:300]
    def go(d):
        set_meta(d, f"job_err:{job}", f"{_now()}|{msg}")
    if db is not None:
        go(db)
    else:
        with SessionLocal() as d:
            go(d)
    if time.time() - _last_sent.get(job, 0) >= REPEAT_AFTER:
        if send(f"BrickCellar: {job} failed", msg):
            _last_sent[job] = time.time()


def job_states(db) -> list[dict]:
    from .models import Meta
    rows = {m.key: m.value for m in db.query(Meta).filter(Meta.key.like("job_%"))}
    jobs = sorted({k.split(":", 1)[1] for k in rows})
    out = []
    for j in jobs:
        err = rows.get(f"job_err:{j}") or ""
        when, _, text = err.partition("|")
        out.append({"job": j, "ok_at": rows.get(f"job_ok:{j}") or None, "err_at": when or None, "error": text or None})
    return out
