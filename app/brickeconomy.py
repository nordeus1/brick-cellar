"""BrickEconomy API (needs a key, which BrickEconomy ties to a Premium account).
The response format is not published, so the parser looks for fields by name and the raw answer is kept
(shown on the set page and in Diagnostics) so it can be adjusted after the first real call."""
import json
import logging
from datetime import datetime

import requests

from . import config, secrets_store
from .models import SetExtra

log = logging.getLogger("brickeconomy")
URL = "https://www.brickeconomy.com/api/v1/set/{}"


class EconomyError(Exception):
    pass


def configured() -> bool:
    return bool(secrets_store.get("BRICKECONOMY_API_KEY"))


def _find(obj, needles, want_text=False):
    """First scalar whose key contains one of `needles` (searched depth first, in `needles` priority order)."""
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                yield str(k).lower(), v
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
    items = list(walk(obj))
    for n in needles:
        for k, v in items:
            if n in k and not isinstance(v, (dict, list)) and v not in (None, ""):
                if want_text:
                    return str(v)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return float(v)
                try:
                    return float(str(v).replace(",", "").lstrip("$€£").strip())
                except ValueError:
                    continue
    return None


def parse(data) -> dict:
    return {"eco_value": _find(data, ("current_value", "market_value", "value_new", "value")),
            "eco_retail": _find(data, ("retail_price", "retail")),
            "eco_growth": _find(data, ("growth", "appreciation")),
            "eco_retired": _find(data, ("retirement_date", "retired", "retire"), want_text=True)}


def fetch_raw(set_num: str) -> tuple[int, str]:
    key = secrets_store.get("BRICKECONOMY_API_KEY")
    if not key:
        raise EconomyError("BrickEconomy API key is not set (Settings > API keys)")
    try:
        r = requests.get(URL.format(set_num.split("-")[0]), timeout=30, headers={
            "x-apikey": key, "Accept": "application/json", "User-Agent": f"BrickCellar/{config.VERSION}"})
    except requests.RequestException as e:
        raise EconomyError(f"{type(e).__name__} while contacting BrickEconomy") from None
    return r.status_code, r.text


def refresh_one(db, set_num: str) -> dict:
    status, text = fetch_raw(set_num)
    if status in (401, 403):
        raise EconomyError("BrickEconomy rejected the key (is it a Premium key?)")
    if status == 429:
        raise EconomyError("BrickEconomy rate limit reached, try again later")
    if status != 200:
        raise EconomyError(f"BrickEconomy answered HTTP {status}")
    try:
        data = json.loads(text)
    except ValueError:
        raise EconomyError("BrickEconomy answer was not JSON") from None
    vals = parse(data)
    row = db.get(SetExtra, set_num) or SetExtra(set_num=set_num)
    for k, v in vals.items():
        setattr(row, k, v)
    row.eco_raw, row.economy_at = text[:1500], datetime.utcnow()
    db.add(row)
    db.commit()
    return vals
