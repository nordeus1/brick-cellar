"""Alternate builds (MOCs) for a set from the Rebrickable API: models that can be built only from the
parts of that set. Needs REBRICKABLE_API_KEY. Results are cached for a week in the meta table."""
import json
import logging
import time

import requests

from . import config, secrets_store
from .db import SessionLocal
from .meta import get_meta, set_meta

log = logging.getLogger("mocs")
TTL = 7 * 86400
API = "https://rebrickable.com/api/v3/lego/sets/{}/alternates/"


class MocError(Exception):
    pass


def _fetch(set_num: str, key: str) -> list[dict]:
    out, url, params = [], API.format(set_num), {"page_size": 50}
    for _ in range(4):                               # at most 200 MOCs
        r = requests.get(url, params=params, timeout=20, headers={
            "Authorization": f"key {key}", "User-Agent": f"BrickCellar/{config.VERSION}"})
        if r.status_code == 401:
            raise MocError("Rebrickable rejected the API key")
        if r.status_code == 404:
            return out
        if r.status_code == 429:
            raise MocError("Rebrickable rate limit, try again in a minute")
        if not r.ok:
            raise MocError(f"Rebrickable answered HTTP {r.status_code}")
        d = r.json()
        for m in d.get("results", []):
            out.append({"name": m.get("name"), "url": m.get("moc_url"), "img": m.get("moc_img_url"),
                        "parts": m.get("num_parts"), "year": m.get("year"),
                        "designer": m.get("designer_name"), "designer_url": m.get("designer_url")})
        if not d.get("next"):
            break
        url, params = d["next"], None
    return out


def alternates(set_num: str, refresh: bool = False) -> dict:
    api_key = secrets_store.get("REBRICKABLE_API_KEY")
    if not api_key:
        raise MocError("Add your Rebrickable API key in Settings (free key from your Rebrickable profile) to see MOCs")
    key = f"mocs:{set_num}"
    with SessionLocal() as db:
        saved = get_meta(db, key)
    if saved and not refresh:
        d = json.loads(saved)
        if time.time() - d["at"] < TTL:
            return d
    d = {"at": time.time(), "mocs": _fetch(set_num, api_key)}
    with SessionLocal() as db:
        set_meta(db, key, json.dumps(d))
    return d
