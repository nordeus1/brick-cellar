# Lego Tracker

Self-hosted LEGO collection tracker: searchable set and minifigure catalog (Rebrickable data), your inventory with condition, quantity and purchase price, and market prices from pluggable providers.

## Stack
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2, SQLite (WAL, single file, easy backups)
- **UI:** server-rendered Jinja templates + small vanilla JS, light/dark theme, no build step, no Node
- **Run:** uvicorn under systemd inside a Debian 12 LXC

## Install on Proxmox (release tarball, recommended)
Tagging `vX.Y.Z` (must match `VERSION`) runs `.github/workflows/release.yml`: tests, then a tarball and sha256 are attached to a GitHub Release. The container downloads and verifies the latest release; no git or SSH key is needed in it.

    REPO=nordeus1/lego-tracker bash scripts/proxmox-lxc.sh

A public repo needs nothing else. For a **private** repo a read-only fine-grained token (this repo, Contents: read) is needed to download release assets. The script asks for it with hidden input and stores it root-only in `/etc/lego-tracker.token` (0600). It is never put on a command line or in the environment. `update.sh` checks the latest release, verifies the checksum, swaps the code (keeping the previous copy for `--rollback`) and restarts.

## Alternative: git clone
On the Proxmox host (creates the LXC and installs everything):
```bash
REPO_URL=git@github.com:nordeus1/lego-tracker.git bash scripts/proxmox-lxc.sh
```
For a private repo use the SSH URL: the script generates an ed25519 key inside the container, prints the public key, and waits while you add it as a **read-only deploy key** (repo → Settings → Deploy keys). The private key never leaves the container and no token is stored. `update.sh` reuses it. For a public repo use the https URL.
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
