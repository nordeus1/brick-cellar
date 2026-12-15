from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Theme(Base):
    __tablename__ = "themes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class BrickSet(Base):
    __tablename__ = "sets"
    set_num: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, index=True)
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    theme_id: Mapped[int | None] = mapped_column(Integer, index=True)
    num_parts: Mapped[int | None] = mapped_column(Integer)
    img_url: Mapped[str | None] = mapped_column(String)


class Minifig(Base):
    __tablename__ = "minifigs"
    fig_num: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, index=True)
    num_parts: Mapped[int | None] = mapped_column(Integer)
    img_url: Mapped[str | None] = mapped_column(String)


class SetMinifig(Base):
    """Which minifigs come in which set (from Rebrickable inventories)."""
    __tablename__ = "set_minifigs"
    set_num: Mapped[str] = mapped_column(String, ForeignKey("sets.set_num"), primary_key=True)
    fig_num: Mapped[str] = mapped_column(String, ForeignKey("minifigs.fig_num"), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)


Index("ix_set_minifigs_fig", SetMinifig.fig_num)


class CollectionItem(Base):
    __tablename__ = "collection"
    __table_args__ = (UniqueConstraint("kind", "item_id", "condition"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # "set" | "minifig"
    item_id: Mapped[str] = mapped_column(String)  # set_num or fig_num
    condition: Mapped[str] = mapped_column(String, default="new")  # "new" | "used"
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    purchase_price: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(String)
    purchase_date: Mapped[date | None] = mapped_column(Date)
    store: Mapped[str | None] = mapped_column(String)
    box_condition: Mapped[str | None] = mapped_column(String)   # mint | good | worn | damaged | none
    status: Mapped[str | None] = mapped_column(String)          # sealed | built | displayed | taken_apart
    added_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Price(Base):
    __tablename__ = "prices"
    __table_args__ = (UniqueConstraint("kind", "item_id", "source", "condition"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    item_id: Mapped[str] = mapped_column(String, index=True)
    source: Mapped[str] = mapped_column(String)  # "bricklink" | "manual" | ...
    condition: Mapped[str] = mapped_column(String)
    currency: Mapped[str] = mapped_column(String)
    value: Mapped[float] = mapped_column(Float)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Meta(Base):
    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String)


class PriceHistory(Base):
    """One row per item/source/condition per day (the latest value of that day)."""
    __tablename__ = "price_history"
    __table_args__ = (Index("ix_price_history_item", "kind", "item_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    item_id: Mapped[str] = mapped_column(String)
    source: Mapped[str] = mapped_column(String)
    condition: Mapped[str] = mapped_column(String)
    currency: Mapped[str] = mapped_column(String)
    value: Mapped[float] = mapped_column(Float)
    day: Mapped[date] = mapped_column(Date)


class Secret(Base):
    """API key saved from the UI: AES-GCM ciphertext plus the scrypt salt (see secrets_store.py)."""
    __tablename__ = "secrets"
    name: Mapped[str] = mapped_column(String, primary_key=True)
    salt: Mapped[str] = mapped_column(String)
    token: Mapped[str] = mapped_column(String)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ValueSnapshot(Base):
    """Estimated collection value per day, in the base currency (BRICKS_CURRENCY)."""
    __tablename__ = "value_snapshots"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    total: Mapped[float] = mapped_column(Float)
    items: Mapped[int] = mapped_column(Integer)
    priced: Mapped[int] = mapped_column(Integer)


class SetRetirement(Base):
    """Retirement date of a set, entered by hand (Rebrickable has no such data)."""
    __tablename__ = "set_retirement"
    set_num: Mapped[str] = mapped_column(String, primary_key=True)
    retiring_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String)


class SetExtra(Base):
    """Extra per-set data from Brickset and BrickEconomy (fetched on demand, refreshed weekly for owned sets)."""
    __tablename__ = "set_extra"
    set_num: Mapped[str] = mapped_column(String, primary_key=True)
    brickset_at: Mapped[datetime | None] = mapped_column(DateTime)
    ean: Mapped[str | None] = mapped_column(String)
    rating: Mapped[float | None] = mapped_column(Float)
    instructions: Mapped[int | None] = mapped_column(Integer)
    first_date: Mapped[date | None] = mapped_column(Date)
    exit_date: Mapped[date | None] = mapped_column(Date)
    retail_price: Mapped[float | None] = mapped_column(Float)
    retail_currency: Mapped[str | None] = mapped_column(String)
    economy_at: Mapped[datetime | None] = mapped_column(DateTime)
    eco_value: Mapped[float | None] = mapped_column(Float)
    eco_retail: Mapped[float | None] = mapped_column(Float)
    eco_growth: Mapped[float | None] = mapped_column(Float)
    eco_retired: Mapped[str | None] = mapped_column(String)
    eco_raw: Mapped[str | None] = mapped_column(String)


class DealItem(Base):
    """One post from a deal feed (Reddit, Pepper...)."""
    __tablename__ = "deal_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String)
    guid: Mapped[str] = mapped_column(String, unique=True)
    title: Mapped[str] = mapped_column(String)
    url: Mapped[str] = mapped_column(String)
    published: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    set_num: Mapped[str | None] = mapped_column(String)
    price_text: Mapped[str | None] = mapped_column(String)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
