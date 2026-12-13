# Lego Tracker

Self-hosted LEGO collection tracker: searchable set and minifigure catalog (Rebrickable data), your inventory with condition, quantity and purchase price, and market prices from pluggable providers.

## Stack
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2, SQLite (WAL, single file, easy backups)
- **UI:** server-rendered Jinja templates + small vanilla JS, light/dark theme, no build step, no Node
- **Run:** uvicorn under systemd inside a Debian 12 LXC

## Install on Proxmox
On the Proxmox host (creates the LXC and installs everything):
```bash
REPO_URL=https://github.com/nordeus1/lego-tracker.git bash scripts/proxmox-lxc.sh
```
Or inside any existing Debian/Ubuntu container: `REPO_URL=... scripts/install.sh` (or `scripts/install.sh --local` from a checkout).
Open `http://<container-ip>:8080`. The catalog (themes, sets, minifigs, set contents) downloads automatically on first start.

## Update
Inside the container: `/opt/lego-tracker/scripts/update.sh`
- default: DB backup → `git pull` → install pinned deps → restart → health check
- `--deps` upgrade Python deps to newest allowed by `requirements.txt` · `--system` apt upgrade · `--all` both · `--rollback` restore previous code + DB
Versions: app = `VERSION`, deps = `requirements.txt` ranges (a `pip freeze` is saved after each update), runtime/DB = OS packages via `--system`.

## Configuration
`/etc/lego-tracker.env` then `systemctl restart lego-tracker`:
`LEGO_CURRENCY`, `REBRICKABLE_API_KEY` (optional), `BRICKLINK_CONSUMER_KEY/SECRET`, `BRICKLINK_TOKEN/TOKEN_SECRET` (for prices).

## Data sources
- Catalog: Rebrickable public CSV dumps (no key needed). Re-sync from Settings.
- Prices: BrickLink price guide (6-month sold average, new/used). Manual prices always override. Add a provider by subclassing `PriceProvider` in `app/prices.py`.

## Dev
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pytest -q tests
.venv/bin/uvicorn app.main:app --reload
```
Note: there is no authentication; keep it on your LAN or behind a reverse proxy with auth.
