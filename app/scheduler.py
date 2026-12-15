"""Background jobs inside the app process: daily backup and periodic catalog sync."""
import logging
import threading
import time
from datetime import date, datetime, timedelta

from . import backup, config, sync
from .db import SessionLocal
from .meta import get_meta, set_meta

log = logging.getLogger("scheduler")
INTERVAL = 30 * 60


def due(last_iso: str | None, days: float, now: datetime | None = None) -> bool:
    if days <= 0:
        return False
    if not last_iso:
        return True
    return (now or datetime.utcnow()) - datetime.fromisoformat(last_iso) >= timedelta(days=days)


def tick() -> None:
    with SessionLocal() as db:
        if config.AUTO_BACKUP and get_meta(db, "last_backup") != date.today().isoformat():
            try:
                backup.auto_backup()
                set_meta(db, "last_backup", date.today().isoformat())
            except Exception:  # noqa: BLE001
                log.exception("auto backup failed")
        if not sync.status["running"] and due(get_meta(db, "last_sync"), config.AUTO_SYNC_DAYS):
            log.info("starting scheduled catalog sync")
            sync.start_sync_thread()


def _loop() -> None:
    time.sleep(90)   # let the app (and a first-run sync) settle
    while True:
        try:
            tick()
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        time.sleep(INTERVAL)


def start() -> None:
    if config.SCHEDULER:
        threading.Thread(target=_loop, daemon=True, name="scheduler").start()
