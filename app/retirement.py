"""Retirement tracker. LEGO publishes no retirement API, so dates are entered by hand per set."""
from datetime import date, timedelta

from . import alerts
from .meta import get_meta, set_meta
from .models import BrickSet, SetRetirement

SOON_DAYS = 30


def listing(db) -> list[dict]:
    rows = (db.query(SetRetirement, BrickSet).join(BrickSet, BrickSet.set_num == SetRetirement.set_num).all())
    today = date.today()
    out = [{"set": s, "date": r.retiring_on, "note": r.note,
            "days": (r.retiring_on - today).days if r.retiring_on else None} for r, s in rows]
    return sorted(out, key=lambda x: (x["date"] is None, x["date"] or today, x["set"].name))


def alert_soon(db) -> int:
    """Push one alert for sets whose retirement is within SOON_DAYS (each set only once)."""
    today = date.today()
    limit = today + timedelta(days=SOON_DAYS)
    soon = [r for r in db.query(SetRetirement).filter(SetRetirement.retiring_on.isnot(None))
            if today <= r.retiring_on <= limit and get_meta(db, f"retire_alerted:{r.set_num}") != r.retiring_on.isoformat()]
    if not soon:
        return 0
    lines = []
    for r in sorted(soon, key=lambda x: x.retiring_on):
        s = db.get(BrickSet, r.set_num)
        lines.append(f"{r.set_num} {s.name if s else ''}: {r.retiring_on.isoformat()}")
    if alerts.send("BrickCellar: sets retiring soon", "\n".join(lines)):
        for r in soon:
            set_meta(db, f"retire_alerted:{r.set_num}", r.retiring_on.isoformat())
    return len(soon)
