"""Background jobs inside the app process: daily backup and periodic catalog sync."""
import logging
import threading
import time
from datetime import date, datetime, timedelta

from . import alerts, backup, brickset, cheapest, config, feeds, prices, retirement, sync, valuation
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
                alerts.job_ok("backup", db)
            except Exception as e:  # noqa: BLE001
                log.exception("auto backup failed")
                alerts.job_failed("backup", e, db)
        if config.AUTO_PRICES and get_meta(db, "last_price_refresh") != date.today().isoformat():
            try:
                if any(p.configured() for p in prices.PROVIDERS):
                    prices.refresh_all(db)
                nums = cheapest.targets(db)
                if nums and not cheapest.status["running"]:
                    cheapest.run(nums)
                set_meta(db, "last_price_refresh", date.today().isoformat())
                alerts.job_ok("price_refresh", db)
            except Exception as e:  # noqa: BLE001
                log.exception("price refresh failed")
                alerts.job_failed("price_refresh", e, db)
        if get_meta(db, "last_snapshot") != date.today().isoformat():
            try:
                valuation.take_snapshot(db)
                set_meta(db, "last_snapshot", date.today().isoformat())
                alerts.job_ok("value_snapshot", db)
            except Exception as e:  # noqa: BLE001
                log.exception("value snapshot failed")
                alerts.job_failed("value_snapshot", e, db)
        if config.FEED_HOURS > 0 and feeds.feeds() and due(get_meta(db, "last_feed_refresh"), config.FEED_HOURS / 24):
            try:
                feeds.refresh(db)
            except Exception as e:  # noqa: BLE001
                log.exception("deal feeds failed")
                alerts.job_failed("deal_feeds", e, db)
        if brickset.configured() and due(get_meta(db, "last_brickset_refresh"), 7):
            try:
                from .models import CollectionItem
                nums = [n for (n,) in db.query(CollectionItem.item_id).filter_by(kind="set").distinct()]
                if nums:
                    brickset.refresh(db, nums)
                set_meta(db, "last_brickset_refresh", datetime.utcnow().isoformat(timespec="seconds"))
                alerts.job_ok("brickset", db)
            except Exception as e:  # noqa: BLE001
                log.exception("brickset refresh failed")
                alerts.job_failed("brickset", e, db)
        if get_meta(db, "last_retire_check") != date.today().isoformat():
            try:
                retirement.alert_soon(db)
                set_meta(db, "last_retire_check", date.today().isoformat())
            except Exception:  # noqa: BLE001
                log.exception("retirement check failed")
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
