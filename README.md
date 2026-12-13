# Bricks Vault

Self-hosted tracker for your brick collection: a searchable catalog of sets and minifigures (Rebrickable data), your own inventory with condition, quantity and purchase price, and market prices from pluggable providers. Runs as a single small service with an SQLite file, designed for a Proxmox LXC container.

- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2, Alembic migrations, SQLite (WAL)
- **UI:** server-rendered pages with a little vanilla JS, light/dark theme, no Node and no build step
- **Runtime:** uvicorn under systemd in a Debian 12 LXC
- **No authentication:** keep it on your LAN or behind a reverse proxy that adds auth

## Features
- Catalog of sets, themes and minifigures, including which minifigures are in which set (synced from Rebrickable's public CSV dumps, no API key needed)
- Add sets and minifigures with one click (new or used), adjust quantity, record what you paid
- Market prices from BrickLink (6-month sold average), plus manual prices that always win
- Dashboard with owned counts, estimated value and total spent; CSV export
- Updates with a single script, automatic database backup and rollback

## Install on Proxmox (recommended)
Run on the **Proxmox host** as root. It creates an unprivileged Debian 12 container and installs everything in it:

```bash
git clone https://github.com/nordeus1/bricks-vault.git
cd bricks-vault
REPO=nordeus1/bricks-vault bash scripts/proxmox-lxc.sh
```

Answer `n` to "Is the GitHub repo private?". When it finishes it prints the URL, `http://<container-ip>:8080`. The catalog (themes, sets, minifigs) downloads in the background on first start and takes a few minutes. Progress is shown on the dashboard and in Settings.

Optional environment variables for the script: `CTID`, `HOSTNAME_CT`, `STORAGE` (default `local-lvm`), `TEMPLATE_STORAGE`, `BRIDGE` (`vmbr0`), `DISK_GB` (8), `RAM_MB` (1024), `CORES` (2), `NET_IP` (`dhcp`, or e.g. `192.168.1.50/24,gw=192.168.1.1`).

### Install in an existing Debian/Ubuntu container or VM
As root inside it:

```bash
git clone https://github.com/nordeus1/bricks-vault.git && cd bricks-vault
REPO=nordeus1/bricks-vault ./scripts/install.sh      # latest GitHub release
# or: ./scripts/install.sh --local                   # from this checkout
```

Locations: code `/opt/bricks-vault`, data `/var/lib/bricks-vault` (database `bricks.db`, backups in `backups/`), config `/etc/bricks-vault.env`, service `bricks-vault`.

## Manage

| Task | Command (inside the container) |
|---|---|
| Status | `systemctl status bricks-vault` |
| Logs | `journalctl -u bricks-vault -f` |
| Restart | `systemctl restart bricks-vault` |
| Edit configuration | edit `/etc/bricks-vault.env`, then restart |
| Re-sync the catalog | Settings → "Sync now" |
| Refresh prices | My collection → "Refresh prices" |
| Backup | copy `/var/lib/bricks-vault/bricks.db` (or use the automatic ones, see Update) |

### Configuration (`/etc/bricks-vault.env`)
| Variable | Meaning |
|---|---|
| `BRICKS_CURRENCY` | Price currency, default `EUR` |
| `REBRICKABLE_API_KEY` | Optional. Used to map Rebrickable minifigure ids to BrickLink ids for prices |
| `BRICKLINK_CONSUMER_KEY`, `BRICKLINK_CONSUMER_SECRET`, `BRICKLINK_TOKEN`, `BRICKLINK_TOKEN_SECRET` | Optional. Create them in your BrickLink account (API consumer) to enable prices |
| `BRICKS_DATA_DIR`, `BRICKS_DB_URL`, `BRICKS_SYNC_ON_START` | Advanced: data directory, database URL, auto-download of the catalog when empty |

## Update
Inside the container:

```bash
/opt/bricks-vault/scripts/update.sh            # latest release
/opt/bricks-vault/scripts/update.sh --deps     # also upgrade Python dependencies within requirements.txt
/opt/bricks-vault/scripts/update.sh --system   # also apt-upgrade the OS (Python, SQLite, ...)
/opt/bricks-vault/scripts/update.sh --all      # both
/opt/bricks-vault/scripts/update.sh --rollback # restore previous code and the latest DB backup
```

Each run backs up the database (last 7 kept), installs the newest release after verifying its checksum, applies database migrations on start, restarts the service and checks `/api/health`. A `pip freeze` is saved after every update.

## Releases and versions
Releases are automatic: merging a change to `VERSION` on `main` runs `.github/workflows/release.yml`, which tests the code and lets GitHub create tag `vX.Y.Z` and a Release with a tarball and sha256. To ship a change, bump `VERSION` (`0.1.3`, `0.1.4`, ...) in its pull request. Dependabot keeps GitHub Actions (pinned to commit SHAs) and Python dependencies current, with weekly grouped PRs.

Schema changes are Alembic scripts in `migrations/`, applied automatically at start. Create one after editing `app/models.py` with `alembic revision --autogenerate -m "message"`.

## Data sources
- **Catalog:** Rebrickable public CSV dumps. A plug-in point for other sources is `app/sync.py`.
- **Prices:** BrickLink price guide. Add another provider by subclassing `PriceProvider` in `app/prices.py`; manual prices always take precedence.

## Development
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pytest -q
.venv/bin/uvicorn app.main:app --reload     # http://127.0.0.1:8000, data in ./data
```
CI runs the tests and a bash syntax check on every pull request. Use squash merges.

## Private fork
If you keep your own copy private, `scripts/proxmox-lxc.sh` and `scripts/install.sh` also support a read-only token (stored root-only in `/etc/bricks-vault.token`, asked for with hidden input) or `REPO_URL=git@github.com:<you>/<repo>.git`, which generates a read-only SSH deploy key inside the container.

## Troubleshooting
- **Empty catalog:** open Settings and check the sync status or error; the container needs outbound HTTPS to `cdn.rebrickable.com`.
- **No prices:** the BrickLink keys are not set (Settings shows what is configured). Minifigure prices also need `REBRICKABLE_API_KEY`.
- **Update did not come up healthy:** `journalctl -u bricks-vault -e`, then `update.sh --rollback`.

This is an unofficial fan project. It is not affiliated with or endorsed by any brick manufacturer, Rebrickable or BrickLink.
