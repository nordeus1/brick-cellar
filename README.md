# BrickCellar

Self-hosted tracker for your brick collection: a searchable catalog of sets and minifigures (Rebrickable data), your own inventory with condition, quantity and purchase price, and market prices from pluggable providers. Runs as a single small service with an SQLite file, designed for a Proxmox LXC container.

- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2, Alembic migrations, SQLite (WAL)
- **UI:** server-rendered pages with a little vanilla JS, light/dark theme, no Node and no build step
- **Runtime:** uvicorn under systemd in a Debian 12 LXC
- **Login:** one password (`BRICKS_PASSWORD`, generated at install). Use HTTPS or a trusted LAN; it is a single-user app

## Features
- Catalog of sets, themes and minifigures, including which minifigures are in which set (synced from Rebrickable's public CSV dumps, no API key needed)
- Add sets and minifigures with one click (new or used), adjust quantity, record what you paid; edit details per item (purchase date, store, box condition, built/sealed status, notes)
- Search and filter by name or number, theme, year range, owned or not; sort by year, name, parts or price
- "Missing minifigs": the minifigures of sets you own that you haven't added yet, with one-click add
- Market prices from BrickLink (6-month sold average), plus manual prices that always win
- Price history: one point per item and source per day, charts on item pages, a collection value chart and biggest 30-day movers on the dashboard (daily background refresh and snapshot)
- **Deals**: a separate list (`/deals`) of the best current price in Polish shops with the lowest current price per set from promoklocki.pl. Owned sets are checked daily, any other set can be added to the list. These are offers, so they never count towards your collection value
- Set cards in the list show the market price and the cached promoklocki price; "Fetch Polish shop prices for this page" fills in the rest (one request per second)
- Bulk add: "Add all minifigures of this set" on a set page, and "Add all minifigures of <series>" on the Sets list when a theme is selected (sub-themes included, minifigures you already own are skipped, with a confirmation)
- Rebrickable links on set and minifigure pages, and alternate builds (MOCs): with `REBRICKABLE_API_KEY` set, the set page lists MOCs that can be built only from that set's parts (cached for a week)
- Minifigures by series: filter and sort the list by series, a "By series" overview with collected/missing counts and a per-series page (collected vs missing, add all missing)
- Light, dark or automatic theme (menu bar), remembered per browser
- Display currency switch in the top bar (starts at PLN, remembered per browser; PLN, EUR, USD, GBP, CHF, CZK) using the official National Bank of Poland (NBP) mid rates, cached for 12 hours
- Dashboard with owned counts, estimated value and total spent; CSV export
- Updates with a single script, automatic database backup and rollback
- Daily automatic backups (last 7 kept) plus a one-click backup download; the catalog re-syncs itself weekly
- Installable as a phone app (PWA): open it in the phone browser and choose "Add to Home screen"

## Install on Proxmox (recommended)
Run on the **Proxmox host** as root. It creates an unprivileged Debian 12 container and installs everything in it:

```bash
git clone https://github.com/nordeus1/brick-cellar.git
cd brick-cellar
REPO=nordeus1/brick-cellar bash scripts/proxmox-lxc.sh
```

Answer `n` to "Is the GitHub repo private?". When it finishes it prints the URL, `http://<container-ip>:8080`. The catalog (themes, sets, minifigs) downloads in the background on first start and takes a few minutes. Progress is shown on the dashboard and in Settings.

Optional environment variables for the script: `CTID`, `HOSTNAME_CT`, `STORAGE` (default `local-lvm`), `TEMPLATE_STORAGE`, `BRIDGE` (`vmbr0`), `DISK_GB` (8), `RAM_MB` (1024), `CORES` (2), `NET_IP` (`dhcp`, or e.g. `192.168.1.50/24,gw=192.168.1.1`).

### Install in an existing Debian/Ubuntu container or VM
As root inside it:

```bash
git clone https://github.com/nordeus1/brick-cellar.git && cd brick-cellar
REPO=nordeus1/brick-cellar ./scripts/install.sh      # latest GitHub release
# or: ./scripts/install.sh --local                   # from this checkout
```

Locations: code `/opt/brick-cellar`, data `/var/lib/brick-cellar` (database `bricks.db`, backups in `backups/`), config `/etc/brick-cellar.env`, service `brick-cellar`.

## Manage

| Task | Command (inside the container) |
|---|---|
| Status | `systemctl status brick-cellar` |
| Logs | `journalctl -u brick-cellar -f` |
| Restart | `systemctl restart brick-cellar` |
| Edit configuration | edit `/etc/brick-cellar.env`, then restart |
| Re-sync the catalog | Settings → "Sync now" |
| Refresh prices | My collection → "Refresh prices" |
| Backup | Settings → "Download backup"; automatic ones are in `/var/lib/brick-cellar/backups/` |
| Forgot the password | `grep BRICKS_PASSWORD /etc/brick-cellar.env` |

### Configuration (`/etc/brick-cellar.env`)
| Variable | Meaning |
|---|---|
| `BRICKS_PASSWORD` | Login password. Generated by the installer (and added by `update.sh` on older installs). Empty = no login |
| `BRICKS_SECRET_KEY` | Signs the login cookie; generated. Changing it signs everyone out |
| `BRICKS_DISPLAY_CURRENCY` | Currency every browser starts with, default `PLN`; each browser remembers its own choice from the top bar |
| `BRICKS_CURRENCY` | Price currency, default `PLN` |
| `BRICKS_AUTO_PRICES` | `1` (default) refreshes prices of your collection and the Deals list once a day |
| `BRICKS_AUTO_SYNC_DAYS`, `BRICKS_AUTO_BACKUP`, `BRICKS_BACKUP_KEEP`, `BRICKS_SCHEDULER` | Background jobs: catalog sync interval in days (0 = off), daily backup on/off, backups kept (7), master switch |
| `BRICKS_ALERT_URL`, `BRICKS_ALERT_FORMAT` | Optional failure alerts (failed sync, backup, price refresh, Deals; sets about to retire). URL of an [ntfy](https://ntfy.sh) topic or any webhook; format `text` (default) or `json` (`{"title","message"}`) |
| `BRICKS_METRICS_TOKEN` | Bearer token for `/metrics` (Prometheus) when login is on; `/api/health` is always open and returns 503 if the database is unreachable |
| `BRICKS_UPDATE_REPO` | Repository checked for a newer release (default `nordeus1/brick-cellar`, empty disables the check and the nav badge) |
| `BRICKS_TZ` | Time zone for displayed times, default `Europe/Warsaw` (times are stored in UTC) |
| `BRICKSET_API_KEY`, `BRICKECONOMY_API_KEY` | Optional (or save them in Settings). Brickset: barcode, rating, retail price, exit date. BrickEconomy (Premium): market value and growth |
| `BRICKS_DEAL_FEEDS`, `BRICKS_FEED_HOURS` | Deal feeds on the Deals page: `name|url;name|url` (RSS or Atom; default Reddit r/LegoDeals and a Pepper.pl LEGO feed) and how often to fetch them (hours, default 3, 0 = off). Check feeds with Settings > Diagnostics |
| `BRICKS_MASTER_KEY` | Generated by the installer/updater. Encrypts API keys saved in Settings. Back up `/etc/brick-cellar.env`: without this key saved keys cannot be read (re-enter them) |
| `REBRICKABLE_API_KEY` | Optional. Used to map Rebrickable minifigure ids to BrickLink ids for prices |
| `BRICKLINK_CONSUMER_KEY`, `BRICKLINK_CONSUMER_SECRET`, `BRICKLINK_TOKEN`, `BRICKLINK_TOKEN_SECRET` | Optional. Create them in your BrickLink account (API consumer) to enable prices |
| `BRICKS_DATA_DIR`, `BRICKS_DB_URL`, `BRICKS_SYNC_ON_START` | Advanced: data directory, database URL, auto-download of the catalog when empty |

### API keys

Settings has step-by-step instructions for getting a Rebrickable key and the four BrickLink values.

Enter Rebrickable and BrickLink keys in **Settings → API keys**. They are stored encrypted in the database (AES-256-GCM; key derived with scrypt from `BRICKS_MASTER_KEY` plus a random salt per value), are never shown again, and do not appear in the database file or in downloaded backups. A key saved in the UI overrides the same variable in `/etc/brick-cellar.env`, so after saving you can delete it from that file. This protects against leaked backups and database copies, not against someone with root access to the container (the master key lives in the env file, readable by root and the service). Turn on the login password before storing keys.

## Update
Inside the container:

```bash
/opt/brick-cellar/scripts/update.sh            # latest release
/opt/brick-cellar/scripts/update.sh --deps     # also upgrade Python dependencies within requirements.txt
/opt/brick-cellar/scripts/update.sh --system   # also apt-upgrade the OS (Python, SQLite, ...)
/opt/brick-cellar/scripts/update.sh --all      # both
/opt/brick-cellar/scripts/update.sh --rollback # restore previous code and the latest DB backup
```

Each run backs up the database (last 7 kept), installs the newest release after verifying its checksum, applies database migrations on start, restarts the service and checks `/api/health`. A `pip freeze` is saved after every update.

## Releases and versions
Releases are automatic: merging a change to `VERSION` on `main` runs `.github/workflows/release.yml`, which tests the code and lets GitHub create tag `vX.Y.Z` and a Release with a tarball and sha256. To ship a change, bump `VERSION` (`0.1.3`, `0.1.4`, ...) in its pull request. Dependabot keeps GitHub Actions (pinned to commit SHAs) and Python dependencies current, with weekly grouped PRs.

Schema changes are Alembic scripts in `migrations/`, applied automatically at start. Create one after editing `app/models.py` with `alembic revision --autogenerate -m "message"`.

## Data sources
- **Catalog:** Rebrickable public CSV dumps. A plug-in point for other sources is `app/sync.py`.
- **Deals:** `GET https://api.promoklocki.pl/price/<set number>` (lowest current price in Polish shops, PLN). The API has no published response schema or terms, so parsing is tolerant, requests are spaced at least a second apart and identify the app. **Exchange rates:** `api.nbp.pl` table A.
- **Prices:** BrickLink price guide. Add another provider by subclassing `PriceProvider` in `app/prices.py`; manual prices always take precedence.

## Development
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pytest -q
.venv/bin/uvicorn app.main:app --reload     # http://127.0.0.1:8000, data in ./data
```
CI runs the tests and a bash syntax check on every pull request. Use squash merges.

## Private fork
If you keep your own copy private, `scripts/proxmox-lxc.sh` and `scripts/install.sh` also support a read-only token (stored root-only in `/etc/brick-cellar.token`, asked for with hidden input) or `REPO_URL=git@github.com:<you>/<repo>.git`, which generates a read-only SSH deploy key inside the container.

## Troubleshooting
- **Empty catalog:** open Settings and check the sync status or error; the container needs outbound HTTPS to `cdn.rebrickable.com`.
- **Deals list empty or "no price":** the promoklocki.pl API does not know that set, or it answered in a format the parser does not understand; check the service log (`journalctl -u brick-cellar`).
- **Prices show in the original currency:** NBP rates are unreachable; the container needs HTTPS access to `api.nbp.pl`.
- **No prices:** the BrickLink keys are not set (Settings shows what is configured). Minifigure prices also need `REBRICKABLE_API_KEY`.
- **Update did not come up healthy:** `journalctl -u brick-cellar -e`, then `update.sh --rollback`.

This is an unofficial fan project. It is not affiliated with or endorsed by any brick manufacturer, Rebrickable or BrickLink.
