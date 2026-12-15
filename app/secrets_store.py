"""API keys entered in the UI, stored encrypted in the database.

Each value is encrypted with AES-256-GCM. The key is derived with scrypt from the master key
(BRICKS_MASTER_KEY, kept in /etc/brick-cellar.env, not in the database) and a random per-secret salt;
the secret's name is bound in as authenticated data, so ciphertexts cannot be swapped between names.
Database files and backups therefore never contain a plain-text key. Values are never sent back to the browser.
Environment variables stay as a fallback; a value saved in the UI wins.
"""
import base64
import hashlib
import logging
import os
import threading
from datetime import datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config
from .db import SessionLocal
from .models import Secret

log = logging.getLogger("secrets")
LABELS = {
    "REBRICKABLE_API_KEY": "Rebrickable API key",
    "BRICKLINK_CONSUMER_KEY": "BrickLink consumer key",
    "BRICKLINK_CONSUMER_SECRET": "BrickLink consumer secret",
    "BRICKLINK_TOKEN": "BrickLink token value",
    "BRICKLINK_TOKEN_SECRET": "BrickLink token secret",
    "BRICKSET_API_KEY": "Brickset API key",
    "BRICKECONOMY_API_KEY": "BrickEconomy API key",
}
NAMES = list(LABELS)
BRICKLINK_NAMES = [n for n in NAMES if n.startswith("BRICKLINK_")]
_lock = threading.Lock()
_cache: dict[str, str | None] = {}
SCRYPT = dict(n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def available() -> bool:
    return len(config.MASTER_KEY) >= 16


def _derive(salt: bytes) -> bytes:
    return hashlib.scrypt(config.MASTER_KEY.encode(), salt=salt, **SCRYPT)


def encrypt(name: str, value: str) -> tuple[str, str]:
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = AESGCM(_derive(salt)).encrypt(nonce, value.encode(), name.encode())
    return base64.b64encode(salt).decode(), base64.b64encode(nonce + ct).decode()


def decrypt(name: str, salt_b64: str, blob_b64: str) -> str | None:
    try:
        salt, blob = base64.b64decode(salt_b64), base64.b64decode(blob_b64)
        return AESGCM(_derive(salt)).decrypt(blob[:12], blob[12:], name.encode()).decode()
    except (InvalidTag, ValueError):
        log.warning("cannot decrypt %s (master key changed?); falling back to the environment", name)
        return None


def _env(name: str) -> str:
    if name in ("REBRICKABLE_API_KEY", "BRICKSET_API_KEY", "BRICKECONOMY_API_KEY"):
        return getattr(config, name)
    return config.BRICKLINK.get(name.removeprefix("BRICKLINK_").lower(), "")


def get(name: str) -> str:
    """The key's value: UI value (decrypted, cached in memory), else the environment, else ''."""
    with _lock:
        if name not in _cache:
            val = None
            if available():
                with SessionLocal() as db:
                    row = db.get(Secret, name)
                    if row:
                        val = decrypt(name, row.salt, row.token)
            _cache[name] = val
        return _cache[name] or _env(name)


def status() -> list[dict]:
    with SessionLocal() as db:
        rows = {r.name: r for r in db.query(Secret)}
    out = []
    for n in NAMES:
        if n in rows:
            src, when = "ui", rows[n].updated_at
        elif _env(n):
            src, when = "env", None
        else:
            src, when = None, None
        out.append({"name": n, "label": LABELS[n], "source": src, "updated": when})
    return out


def set_value(name: str, value: str) -> None:
    if name not in LABELS:
        raise KeyError(name)
    if not available():
        raise RuntimeError("BRICKS_MASTER_KEY is not set")
    salt, token = encrypt(name, value)
    with SessionLocal() as db:
        row = db.get(Secret, name)
        if not row:
            row = Secret(name=name)
            db.add(row)
        row.salt, row.token, row.updated_at = salt, token, datetime.utcnow()
        db.commit()
    with _lock:
        _cache.pop(name, None)


def delete(name: str) -> None:
    with SessionLocal() as db:
        db.query(Secret).filter_by(name=name).delete()
        db.commit()
    with _lock:
        _cache.pop(name, None)


def reset_cache() -> None:
    with _lock:
        _cache.clear()
