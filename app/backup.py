"""Consistent SQLite backups (uses SQLite's online backup API, safe while the app runs)."""
import logging
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from . import config, timefmt
from .db import engine

log = logging.getLogger("backup")


def db_path() -> Path:
    if engine.url.get_backend_name() != "sqlite" or not engine.url.database:
        raise RuntimeError("Backups are only supported for SQLite")
    return Path(engine.url.database)


def make_backup(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(db_path())
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dest


def list_backups() -> list[dict]:
    out = []
    for f in sorted(config.BACKUP_DIR.glob("bricks-*.db"), reverse=True):
        st = f.stat()
        out.append({"name": f.name, "size_mb": round(st.st_size / 1e6, 1),
                    "time": timefmt.local(datetime.fromtimestamp(st.st_mtime, timezone.utc))})
    return out


def auto_backup(today: date | None = None) -> Path | None:
    """One backup per day named bricks-auto-YYYYMMDD.db; keeps the newest BACKUP_KEEP of them."""
    today = today or date.today()
    target = config.BACKUP_DIR / f"bricks-auto-{today:%Y%m%d}.db"
    if target.exists():
        return None
    make_backup(target)
    autos = sorted(config.BACKUP_DIR.glob("bricks-auto-*.db"), reverse=True)
    for old in autos[config.BACKUP_KEEP:]:
        old.unlink(missing_ok=True)
    log.info("backup written: %s", target)
    return target
