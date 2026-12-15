import csv
import io
import shutil
import tempfile
import threading
import hmac
from datetime import date, datetime, timezone
from urllib.parse import urlencode
from pathlib import Path
from contextlib import asynccontextmanager

import requests
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import alerts, auth, backup, brickeconomy, brickset, charts, cheapest, config, diagnostics, feeds, fx, mocs, prices, retirement, secrets_store, scheduler, sync, timefmt, updates, valuation
from .db import SessionLocal, get_db, init_db
from .models import (BrickSet, CollectionItem, Meta, Minifig, Price, PriceHistory, SetExtra, SetMinifig, SetRetirement, Theme, DealItem,
                     ValueSnapshot)

PAGE = 48
templates = Jinja2Templates(directory=str(config.BASE_DIR / "templates"))


def short_num(num: str) -> str:
    """Show '75192' for '75192-1' (the usual single-version case); keep '-2', '-3'... visible."""
    return num[:-2] if num.endswith("-1") else num


def set_sub(s) -> str:
    """'2021 · 1234 pcs'. Sets announced for a future year, or with no parts list yet, say so."""
    year = f"{s.year}" if s.year else ""
    if s.year and s.year > date.today().year:
        year += " (upcoming)"
    return f"{year} · {s.num_parts} pcs" if s.num_parts else f"{year} · parts n/a"


def img_src(url: str | None, num: str) -> str:
    """Catalog image URL, falling back to Rebrickable's predictable CDN path."""
    return url or f"https://cdn.rebrickable.com/media/sets/{num}.jpg"


def img_attrs(url: str | None, num: str) -> Markup:
    """src plus fallbacks for <img>: Rebrickable first, then Brickset and BrickLink for sets.
    The browser walks data-alt on error (see imgFail in app.js) and finally shows a placeholder."""
    alts = [] if num.startswith("fig-") else [
        f"https://images.brickset.com/sets/images/{num}.jpg",
        f"https://img.bricklink.com/ItemImage/SN/0/{num}.png"]
    return Markup('src="{}" data-alt="{}" referrerpolicy="no-referrer" onerror="imgFail(this)"').format(
        img_src(url, num), "|".join(alts))


templates.env.filters["short_num"] = short_num
templates.env.filters["local"] = timefmt.local
templates.env.globals.update(version=config.VERSION, currency=config.CURRENCY, img_src=img_src, img_attrs=img_attrs,
                            login_on=auth.enabled, money=fx.money, rate_note=fx.rate_note, display_cur=fx.display_currency,
                            currency_options=fx.options, rate_date=fx.rate_date, short=short_num)


@asynccontextmanager
async def lifespan(app):
    init_db()
    with SessionLocal() as db:
        empty = db.query(BrickSet).first() is None
    if empty and config.SYNC_ON_START:
        sync.start_sync_thread()
    scheduler.start()
    yield


app = FastAPI(title="BrickCellar", version=config.VERSION, lifespan=lifespan)
app.add_middleware(auth.AuthMiddleware)


@app.middleware("http")
async def display_currency_cookie(request: Request, call_next):
    fx.use_currency(request.cookies.get(fx.COOKIE))
    return await call_next(request)

app.mount("/static", StaticFiles(directory=str(config.BASE_DIR / "static")), name="static")


def meta(db, key):
    m = db.get(Meta, key)
    return m.value if m else None


def owned_map(db, kind):
    out = {}
    for c in db.query(CollectionItem).filter_by(kind=kind):
        out[c.item_id] = out.get(c.item_id, 0) + c.quantity
    return out


collection_value = valuation.collection_value


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    value, missing = collection_value(db)
    n_sets = db.query(func.coalesce(func.sum(CollectionItem.quantity), 0)).filter_by(kind="set").scalar()
    n_figs = db.query(func.coalesce(func.sum(CollectionItem.quantity), 0)).filter_by(kind="minifig").scalar()
    spent = db.query(func.coalesce(func.sum(CollectionItem.purchase_price * CollectionItem.quantity), 0)).scalar()
    recent = db.query(CollectionItem).order_by(CollectionItem.added_at.desc()).limit(8).all()
    to_find = sum(n for _, n in completeness(db)["to_find"].values())
    snaps = db.query(ValueSnapshot).order_by(ValueSnapshot.day).all()
    cur = fx.display_currency()
    pts = [(x.day, fx.convert(x.total, config.CURRENCY, cur)) for x in snaps]
    pts = [(d, v) for d, v in pts if v is not None]
    chart = charts.line_chart(pts, cur)
    mv = valuation.movers(db)
    names = {}
    for m in mv:
        o = db.get(BrickSet, m["item_id"]) if m["kind"] == "set" else db.get(Minifig, m["item_id"])
        names[m["item_id"]] = o.name if o else m["item_id"]
    return templates.TemplateResponse(request, "index.html", dict(to_find=to_find, chart=chart, names=names,
        gainers=[m for m in reversed(mv) if m["pct"] > 0][:5], losers=[m for m in mv if m["pct"] < 0][:5],
        n_sets=n_sets, n_figs=n_figs, value=value, missing=missing, n_missing=_n_missing(db), spent=round(spent or 0, 2),
        recent=[enrich(db, c) for c in recent], catalog=db.query(BrickSet).count(),
        last_sync=meta(db, "last_sync"), syncing=sync.status))


def completeness(db) -> dict:
    """For every owned set: how many of its minifigure slots you own (minifigures are tracked separately
    in the collection), which are missing, and the overall to-find list."""
    sets = owned_map(db, "set")
    if not sets:
        return {"sets": {}, "to_find": {}}
    figs_owned = owned_map(db, "minifig")
    rows = (db.query(SetMinifig, Minifig).join(Minifig, Minifig.fig_num == SetMinifig.fig_num)
            .filter(SetMinifig.set_num.in_(list(sets))).all())
    per_set: dict[str, dict] = {sn: {"need": 0, "have": 0, "missing": []} for sn in sets}
    need_total: dict[str, int] = {}
    fig_obj: dict[str, Minifig] = {}
    for sm, fig in rows:
        need = sm.quantity * sets[sm.set_num]
        have = min(figs_owned.get(fig.fig_num, 0), need)
        e = per_set[sm.set_num]
        e["need"] += need
        e["have"] += have
        if have < need:
            e["missing"].append((fig, need - have))
        need_total[fig.fig_num] = need_total.get(fig.fig_num, 0) + need
        fig_obj[fig.fig_num] = fig
    to_find = {fn: (fig_obj[fn], n - figs_owned.get(fn, 0)) for fn, n in need_total.items()
               if n > figs_owned.get(fn, 0)}
    return {"sets": per_set, "to_find": to_find}


