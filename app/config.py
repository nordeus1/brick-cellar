"""Configuration, read from environment (systemd EnvironmentFile=/etc/lego-tracker.env)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VERSION = (BASE_DIR.parent / "VERSION").read_text().strip() if (BASE_DIR.parent / "VERSION").exists() else "dev"

DATA_DIR = Path(os.getenv("LEGO_DATA_DIR", BASE_DIR.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_URL = os.getenv("LEGO_DB_URL", f"sqlite:///{DATA_DIR / 'lego.db'}")

CURRENCY = os.getenv("LEGO_CURRENCY", "EUR")
REBRICKABLE_API_KEY = os.getenv("REBRICKABLE_API_KEY", "")
REBRICKABLE_CDN = os.getenv("REBRICKABLE_CDN", "https://cdn.rebrickable.com/media/downloads")

BRICKLINK = {
    "consumer_key": os.getenv("BRICKLINK_CONSUMER_KEY", ""),
    "consumer_secret": os.getenv("BRICKLINK_CONSUMER_SECRET", ""),
    "token": os.getenv("BRICKLINK_TOKEN", ""),
    "token_secret": os.getenv("BRICKLINK_TOKEN_SECRET", ""),
}
SYNC_ON_START = os.getenv("LEGO_SYNC_ON_START", "1") == "1"
