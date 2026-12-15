"""Connectivity checks for every external service, with the raw answer, so a failing integration
can be diagnosed from the UI (Settings > Diagnostics)."""
import json
import time

import requests

from . import brickeconomy, brickset, config, feeds, fx, prices, secrets_store, updates

SAMPLE_SET = "75192-1"
UA = {"User-Agent": f"BrickCellar/{config.VERSION}"}


def _run(name: str, fn) -> dict:
    t = time.time()
    try:
        ok, detail = fn()
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"{type(e).__name__}: {e}"
    return {"name": name, "ok": ok, "detail": str(detail)[:600], "ms": int((time.time() - t) * 1000)}


def _catalog():
    r = requests.get(f"{config.REBRICKABLE_CDN}/themes.csv.gz", timeout=30, headers=UA, stream=True)
    r.close()
    return r.ok, f"HTTP {r.status_code} · {r.headers.get('Content-Length', '?')} bytes · {r.url}"


def _rebrickable_key():
    key = secrets_store.get("REBRICKABLE_API_KEY")
    if not key:
        return None, "no REBRICKABLE_API_KEY set (optional, only needed for alternate builds)"
    r = requests.get(f"https://rebrickable.com/api/v3/lego/sets/{SAMPLE_SET}/", timeout=20,
                     headers={**UA, "Authorization": f"key {key}"})
    return r.ok, f"HTTP {r.status_code} · {r.text[:150]}"


def _bricklink():
    p = next(x for x in prices.PROVIDERS if x.name == "bricklink")
    if not p.configured():
        return None, "BrickLink keys are not set (optional)"
    res = p.fetch("set", SAMPLE_SET, "new")
    return bool(res), f"{SAMPLE_SET}: {res}" if res else f"{SAMPLE_SET}: no price returned (check the 4 keys and the IP allow-list at BrickLink)"


def _promoklocki():
    p = next(x for x in prices.PROVIDERS if x.name == "promoklocki")
    r = requests.get(p.url.format(75192), timeout=15, headers={**UA, "Accept": "application/json"})
    try:
        parsed = p.parse(r.json())
    except ValueError:
        parsed = p.parse(r.text)
    ok = r.ok and bool(parsed)
    return ok, f"HTTP {r.status_code} · parsed price: {parsed} · raw: {r.text[:300]}"


def _nbp():
    rates = fx._fetch()
    return True, f"{len(rates) - 1} currencies, table of {rates.get('_date')}, EUR={rates.get('EUR')}"


def _brickset():
    if not brickset.configured():
        return None, "no BRICKSET_API_KEY set (optional)"
    return True, brickset.check_key()


def _brickeconomy():
    if not brickeconomy.configured():
        return None, "no BRICKECONOMY_API_KEY set (optional, Premium account)"
    status, text = brickeconomy.fetch_raw(SAMPLE_SET)
    return status == 200, f"HTTP {status} · parsed: {brickeconomy.parse(json.loads(text)) if status == 200 else '-'} · raw: {text[:300]}"


def _feeds():
    if not feeds.feeds():
        return None, "no feeds configured (BRICKS_DEAL_FEEDS)"
    res, ok = [], True
    for name, url in feeds.feeds():
        try:
            res.append(f"{name}: {len(feeds.fetch_feed(url))} posts")
        except Exception as e:  # noqa: BLE001
            ok = False
            res.append(f"{name}: {type(e).__name__}: {str(e)[:100]} ({url})")
    return ok, " | ".join(res)


def _github():
    d = updates.check(force=True)
    if d["error"]:
        return False, d["error"]
    return True, f"latest release {d['latest']} (running {d['current']})"


def run_all() -> list[dict]:
    return [_run("Rebrickable catalog dumps", _catalog), _run("Rebrickable API key", _rebrickable_key),
            _run("BrickLink prices", _bricklink), _run("promoklocki.pl", _promoklocki),
            _run("Brickset API key", _brickset),
            _run("BrickEconomy API", _brickeconomy), _run("Deal feeds", _feeds), _run("NBP exchange rates", _nbp), _run("GitHub releases", _github)]