def _figs_summary(e):
    return {"need": e["need"], "have": e["have"]} if e else None


def _year_of(db, kind, item_id, obj):
    """Release year of a set; for a minifigure the first year it came in a set."""
    if kind == "set":
        return obj.year if obj else None
    return (db.query(func.min(BrickSet.year)).join(SetMinifig, SetMinifig.set_num == BrickSet.set_num)
            .filter(SetMinifig.fig_num == item_id).scalar())


def enrich(db, c, comp=None):
    m = db.get(BrickSet, c.item_id) if c.kind == "set" else db.get(Minifig, c.item_id)
    return {"id": c.id, "kind": c.kind, "item_id": c.item_id, "name": m.name if m else c.item_id,
            "img": m.img_url if m else None, "condition": c.condition, "quantity": c.quantity,
            "purchase_price": c.purchase_price, "notes": c.notes, "store": c.store,
            "purchase_date": c.purchase_date.isoformat() if c.purchase_date else None,
            "box_condition": c.box_condition, "status": c.status, "year": _year_of(db, c.kind, c.item_id, m),
            "figs": _figs_summary((comp or {}).get("sets", {}).get(c.item_id)) if c.kind == "set" else None,
            "price": prices.best_price(db, c.kind, c.item_id, c.condition)}


def _int(v: str) -> int | None:
    return int(v) if str(v).strip().lstrip("-").isdigit() else None


def qs(filters: dict, **override) -> str:
    """Query string for links: current filters plus overrides, empty values dropped."""
    merged = {**filters, **override}
    return urlencode({k: v for k, v in merged.items() if v not in (None, "")})


templates.env.globals["qs"] = qs


def _price_sort_subq(kind: str):
    """Highest known price per item (any source/condition): only used to sort lists."""
    return (select(Price.item_id.label("iid"), func.max(Price.value).label("pv"))
            .where(Price.kind == kind).group_by(Price.item_id).subquery())


def _apply_owned(query, id_col, kind: str, owned: str):
    if owned in ("yes", "no"):
        ids = select(CollectionItem.item_id).where(CollectionItem.kind == kind)
        query = query.filter(id_col.in_(ids) if owned == "yes" else ~id_col.in_(ids))
    return query


def _sorted(query, columns: dict, sort: str, direction: str, default: str, id_col, kind: str):
    sort = sort if sort in columns or sort == "price" else default
    asc = direction == "asc"
    if sort == "price":
        sub = _price_sort_subq(kind)
        query = query.outerjoin(sub, sub.c.iid == id_col)
        col = sub.c.pv
    else:
        col = columns[sort]
    return query.order_by(col.asc().nulls_last() if asc else col.desc().nulls_last(), id_col), sort, "asc" if asc else "desc"


def _pack_set_nums(db):
    """Set numbers that are really blind-bag minifigure packs (Rebrickable lists them as sets).

    A pack is a set in a 'Collectible Minifigures' theme (or any child theme), or a 71xxx set that
    contains minifigures - 71049 (F1) is one of those, whatever theme it sits in.
    """
    labels = _theme_labels(db)
    tids = [tid for tid, lab in labels.items() if "collectible minifig" in lab.lower()]
    nums = {r[0] for r in db.query(BrickSet.set_num).filter(BrickSet.theme_id.in_(tids))} if tids else set()
    nums |= {r[0] for r in db.query(BrickSet.set_num).join(SetMinifig, SetMinifig.set_num == BrickSet.set_num)
             .filter(BrickSet.set_num.like("71%")).distinct()}
    return nums


