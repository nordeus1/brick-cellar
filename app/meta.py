"""Tiny key/value store on top of the meta table."""
from sqlalchemy.dialects.sqlite import insert

from .models import Meta


def get_meta(db, key: str, default: str | None = None) -> str | None:
    m = db.get(Meta, key)
    return m.value if m else default


def set_meta(db, key: str, value: str) -> None:
    stmt = insert(Meta).values(key=key, value=value)
    db.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value}))
    db.commit()
