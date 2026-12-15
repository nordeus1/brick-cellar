"""Deal feeds (Reddit, Pepper.pl, anything RSS/Atom). Posts are stored, matched to catalog sets by number
in the title, and shown on the Deals page. Feeds are configured with BRICKS_DEAL_FEEDS."""
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
from defusedxml import ElementTree as ET
from sqlalchemy import func

from . import alerts, config
from .models import BrickSet, DealItem
from .meta import set_meta

log = logging.getLogger("feeds")
KEEP = 300
PRICE = re.compile(r"(\d{1,5}(?:[.,]\d{1,2})?)\s?(zł|zl|PLN|€|EUR|\$|USD|£|GBP)|(€|\$|£)\s?(\d{1,5}(?:[.,]\d{1,2})?)", re.I)


def feeds() -> list[tuple[str, str]]:
    out = []
    for part in config.DEAL_FEEDS.split(";"):
        name, _, url = part.partition("|")
        if name.strip() and url.strip().startswith("http"):
            out.append((name.strip(), url.strip()))
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _when(text: str | None):
    if not text:
        return None
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def parse(xml: bytes) -> list[dict]:
    """RSS 2.0 or Atom -> [{guid, title, url, published}]."""
    root = ET.fromstring(xml)
    out = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        f = {}
        for c in el:
            t = _local(c.tag)
            if t == "link":
                f["url"] = c.get("href") or (c.text or "").strip()
            elif t in ("title", "guid", "id", "pubDate", "published", "updated"):
                f.setdefault(t, (c.text or "").strip())
        url = f.get("url") or ""
        if f.get("title") and url.startswith("http"):
            out.append({"guid": f.get("guid") or f.get("id") or url, "title": f["title"], "url": url,
                        "published": _when(f.get("pubDate") or f.get("published") or f.get("updated"))})
    return out


def match_set(db, title: str) -> str | None:
    for n in re.findall(r"(?<!\d)(\d{4,6})(?!\d)", title):
        if db.get(BrickSet, f"{n}-1"):
            return f"{n}-1"
    return None


def price_text(title: str) -> str | None:
    m = PRICE.search(title)
    return m.group(0).strip() if m else None


def fetch_feed(url: str) -> list[dict]:
    r = requests.get(url, timeout=20, headers={"User-Agent": f"BrickCellar/{config.VERSION} (self-hosted collection tracker)",
                                               "Accept": "application/rss+xml, application/atom+xml, text/xml"})
    r.raise_for_status()
    return parse(r.content)


def refresh(db) -> dict:
    """Fetch every configured feed. Returns {"new": n, "errors": {feed: message}}."""
    new, errors = 0, {}
    for name, url in feeds():
        try:
            posts = fetch_feed(url)
        except Exception as e:  # noqa: BLE001
            errors[name] = f"{type(e).__name__}: {e}"[:200]
            continue
        for p in posts:
            if db.query(DealItem.id).filter_by(guid=p["guid"]).first():
                continue
            db.add(DealItem(source=name, guid=p["guid"][:500], title=p["title"][:300], url=p["url"][:1000],
                            published=p["published"], set_num=match_set(db, p["title"]), price_text=price_text(p["title"])))
            new += 1
    db.commit()
    old = db.query(DealItem.id).order_by(DealItem.published.desc().nulls_last(), DealItem.id.desc()).offset(KEEP).all()
    if old:
        db.query(DealItem).filter(DealItem.id.in_([i for (i,) in old])).delete(synchronize_session=False)
        db.commit()
    set_meta(db, "last_feed_refresh", datetime.utcnow().isoformat(timespec="seconds"))
    configured = len(feeds())
    if configured and len(errors) == configured:
        alerts.job_failed("deal_feeds", "; ".join(f"{k}: {v}" for k, v in errors.items()), db)
    elif configured:
        alerts.job_ok("deal_feeds", db)
    return {"new": new, "errors": errors}
