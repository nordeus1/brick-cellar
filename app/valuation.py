"""Collection value, daily snapshots and price movers."""
from datetime import date, timedelta

from sqlalchemy import func

from . import prices
from .models import CollectionItem, PriceHistory, ValueSnapshot


def collection_value(db):
    total, missing = 0.0, 0
    for c in db.query(CollectionItem):
        p = prices.best_price(db, c.kind, c.item_id, c.condition)
        if p is None:
            missing += 1
        else:
            total += p * c.quantity
    return round(total, 2), missing


def take_snapshot(db) -> ValueSnapshot:
    """One snapshot per day (re-running replaces today's)."""
    total, missing = collection_value(db)
    items = db.query(func.coalesce(func.sum(CollectionItem.quantity), 0)).scalar()
    n = db.query(CollectionItem).count()
    snap = db.get(ValueSnapshot, date.today())
    if not snap:
        snap = ValueSnapshot(day=date.today())
        db.add(snap)
    snap.total, snap.items, snap.priced = total, int(items), n - missing
    db.commit()
    return snap


def movers(db, days: int = 30, limit: int = 5):
    """Biggest relative price changes of owned items over the last `days` (base-currency history rows only)."""
    since = date.today() - timedelta(days=days)
    out = []
    for c in db.query(CollectionItem):
        rows = (db.query(PriceHistory).filter_by(kind=c.kind, item_id=c.item_id, condition=c.condition)
                .filter(PriceHistory.source != prices.WATCH).order_by(PriceHistory.day).all())
        by_source: dict[str, list] = {}
        for r in rows:
            by_source.setdefault(r.source, []).append(r)
        for src, rs in by_source.items():
            old = [r for r in rs if r.day >= since]
            if len(old) < 2 or not old[0].value:
                continue
            first, last = old[0], old[-1]
            if first.currency != last.currency:
                continue
            out.append({"kind": c.kind, "item_id": c.item_id, "source": src, "first": first.value,
                        "last": last.value, "currency": last.currency,
                        "pct": (last.value - first.value) / first.value * 100})
    out.sort(key=lambda x: x["pct"])
    return out
