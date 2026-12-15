"""'Is a newer release available?' via the GitHub releases API, cached for 6 hours."""
import re
import threading
import time

import requests

from . import config

TTL = 6 * 3600
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


def parse(v: str) -> tuple[int, ...] | None:
    m = re.match(r"^v?(\d+(?:\.\d+)*)", (v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def newer(latest: str, current: str) -> bool:
    a, b = parse(latest), parse(current)
    return bool(a and b and a > b)


def check(force: bool = False) -> dict:
    """{current, latest, available, url, error}; never raises."""
    out = {"current": config.VERSION, "latest": None, "available": False, "url": None, "error": None}
    if not config.UPDATE_REPO:
        out["error"] = "disabled (BRICKS_UPDATE_REPO is empty)"
        return out
    with _lock:
        if not force and _cache["data"] and time.time() - _cache["at"] < TTL:
            return dict(_cache["data"], current=config.VERSION,
                        available=newer(_cache["data"]["latest"] or "", config.VERSION))
        try:
            r = requests.get(f"https://api.github.com/repos/{config.UPDATE_REPO}/releases/latest", timeout=10,
                             headers={"Accept": "application/vnd.github+json", "User-Agent": f"BrickCellar/{config.VERSION}"})
            r.raise_for_status()
            d = r.json()
            out.update(latest=str(d.get("tag_name", "")).lstrip("v"), url=d.get("html_url"))
            out["available"] = newer(out["latest"], config.VERSION)
            _cache.update(at=time.time(), data=dict(out))
        except (requests.RequestException, ValueError) as e:
            out["error"] = f"{type(e).__name__}: {e}"[:200]
    return out