@app.get("/sets", response_class=HTMLResponse)
def sets_page(request: Request, q: str = "", theme: str = "", tab: str = "released", year_from: str = "",
              year_to: str = "", owned: str = "", sort: str = "year", dir: str = "desc", page: int = 1,
              packs: str = "", db: Session = Depends(get_db)):
    query = db.query(BrickSet)
    if packs not in ("yes", "only"):   # minifigure packs belong under Minifigures, not in the sets list
        hidden = _pack_set_nums(db)
        if hidden:
            query = query.filter(BrickSet.set_num.notin_(hidden))
    elif packs == "only":
        query = query.filter(BrickSet.set_num.in_(_pack_set_nums(db) or {""}))
    if q:
        query = query.filter(or_(BrickSet.name.ilike(f"%{q}%"), BrickSet.set_num.ilike(f"{q}%")))
    theme_id = _int(theme)   # the form sends theme="" for "All themes"
    if theme_id:
        query = query.filter(BrickSet.theme_id == theme_id)
    y_from, y_to = _int(year_from), _int(year_to)
    if y_from is not None:
        query = query.filter(BrickSet.year >= y_from)
    if y_to is not None:
        query = query.filter(BrickSet.year <= y_to)
    query = _apply_owned(query, BrickSet.set_num, "set", owned)
    # Announced sets (future year) live in their own tab so they don't bury the released ones.
    tab = "upcoming" if tab == "upcoming" else "released"
    this_year = date.today().year
    query = (query.filter(BrickSet.year > this_year) if tab == "upcoming"
             else query.filter(or_(BrickSet.year <= this_year, BrickSet.year.is_(None))))
    total = query.count()
    if sort == "theme":   # grouped by series/theme (e.g. Speed Champions), newest sets first inside each
        dir = "desc" if dir == "desc" else "asc"
        tcol = Theme.name.desc() if dir == "desc" else Theme.name.asc()
        query = (query.outerjoin(Theme, Theme.id == BrickSet.theme_id)
                 .order_by(tcol.nulls_last(), BrickSet.year.desc().nulls_last(), BrickSet.set_num))
    else:
        query, sort, dir = _sorted(query, {"year": BrickSet.year, "name": BrickSet.name, "parts": BrickSet.num_parts},
                                   sort, dir, "year", BrickSet.set_num, "set")
    items = query.offset((page - 1) * PAGE).limit(PAGE).all()
    themes = db.query(Theme).order_by(Theme.name).all()
    labels = _theme_labels(db) if sort == "theme" else {}
    fig_counts = dict(db.query(SetMinifig.set_num, func.count(SetMinifig.fig_num))
                      .filter(SetMinifig.set_num.in_([s.set_num for s in items])).group_by(SetMinifig.set_num).all())
    filters = dict(tab=tab, q=q, theme=theme_id or "", year_from=y_from if y_from is not None else "",
                   year_to=y_to if y_to is not None else "", owned=owned, packs=packs, sort=sort, dir=dir)
    return templates.TemplateResponse(request, "catalog.html", dict(
        kind="set", title="Sets", items=[{"id": s.set_num, "name": s.name, "img": s.img_url, "sub": set_sub(s),
                "price": prices.best_price(db, "set", s.set_num, "new"), "promo": prices.watch_price(db, s.set_num),
                "figs": fig_counts.get(s.set_num, 0),
                "group": (labels.get(s.theme_id) or "No series") if sort == "theme" else None}
               for s in items],
        owned=owned_map(db, "set"), q=q, theme=theme_id, themes=themes, theme_name=(db.get(Theme, theme_id).name if theme_id and db.get(Theme, theme_id) else ""), tab=tab, filters=filters,
        sorts=[("year", "Release year"), ("theme", "Series (grouped)"), ("name", "Name"), ("parts", "Parts"), ("price", "Price")],
        page=page, total=total, pages=-(-total // PAGE)))


def _theme_labels(db) -> dict[int, str]:
    """Theme id -> 'Parent › Name' (Rebrickable themes are nested, e.g. Collectible Minifigures › Series 29)."""
    rows = {t.id: t for t in db.query(Theme).all()}

    def label(t):
        parts, seen = [t.name], {t.id}
        while t.parent_id and t.parent_id in rows and t.parent_id not in seen:
            t = rows[t.parent_id]
            seen.add(t.id)
            parts.append(t.name)
        return " › ".join(reversed(parts))
    return {tid: label(t) for tid, t in rows.items()}


def _fig_ids_in_themes(theme_ids):
    return (select(SetMinifig.fig_num).join(BrickSet, BrickSet.set_num == SetMinifig.set_num)
            .where(BrickSet.theme_id.in_(theme_ids)))


def _fig_series_subq():
    """Per minifigure: the name of its (alphabetically first) series, for sorting."""
    return (select(SetMinifig.fig_num.label("fn"), func.min(Theme.name).label("sname"))
            .join(BrickSet, BrickSet.set_num == SetMinifig.set_num).join(Theme, Theme.id == BrickSet.theme_id)
            .group_by(SetMinifig.fig_num).subquery())


def _fig_year_subq():
    """Per minifigure: the first year it appeared in a set (Rebrickable has no year for minifigures themselves)."""
    return (select(SetMinifig.fig_num.label("yfn"), func.min(BrickSet.year).label("year"))
            .join(BrickSet, BrickSet.set_num == SetMinifig.set_num).group_by(SetMinifig.fig_num).subquery())


@app.get("/minifigs", response_class=HTMLResponse)
def minifigs_page(request: Request, q: str = "", owned: str = "", theme: str = "", sort: str = "name",
                  dir: str = "asc", page: int = 1, db: Session = Depends(get_db)):
    query = db.query(Minifig)
    if q:
        query = query.filter(or_(Minifig.name.ilike(f"%{q}%"), Minifig.fig_num.ilike(f"{q}%")))
    theme_id = _int(theme)
    if theme_id:
        query = query.filter(Minifig.fig_num.in_(_fig_ids_in_themes(_theme_ids(db, theme_id))))
    query = _apply_owned(query, Minifig.fig_num, "minifig", owned)
    total = query.count()
    if sort == "series":
        sq = _fig_series_subq()
        query = query.outerjoin(sq, sq.c.fn == Minifig.fig_num)
        asc = dir == "asc"
        query = query.order_by(func.length(sq.c.sname).asc() if asc else func.length(sq.c.sname).desc(),
                               sq.c.sname.asc() if asc else sq.c.sname.desc(), Minifig.fig_num)
        dir = "asc" if asc else "desc"
    elif sort == "year":
        yq = _fig_year_subq()
        query = query.outerjoin(yq, yq.c.yfn == Minifig.fig_num)
        dir = "desc" if dir == "desc" else "asc"
        query = query.order_by(yq.c.year.desc().nulls_last() if dir == "desc" else yq.c.year.asc().nulls_last(), Minifig.fig_num)
    else:
        query, sort, dir = _sorted(query, {"name": Minifig.name, "parts": Minifig.num_parts},
                                   sort, dir, "name", Minifig.fig_num, "minifig")
    items = query.offset((page - 1) * PAGE).limit(PAGE).all()
    yq = _fig_year_subq()
    year_of = dict(db.query(yq.c.yfn, yq.c.year).filter(yq.c.yfn.in_([m.fig_num for m in items])).all())
    sq = _fig_series_subq()
    series_of = dict(db.query(sq.c.fn, sq.c.sname).filter(sq.c.fn.in_([m.fig_num for m in items])).all())
    labels = _theme_labels(db)
    fig_themes = (db.query(Theme.id, Theme.name).join(BrickSet, BrickSet.theme_id == Theme.id)
                  .join(SetMinifig, SetMinifig.set_num == BrickSet.set_num).distinct().order_by(Theme.name).all())
    themes = [{"id": tid, "name": labels.get(tid, name)} for tid, name in fig_themes]
    filters = dict(q=q, owned=owned, theme=theme_id or "", sort=sort, dir=dir)
    return templates.TemplateResponse(request, "catalog.html", dict(
        kind="minifig", title="Minifigures", tab=None,
        items=[{"id": m.fig_num, "name": m.name, "img": m.img_url,
                "sub": " · ".join(x for x in [str(year_of.get(m.fig_num) or "") or None, f"{m.num_parts} parts" if m.num_parts else "parts n/a", series_of.get(m.fig_num)] if x),
                "price": prices.best_price(db, "minifig", m.fig_num, "new"), "promo": None,
                "group": (series_of.get(m.fig_num) or "No series") if sort == "series" else None} for m in items],
        owned=owned_map(db, "minifig"), q=q, theme=theme_id, themes=themes, filters=filters,
        theme_name=labels.get(theme_id, "") if theme_id else "", theme_label="All series",
        sorts=[("name", "Name"), ("year", "Release year"), ("series", "Series (grouped)"), ("parts", "Parts"), ("price", "Price")],
        page=page, total=total, pages=-(-total // PAGE)))


def _series_rows(db) -> list[dict]:
    pairs = (db.query(BrickSet.theme_id, SetMinifig.fig_num).join(SetMinifig, SetMinifig.set_num == BrickSet.set_num)
             .filter(BrickSet.theme_id.isnot(None)).distinct().all())
    by_theme: dict[int, set] = {}
    for tid, fn in pairs:
        by_theme.setdefault(tid, set()).add(fn)
    have_figs = set(owned_map(db, "minifig"))
    labels = _theme_labels(db)
    rows = []
    for tid, figs in by_theme.items():
        have = len(figs & have_figs)
        rows.append({"id": tid, "label": labels.get(tid, str(tid)), "total": len(figs), "have": have,
                     "missing": len(figs) - have, "pct": round(100 * have / len(figs))})
    return rows


def _natural(label: str):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", label)]


@app.get("/series", response_class=HTMLResponse)
def series_page(request: Request, q: str = "", state: str = "", sort: str = "name", db: Session = Depends(get_db)):
    """Every series (Rebrickable theme that has minifigures) with how many of its minifigures you own."""
    rows = _series_rows(db)
    if q:
        rows = [r for r in rows if q.lower() in r["label"].lower()]
    if state == "progress":
        rows = [r for r in rows if 0 < r["have"] < r["total"]]
    elif state == "complete":
        rows = [r for r in rows if r["have"] == r["total"]]
    elif state == "none":
        rows = [r for r in rows if r["have"] == 0]
    elif state == "incomplete":
        rows = [r for r in rows if r["have"] < r["total"]]
    if sort == "missing":
        rows.sort(key=lambda r: (-r["missing"], _natural(r["label"])))
    elif sort == "progress":
        rows.sort(key=lambda r: (-r["pct"], _natural(r["label"])))
    else:
        sort = "name"
        rows.sort(key=lambda r: _natural(r["label"]))
    return templates.TemplateResponse(request, "series.html", dict(rows=rows, q=q, state=state, sort=sort, tab="series"))


@app.get("/series/{theme_id}", response_class=HTMLResponse)
def series_detail(request: Request, theme_id: int, show: str = "all", db: Session = Depends(get_db)):
    theme = db.get(Theme, theme_id)
    if not theme:
        raise HTTPException(404, "Series not found")
    ids = _theme_ids(db, theme_id)
    rows = (db.query(Minifig, func.min(BrickSet.set_num)).join(SetMinifig, SetMinifig.fig_num == Minifig.fig_num)
            .join(BrickSet, BrickSet.set_num == SetMinifig.set_num).filter(BrickSet.theme_id.in_(ids))
            .group_by(Minifig.fig_num).all())
    rows.sort(key=lambda r: (_natural(r[1]), r[0].fig_num))
    have = owned_map(db, "minifig")
    figs = [{"fig": m, "set_num": sn, "owned": have.get(m.fig_num, 0)} for m, sn in rows]
    n_have = sum(1 for f in figs if f["owned"])
    shown = [f for f in figs if show == "all" or (show == "owned") == bool(f["owned"])] if show in ("owned", "missing") else figs
    return templates.TemplateResponse(request, "series_detail.html", dict(
        theme=theme, label=_theme_labels(db).get(theme_id, theme.name), figs=shown, total=len(figs), have=n_have,
        show=show if show in ("owned", "missing") else "all", tab="series"))


def _history_chart(db, kind, item_id):
    """Price history per source and condition, converted to the display currency."""
    cur = fx.display_currency()
    rows = (db.query(PriceHistory).filter_by(kind=kind, item_id=item_id).order_by(PriceHistory.day).all())
    groups: dict[tuple, list] = {}
    for r in rows:
        v = fx.convert(r.value, r.currency, cur)
        if v is not None:
            groups.setdefault((r.source, r.condition), []).append((r.day, v))
    return [(f"{src} · {cond}", charts.line_chart(pts, cur, height=150)) for (src, cond), pts in sorted(groups.items())]


@app.get("/sets/{set_num}", response_class=HTMLResponse)
def set_detail(request: Request, set_num: str, db: Session = Depends(get_db)):
    s = db.get(BrickSet, set_num)
    if not s:
        raise HTTPException(404, "Set not found")
    figs = (db.query(Minifig, SetMinifig.quantity).join(SetMinifig, SetMinifig.fig_num == Minifig.fig_num)
            .filter(SetMinifig.set_num == set_num).all())
    theme = db.get(Theme, s.theme_id) if s.theme_id else None
    comp = completeness(db)["sets"].get(set_num)
    return templates.TemplateResponse(request, "set_detail.html", dict(
        s=s, theme=theme, figs=figs, comp=comp, owned=owned_map(db, "set").get(set_num, 0),
        price_new=prices.best_price(db, "set", set_num, "new"), price_used=prices.best_price(db, "set", set_num, "used"),
        owned_figs=owned_map(db, "minifig"), promo=prices.watch_price(db, set_num),
        history=_history_chart(db, "set", set_num), n_set=set_num, retire=db.get(SetRetirement, set_num),
        extra=db.get(SetExtra, set_num), has_brickset=brickset.configured(), has_economy=brickeconomy.configured(),
        age=(date.today().year - s.year) if s.year else None))


@app.get("/minifigs/{fig_num}", response_class=HTMLResponse)
def minifig_detail(request: Request, fig_num: str, db: Session = Depends(get_db)):
    m = db.get(Minifig, fig_num)
    if not m:
        raise HTTPException(404, "Minifigure not found")
    sets = (db.query(BrickSet, SetMinifig.quantity).join(SetMinifig, SetMinifig.set_num == BrickSet.set_num)
            .filter(SetMinifig.fig_num == fig_num).order_by(BrickSet.year.desc()).all())
    labels = _theme_labels(db)
    series = sorted({(s.theme_id, labels.get(s.theme_id, "")) for s, _ in sets if s.theme_id}, key=lambda x: x[1])
    return templates.TemplateResponse(request, "minifig_detail.html", dict(
        m=m, sets=sets, series=series, owned=owned_map(db, "minifig").get(fig_num, 0),
        year=min((st.year for st, _ in sets if st.year), default=None),
        price_new=prices.best_price(db, "minifig", fig_num, "new"),
        price_used=prices.best_price(db, "minifig", fig_num, "used"), history=_history_chart(db, "minifig", fig_num)))


def _n_missing(db) -> int:
    return sum(n for _, n in completeness(db)["to_find"].values())


@app.get("/collection", response_class=HTMLResponse)
def collection_page(request: Request, kind: str = "", sort: str = "added", theme: str = "", db: Session = Depends(get_db)):
    qs = db.query(CollectionItem)
    if kind in ("set", "minifig"):
        qs = qs.filter_by(kind=kind)
    comp = completeness(db)
    items = [enrich(db, c, comp) for c in qs.order_by(CollectionItem.added_at.desc())]
    sort = sort if sort in ("added", "name", "value", "series", "year") else "added"
    # Series/theme of every item: the set's theme, or the minifigure's first series.
    set_ids = [i["item_id"] for i in items if i["kind"] == "set"]
    fig_ids = [i["item_id"] for i in items if i["kind"] == "minifig"]
    theme_of = dict(db.query(BrickSet.set_num, Theme.name).join(Theme, Theme.id == BrickSet.theme_id)
                    .filter(BrickSet.set_num.in_(set_ids)).all()) if set_ids else {}
    sq = _fig_series_subq()
    series_of = dict(db.query(sq.c.fn, sq.c.sname).filter(sq.c.fn.in_(fig_ids)).all()) if fig_ids else {}
    for i in items:
        i["series"] = (theme_of if i["kind"] == "set" else series_of).get(i["item_id"]) or "No series"
    counts: dict[str, int] = {}
    for i in items:
        counts[i["series"]] = counts.get(i["series"], 0) + 1
    theme_chips = sorted(counts.items(), key=lambda kv: (kv[0] == "No series", -kv[1], _natural(kv[0])))
    if theme in counts:
        items = [i for i in items if i["series"] == theme]
    else:
        theme = ""
    if sort == "series":   # grouped by series/theme (e.g. Speed Champions, Collectible Minifigures Series 29)
        items.sort(key=lambda i: (i["series"] == "No series", _natural(i["series"]), i["name"].lower()))
    elif sort == "year":
        items.sort(key=lambda i: (i["year"] is None, -(i["year"] or 0), i["name"].lower()))
    elif sort == "name":
        items.sort(key=lambda i: i["name"].lower())
    elif sort == "value":
        items.sort(key=lambda i: -((i["price"] or 0) * i["quantity"]))
    value, missing = collection_value(db)
    n_sets = sum(i["quantity"] for i in items if i["kind"] == "set")
    n_figs = sum(i["quantity"] for i in items if i["kind"] == "minifig")
    return templates.TemplateResponse(request, "collection.html", dict(
        items=items, kind=kind, sort=sort, theme=theme, theme_chips=theme_chips, n_sets=n_sets, n_figs=n_figs, value=value, missing=missing,
        providers=[p.name for p in prices.PROVIDERS if p.configured()]))


@app.get("/missing", response_class=HTMLResponse)
def missing_page(request: Request, db: Session = Depends(get_db)):
    comp = completeness(db)
    rows = []
    for sn, e in comp["sets"].items():
        if e["missing"]:
            st = db.get(BrickSet, sn)
            rows.append({"set": st, "need": e["need"], "have": e["have"], "missing": e["missing"]})
    rows.sort(key=lambda r: (-len(r["missing"]), r["set"].name if r["set"] else ""))
    to_find = sum(n for _, n in comp["to_find"].values())
    return templates.TemplateResponse(request, "missing.html", dict(
        rows=rows, to_find=to_find, n_missing=to_find, kinds=len(comp["to_find"]), tab="missing", sort="added", kind=""))


@app.get("/cheapest")
def cheapest_old_url():
    return RedirectResponse("/deals", status_code=301)


def _community_deals(db, feed: str) -> dict:
    """Posts from the deal feeds, newest first; feed=mine keeps sets you own or marked as retiring."""
    q = db.query(DealItem)
    owned = owned_map(db, "set")
    retiring = {r.set_num for r in db.query(SetRetirement)}
    if feed == "mine":
        q = q.filter(DealItem.set_num.in_(list(owned) + list(retiring) or [""]))
    posts = q.order_by(DealItem.published.desc().nulls_last(), DealItem.id.desc()).limit(60).all()
    names = {b.set_num: b.name for b in db.query(BrickSet).filter(BrickSet.set_num.in_([p.set_num for p in posts if p.set_num]))}
    return dict(posts=posts, post_names=names, post_owned=owned, post_retiring=retiring, feed=feed,
                feed_count=len(feeds.feeds()), feed_last=meta(db, "last_feed_refresh"))


@app.get("/deals", response_class=HTMLResponse)
def cheapest_page(request: Request, feed: str = "", db: Session = Depends(get_db)):
    """Separate list: lowest current price in Polish shops (promoklocki.pl) for every set you checked or own."""
    owned = owned_map(db, "set")
    paid = {}
    for c in db.query(CollectionItem).filter_by(kind="set", condition="new"):
        if c.purchase_price:
            paid[c.item_id] = c.purchase_price
    rows = []
    for p in db.query(Price).filter_by(source=prices.WATCH).all():
        st = db.get(BrickSet, p.item_id)
        rows.append({"set": st, "set_num": p.item_id, "value": p.value, "currency": p.currency, "at": p.fetched_at,
                     "owned": owned.get(p.item_id, 0), "paid": paid.get(p.item_id)})
    rows.sort(key=lambda r: (r["set"].name.lower() if r["set"] else r["set_num"]))
    last = cheapest.last_run(db)
    return templates.TemplateResponse(request, "cheapest.html", dict(
        rows=rows, last=last, last_at=datetime.fromisoformat(last["at"]) if last else None,
        n_owned=sum(1 for r in rows if r["owned"]), running=cheapest.status["running"],
        **_community_deals(db, feed)))


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "settings.html", dict(
        last_sync=meta(db, "last_sync"), syncing=sync.status, secret_rows=secrets_store.status(), secrets_ok=secrets_store.available(),
        login_enabled=auth.enabled(), backups=backup.list_backups(), auto_backup=config.AUTO_BACKUP,
        auto_sync_days=config.AUTO_SYNC_DAYS, last_backup=meta(db, "last_backup"),
        rates_ok=bool(fx.rates()), jobs=alerts.job_states(db), alerts_on=bool(config.ALERT_URL), providers=[(p.name, p.configured()) for p in prices.PROVIDERS], data_dir=str(config.DATA_DIR)))


# ---------- JSON API ----------
class AddItem(BaseModel):
    kind: str = Field(pattern="^(set|minifig)$")
    item_id: str
    quantity: int = Field(1, ge=1, le=9999)
    condition: str = Field("new", pattern="^(new|used)$")
    purchase_price: float | None = None
    notes: str | None = None
    purchase_date: date | None = None
    store: str | None = None
    box_condition: str | None = Field(None, pattern="^(mint|good|worn|damaged|none)$")
    status: str | None = Field(None, pattern="^(sealed|built|displayed|taken_apart)$")


class UpdateItem(BaseModel):
    quantity: int | None = Field(None, ge=0, le=9999)
    condition: str | None = Field(None, pattern="^(new|used)$")
    purchase_price: float | None = None
    notes: str | None = None
    purchase_date: date | None = None
    store: str | None = None
    box_condition: str | None = Field(None, pattern="^(mint|good|worn|damaged|none)$")
    status: str | None = Field(None, pattern="^(sealed|built|displayed|taken_apart)$")
    manual_price: float | None = None


@app.post("/api/collection")
def add_item(body: AddItem, db: Session = Depends(get_db)):
    exists = db.get(BrickSet, body.item_id) if body.kind == "set" else db.get(Minifig, body.item_id)
    if not exists:
        raise HTTPException(404, "Unknown catalog item")
    row = db.query(CollectionItem).filter_by(kind=body.kind, item_id=body.item_id, condition=body.condition).first()
    if row:
        row.quantity += body.quantity
        if body.purchase_price is not None:
            row.purchase_price = body.purchase_price
    else:
        row = CollectionItem(**body.model_dump())
        db.add(row)
    db.commit()
    return {"id": row.id, "quantity": row.quantity, "name": exists.name}


def _add_missing_figs(db, wanted: dict[str, int], condition: str) -> dict:
    """Add minifigures you don't own yet (in any condition). Returns counts."""
    have = set(owned_map(db, "minifig"))
    names = []
    for fig, q in wanted.items():
        if fig in have:
            continue
        db.add(CollectionItem(kind="minifig", item_id=fig, quantity=q, condition=condition))
        m = db.get(Minifig, fig)
        names.append(f"{m.name if m else fig} ({fig}) ×{q}")
    db.commit()
    return {"added": len(names), "names": names, "already_owned": len(wanted) - len(names), "total": len(wanted)}


class BulkSet(BaseModel):
    set_num: str
    condition: str = Field("new", pattern="^(new|used)$")


@app.post("/api/collection/set-minifigs")
def add_set_minifigs(body: BulkSet, db: Session = Depends(get_db)):
    """Add every minifigure of one set (with the set's quantity) that you don't own yet."""
    if not db.get(BrickSet, body.set_num):
        raise HTTPException(404, "Set not found")
    wanted = {r.fig_num: r.quantity for r in db.query(SetMinifig).filter_by(set_num=body.set_num)}
    if not wanted:
        raise HTTPException(404, "This set has no minifigures listed")
    return _add_missing_figs(db, wanted, body.condition)


class BulkTheme(BaseModel):
    theme_id: int
    condition: str = Field("new", pattern="^(new|used)$")
    dry_run: bool = False


def _theme_ids(db, root: int) -> list[int]:
    ids, frontier = {root}, [root]
    while frontier:
        kids = [t.id for t in db.query(Theme).filter(Theme.parent_id.in_(frontier)).all() if t.id not in ids]
        ids.update(kids)
        frontier = kids
    return list(ids)


@app.post("/api/collection/series-minifigs")
def add_series_minifigs(body: BulkTheme, db: Session = Depends(get_db)):
    """Add every minifigure that comes with sets of a theme/series (and its sub-themes) that you don't own yet.
    dry_run only counts, so the UI can ask for confirmation."""
    if not db.get(Theme, body.theme_id):
        raise HTTPException(404, "Theme not found")
    set_nums = [s.set_num for s in db.query(BrickSet).filter(BrickSet.theme_id.in_(_theme_ids(db, body.theme_id)))]
    wanted: dict[str, int] = {}
    for i in range(0, len(set_nums), 500):
        for r in db.query(SetMinifig).filter(SetMinifig.set_num.in_(set_nums[i:i + 500])):
            wanted[r.fig_num] = max(wanted.get(r.fig_num, 0), r.quantity)
    if not wanted:
        raise HTTPException(404, "No minifigures listed for this series")
    if body.dry_run:
        have = set(owned_map(db, "minifig"))
        n = sum(1 for f in wanted if f not in have)
        return {"added": 0, "names": [], "to_add": n, "already_owned": len(wanted) - n, "total": len(wanted)}
    return _add_missing_figs(db, wanted, body.condition)


@app.patch("/api/collection/{cid}")
def update_item(cid: int, body: UpdateItem, db: Session = Depends(get_db)):
    row = db.get(CollectionItem, cid)
    if not row:
        raise HTTPException(404)
    data = body.model_dump(exclude_unset=True)
    manual = data.pop("manual_price", None)
    if data.get("quantity") == 0:
        db.delete(row)
        db.commit()
        return {"deleted": True}
    for k, v in data.items():
        setattr(row, k, v)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You already have that item in this condition; edit that row instead")
    if manual is not None:
        prices.set_price(db, row.kind, row.item_id, "manual", row.condition, manual)
    return {"ok": True}


@app.delete("/api/collection/{cid}")
def delete_item(cid: int, db: Session = Depends(get_db)):
    row = db.get(CollectionItem, cid)
    if row:
        db.delete(row)
        db.commit()
    return {"deleted": True}


def _refresh_all():
    with SessionLocal() as db:
        prices.refresh_all(db)


@app.post("/api/prices/refresh")
def refresh_prices(kind: str | None = None, item_id: str | None = None, condition: str = "new",
                   db: Session = Depends(get_db)):
    if not any(p.configured() for p in prices.PROVIDERS):
        raise HTTPException(400, "No price provider configured (see Settings)")
    if kind and item_id:
        return {"updated": prices.refresh_item(db, kind, item_id, condition)}
    threading.Thread(target=_refresh_all, daemon=True).start()
    return {"started": True}


def _norm_set(db, raw: str) -> str:
    raw = raw.strip()
    sn = raw if "-" in raw else f"{raw}-1"
    if not db.get(BrickSet, sn):
        raise HTTPException(404, f"Set {raw} not found in the catalog")
    return sn


@app.get("/api/sets/{set_num}/mocs")
def set_mocs(set_num: str, refresh: bool = False, db: Session = Depends(get_db)):
    """Alternate builds (MOCs) from Rebrickable that can be built from this set's parts."""
    if not db.get(BrickSet, set_num):
        raise HTTPException(404, "Set not found")
    try:
        d = mocs.alternates(set_num, refresh)
    except mocs.MocError as e:
        raise HTTPException(400, str(e))
    except requests.RequestException as e:
        raise HTTPException(502, f"Rebrickable is not reachable: {e}")
    return {"count": len(d["mocs"]), "mocs": d["mocs"]}


@app.post("/api/cheapest/check")
def cheapest_check(set_num: str, db: Session = Depends(get_db)):
    sn = _norm_set(db, set_num)
    res, err = prices.PROVIDERS_BY_NAME[prices.WATCH].lookup("set", sn, "new")
    if not res:
        raise HTTPException(502, f"promoklocki.pl gave no price for {sn}: {err}")
    prices.set_price(db, "set", sn, prices.WATCH, "new", res[0], res[1])
    return {"set_num": sn, "value": res[0], "currency": res[1]}


@app.post("/api/cheapest/refresh")
def cheapest_refresh(db: Session = Depends(get_db)):
    nums = cheapest.targets(db)
    if not nums:
        raise HTTPException(400, "Nothing to refresh yet: own a set or check one first")
    if not cheapest.start(nums):
        raise HTTPException(409, "A refresh is already running")
    return {"started": True, "count": len(nums)}


class BatchBody(BaseModel):
    set_nums: list[str]


@app.post("/api/cheapest/batch")
def cheapest_batch(body: BatchBody):
    """Fetch promoklocki prices for several sets in the background (one request per second)."""
    nums = list(dict.fromkeys(body.set_nums))[:100]
    if not cheapest.start(nums):
        raise HTTPException(409, "A refresh is already running")
    return {"started": True, "count": len(nums)}


@app.get("/api/cheapest/status")
def cheapest_status(db: Session = Depends(get_db)):
    return {**cheapest.status, "last": cheapest.last_run(db)}


@app.delete("/api/cheapest")
def cheapest_clear(db: Session = Depends(get_db)):
    """Remove every entry (and its price history) from the cheapest list."""
    return {"deleted": cheapest.clear(db)}


@app.delete("/api/cheapest/{set_num}")
def cheapest_remove(set_num: str, db: Session = Depends(get_db)):
    db.query(Price).filter_by(kind="set", item_id=set_num, source=prices.WATCH).delete()
    db.commit()
    return {"deleted": True}


class CurrencyBody(BaseModel):
    currency: str = Field(pattern="^[A-Z]{3}$")


@app.post("/api/settings/currency")
def set_currency(body: CurrencyBody, response: Response):
    if body.currency not in fx.options():
        raise HTTPException(400, "Unsupported currency")
    if body.currency != config.CURRENCY and not fx.rates():
        raise HTTPException(502, "NBP exchange rates are not available right now")
    response.set_cookie(fx.COOKIE, body.currency, max_age=365 * 86400, samesite="lax", httponly=True)
    return {"currency": body.currency, "rate_date": fx.rate_date()}


class SecretBody(BaseModel):
    value: str = Field(min_length=1, max_length=500)


@app.put("/api/secrets/{name}")
def put_secret(name: str, body: SecretBody):
    """Save an API key encrypted. The value is never returned by any endpoint."""
    if name not in secrets_store.NAMES:
        raise HTTPException(404, "Unknown key")
    if not secrets_store.available():
        raise HTTPException(400, "BRICKS_MASTER_KEY is not set in /etc/brick-cellar.env (update.sh adds it); keys cannot be stored safely without it")
    value = body.value.strip()
    if not value:
        raise HTTPException(400, "Empty value")
    secrets_store.set_value(name, value)
    return {"saved": name}


@app.delete("/api/secrets/{name}")
def delete_secret(name: str):
    if name not in secrets_store.NAMES:
        raise HTTPException(404, "Unknown key")
    secrets_store.delete(name)
    return {"deleted": name}


@app.post("/api/sync")
def trigger_sync():
    if not sync.status["running"]:
        sync.start_sync_thread()
    return sync.status


@app.get("/api/sync/status")
def sync_status():
    return sync.status


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", error: str = ""):
    return templates.TemplateResponse(request, "login.html", dict(next=auth.safe_next(next), error=error))


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    ip = request.client.host if request.client else "?"
    nxt = auth.safe_next(str(form.get("next", "/")))
    if auth.throttled(ip):
        return templates.TemplateResponse(request, "login.html", dict(next=nxt, error="Too many attempts, wait a few minutes."), status_code=429)
    if not auth.enabled() or auth.check_password(str(form.get("password", ""))):
        resp = RedirectResponse(nxt, status_code=303)
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        resp.set_cookie(auth.COOKIE, auth.make_token(), max_age=config.SESSION_DAYS * 86400,
                        httponly=True, samesite="lax", secure=secure)
        return resp
    auth.record_failure(ip)
    return templates.TemplateResponse(request, "login.html", dict(next=nxt, error="Wrong password."), status_code=401)


@app.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE)
    return resp


@app.get("/api/backup")
def download_backup(background: BackgroundTasks):
    """Download a consistent copy of the database."""
    tmp = Path(tempfile.mkdtemp()) / f"bricks-backup-{datetime.now():%Y%m%d-%H%M}.db"
    try:
        backup.make_backup(tmp)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    background.add_task(shutil.rmtree, tmp.parent, True)
    return FileResponse(tmp, media_type="application/octet-stream", filename=tmp.name)


@app.post("/api/backup/now")
def backup_now():
    path = backup.make_backup(config.BACKUP_DIR / f"bricks-manual-{datetime.now():%Y%m%d-%H%M%S}.db")
    return {"saved": path.name}


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({
        "name": "BrickCellar", "short_name": "BrickCellar", "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#12151c", "theme_color": "#232a36",
        "description": "Self-hosted brick collection tracker",
        "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                  {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
    }, media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(config.BASE_DIR / "static" / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
def health():
    try:
        with SessionLocal() as db:
            db.execute(select(1))
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"status": "error", "version": config.VERSION, "db": str(e)[:200]}, status_code=503)
    return {"status": "ok", "version": config.VERSION, "db": "ok"}


def _metrics_text(db) -> str:
    snap = db.query(ValueSnapshot).order_by(ValueSnapshot.day.desc()).first()
    items = {k: n for k, n in db.query(CollectionItem.kind, func.coalesce(func.sum(CollectionItem.quantity), 0))
             .group_by(CollectionItem.kind)}
    lines = [
        "# TYPE brickcellar_info gauge", f'brickcellar_info{{version="{config.VERSION}"}} 1',
        "# TYPE brickcellar_collection_items gauge",
        f'brickcellar_collection_items{{kind="set"}} {items.get("set", 0)}',
        f'brickcellar_collection_items{{kind="minifig"}} {items.get("minifig", 0)}',
        "# TYPE brickcellar_collection_value gauge",
        f'brickcellar_collection_value{{currency="{config.CURRENCY}"}} {snap.total if snap else 0}',
        "# TYPE brickcellar_catalog_sets gauge", f"brickcellar_catalog_sets {db.query(BrickSet).count()}",
        "# TYPE brickcellar_catalog_minifigs gauge", f"brickcellar_catalog_minifigs {db.query(Minifig).count()}",
        "# TYPE brickcellar_sync_running gauge", f"brickcellar_sync_running {int(sync.status['running'])}",
        "# TYPE brickcellar_job_last_success_timestamp_seconds gauge",
        "# TYPE brickcellar_job_failing gauge"]
    for j in alerts.job_states(db):
        if j["ok_at"]:
            ts = datetime.fromisoformat(j["ok_at"]).replace(tzinfo=timezone.utc).timestamp()
            lines.append(f'brickcellar_job_last_success_timestamp_seconds{{job="{j["job"]}"}} {int(ts)}')
        lines.append(f'brickcellar_job_failing{{job="{j["job"]}"}} {1 if j["error"] else 0}')
    return "\n".join(lines) + "\n"


@app.get("/metrics")
def metrics(request: Request, db: Session = Depends(get_db)):
    """Prometheus text format. Open when login is off; with login on it needs the session cookie or
    `Authorization: Bearer $BRICKS_METRICS_TOKEN`."""
    bearer = request.headers.get("authorization", "")
    token_ok = bool(config.METRICS_TOKEN) and hmac.compare_digest(bearer, f"Bearer {config.METRICS_TOKEN}")
    if auth.enabled() and not token_ok and not auth.valid_token(request.cookies.get(auth.COOKIE)):
        raise HTTPException(401, "Login or metrics token required")
    return Response(_metrics_text(db), media_type="text/plain; version=0.0.4")


@app.get("/api/update-check")
def update_check(refresh: int = 0):
    return updates.check(force=bool(refresh))


@app.post("/api/diagnostics")
def run_diagnostics():
    return diagnostics.run_all()


@app.get("/retiring", response_class=HTMLResponse)
def retiring_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "retiring.html", dict(
        rows=retirement.listing(db), owned=owned_map(db, "set"), today=date.today(), soon=retirement.SOON_DAYS,
        alerts_on=bool(config.ALERT_URL)))


class RetireBody(BaseModel):
    retiring_on: date | None = None
    note: str | None = Field(None, max_length=200)


@app.put("/api/sets/{set_num}/retirement")
def set_retirement(set_num: str, body: RetireBody, db: Session = Depends(get_db)):
    if not db.get(BrickSet, set_num):
        raise HTTPException(404, "Set not found")
    row = db.get(SetRetirement, set_num) or SetRetirement(set_num=set_num)
    row.retiring_on, row.note = body.retiring_on, (body.note or None)
    db.add(row)
    db.commit()
    return {"ok": True}


@app.delete("/api/sets/{set_num}/retirement")
def clear_retirement(set_num: str, db: Session = Depends(get_db)):
    db.query(SetRetirement).filter_by(set_num=set_num).delete()
    db.commit()
    return {"ok": True}


@app.post("/api/feeds/refresh")
def refresh_feeds(db: Session = Depends(get_db)):
    if not feeds.feeds():
        raise HTTPException(400, "No deal feeds configured (BRICKS_DEAL_FEEDS)")
    return feeds.refresh(db)


@app.post("/api/sets/{set_num}/extra")
def refresh_set_extra(set_num: str, db: Session = Depends(get_db)):
    """Fetch Brickset and/or BrickEconomy data for one set, for whichever keys are configured."""
    if not db.get(BrickSet, set_num):
        raise HTTPException(404, "Set not found")
    if not (brickset.configured() or brickeconomy.configured()):
        raise HTTPException(400, "Add a Brickset or BrickEconomy API key in Settings first")
    done, errors = [], []
    if brickset.configured():
        try:
            n = brickset.refresh(db, [set_num])
            (done if n else errors).append("Brickset" if n else "Brickset does not know this set")
        except brickset.BricksetError as e:
            errors.append(f"Brickset: {e}")
    if brickeconomy.configured():
        try:
            brickeconomy.refresh_one(db, set_num)
            done.append("BrickEconomy")
        except brickeconomy.EconomyError as e:
            errors.append(f"BrickEconomy: {e}")
    return {"done": done, "errors": errors}


@app.post("/api/extra/refresh-owned")
def refresh_owned_extra(db: Session = Depends(get_db)):
    """Brickset data for every set you own, 20 sets per request."""
    nums = [n for (n,) in db.query(CollectionItem.item_id).filter_by(kind="set").distinct()]
    if not nums:
        raise HTTPException(400, "You don't own any sets yet")
    try:
        return {"updated": brickset.refresh(db, nums), "sets": len(nums)}
    except brickset.BricksetError as e:
        raise HTTPException(400, str(e))


@app.get("/api/export.csv")
def export_csv(db: Session = Depends(get_db)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["kind", "id", "name", "condition", "quantity", "purchase_price", "market_price", "purchase_date",
                "store", "box_condition", "status", "notes"])
    for c in db.query(CollectionItem):
        e = enrich(db, c)
        w.writerow([e["kind"], e["item_id"], e["name"], e["condition"], e["quantity"],
                    e["purchase_price"], e["price"], e["purchase_date"] or "", e["store"] or "",
                    e["box_condition"] or "", e["status"] or "", e["notes"] or ""])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=bricks-collection.csv"})
