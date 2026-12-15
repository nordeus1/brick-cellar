"""Configuration, read from environment (systemd EnvironmentFile=/etc/brick-cellar.env)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VERSION = (BASE_DIR.parent / "VERSION").read_text().strip() if (BASE_DIR.parent / "VERSION").exists() else "dev"

DATA_DIR = Path(os.getenv("BRICKS_DATA_DIR", BASE_DIR.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_URL = os.getenv("BRICKS_DB_URL", f"sqlite:///{DATA_DIR / 'bricks.db'}")

CURRENCY = os.getenv("BRICKS_CURRENCY", "PLN")   # base currency: purchase and manual prices are stored in it
DISPLAY_CURRENCY = os.getenv("BRICKS_DISPLAY_CURRENCY", "PLN")   # what a browser sees until it picks another
REBRICKABLE_API_KEY = os.getenv("REBRICKABLE_API_KEY", "")
REBRICKABLE_CDN = os.getenv("REBRICKABLE_CDN", "https://cdn.rebrickable.com/media/downloads")

BRICKLINK = {
    "consumer_key": os.getenv("BRICKLINK_CONSUMER_KEY", ""),
    "consumer_secret": os.getenv("BRICKLINK_CONSUMER_SECRET", ""),
    "token": os.getenv("BRICKLINK_TOKEN", ""),
    "token_secret": os.getenv("BRICKLINK_TOKEN_SECRET", ""),
}
MASTER_KEY = os.getenv("BRICKS_MASTER_KEY", "")   # encrypts API keys saved in the UI (see secrets_store.py)
SYNC_ON_START = os.getenv("BRICKS_SYNC_ON_START", "1") == "1"

# Login: set BRICKS_PASSWORD to require it. Empty = no login (LAN-only setups).
PASSWORD = os.getenv("BRICKS_PASSWORD", "")
SECRET_KEY = os.getenv("BRICKS_SECRET_KEY", "")   # signs the session cookie; derived from the password if empty
SESSION_DAYS = int(os.getenv("BRICKS_SESSION_DAYS", "30"))

# Background jobs (run inside the app process, checked every 30 minutes)
SCHEDULER = os.getenv("BRICKS_SCHEDULER", "1") == "1"
AUTO_SYNC_DAYS = int(os.getenv("BRICKS_AUTO_SYNC_DAYS", "7"))      # 0 = off
AUTO_BACKUP = os.getenv("BRICKS_AUTO_BACKUP", "1") == "1"
AUTO_PRICES = os.getenv("BRICKS_AUTO_PRICES", "1") == "1"
BACKUP_KEEP = int(os.getenv("BRICKS_BACKUP_KEEP", "7"))
BACKUP_DIR = DATA_DIR / "backups"

# Ops: failure alerts, metrics, update check
ALERT_URL = os.getenv("BRICKS_ALERT_URL", "")          # ntfy topic URL or any webhook; empty = no alerts
ALERT_FORMAT = os.getenv("BRICKS_ALERT_FORMAT", "text")   # "text" (ntfy style) or "json" ({"title","message"})
METRICS_TOKEN = os.getenv("BRICKS_METRICS_TOKEN", "")  # bearer token for /metrics (needed when login is on)
UPDATE_REPO = os.getenv("BRICKS_UPDATE_REPO", "nordeus1/brick-cellar")   # "" disables the update check
TIMEZONE = os.getenv("BRICKS_TZ", "Europe/Warsaw")      # zone used to display times (stored as UTC)

# Extra data sources (all optional)
BRICKSET_API_KEY = os.getenv("BRICKSET_API_KEY", "")
BRICKECONOMY_API_KEY = os.getenv("BRICKECONOMY_API_KEY", "")
# Deal feeds: "name|url;name|url". RSS or Atom. Reddit works out of the box; edit if a feed URL changes.
DEAL_FEEDS = os.getenv("BRICKS_DEAL_FEEDS", "Reddit r/LegoDeals|https://www.reddit.com/r/LegoDeals/new/.rss;"
                                            "Pepper.pl LEGO|https://www.pepper.pl/rss/tag/lego")
FEED_HOURS = float(os.getenv("BRICKS_FEED_HOURS", "3"))   # 0 = off
