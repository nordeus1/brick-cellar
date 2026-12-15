"""Brickset API v3: barcode, rating, instruction count, release and exit dates, retail price.
Needs a free API key (BRICKSET_API_KEY). The key is sent in a POST body, never in a URL or a log line."""
import json
import logging
from datetime import date, datetime

import requests

from . import config, secrets_store
from .models import SetExtra, SetRetirement

log = logging.getLogger("brickset")
URL = "https://brickset.com/api/v3.asmx/{}"
CHUNK = 20
LEGOCOM_ORDER = ("DE", "UK", "US", "CA")      # Brickset has no PL price; DE (EUR) is the closest


class BricksetError(Exception):
    pass


def configured() -> bool:
    return bool(secrets_store.get("BRICKSET_API_KEY"))


def _call(method: str, **params) -> dict:
    key = secrets_store.get("BRICKSET_API_KEY")
    if not key:
        raise BricksetError("Brickset API key is not set (Settings > API keys)")
    try:
        r = requests.post(URL.format(method), data={"apiKey": key, "userHash": "", **params}, timeout=30,
                          headers={"User-Agent": f"BrickCellar/{config.VERSION}", "Accept": "application/json"})
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise BricksetError(f"{type(e).__name__} while contacting Brickset") from None
    if data.get("status") != "success":
        raise BricksetError(str(data.get("message") or "Brickset refused the request")[:200])
    return data


def check_key() -> str:
    _call("checkKey")
    return "key accepted"


def _day(v) -> date | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).date() if v else None
    except ValueError:
        return None


def parse_set(d: dict) -> dict:
    """Brickset set object -> SetExtra column values."""
    retail, cur, first = None, None, None
    com = d.get("LEGOCom") or {}
    for region, code in (("DE", "EUR"), ("UK", "GBP"), ("US", "USD"), ("CA", "CAD")):
        c = com.get(region) or {}
        if c.get("retailPrice"):
            retail, cur = float(c["retailPrice"]), code
            first = _day(c.get("dateFirstAvailable"))
            break
    return {"ean": (d.get("barcode") or {}).get("EAN") or None, "rating": d.get("rating") or None,
            "instructions": d.get("instructionsCount"), "first_date": first, "exit_date": _day(d.get("exitDate")),
            "retail_price": retail, "retail_currency": cur}


def fetch(set_nums: list[str]) -> dict[str, dict]:
    """{set_num: parsed values} for the sets Brickset knows."""
    out = {}
    for i in range(0, len(set_nums), CHUNK):
        chunk = set_nums[i:i + CHUNK]
        data = _call("getSets", params=json.dumps({"setNumber": ",".join(chunk), "pageSize": CHUNK}))
        for d in data.get("sets") or []:
            out[f"{d.get('number')}-{d.get('numberVariant', 1)}"] = parse_set(d)
    return out


def store(db, values: dict[str, dict]) -> int:
    """Save fetched values; an exit date fills the retirement tracker unless you entered a date yourself."""
    for sn, v in values.items():
        row = db.get(SetExtra, sn) or SetExtra(set_num=sn)
        for k, val in v.items():
            setattr(row, k, val)
        row.brickset_at = datetime.utcnow()
        db.add(row)
        ret = db.get(SetRetirement, sn)
        if v.get("exit_date") and (ret is None or (ret.note or "").startswith("Brickset")):
            ret = ret or SetRetirement(set_num=sn)
            ret.retiring_on, ret.note = v["exit_date"], "Brickset exit date"
            db.add(ret)
    db.commit()
    return len(values)


def refresh(db, set_nums: list[str]) -> int:
    return store(db, fetch(set_nums))
