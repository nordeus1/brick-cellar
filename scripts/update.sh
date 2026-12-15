#!/usr/bin/env bash
# Update BrickCellar. Run as root inside the container.
#   update.sh            app code + pinned python deps (from the repo)
#   update.sh --deps     also upgrade Python deps to the newest versions allowed by requirements.txt
#   update.sh --system   also apt upgrade the OS (python, sqlite, ...)
#   update.sh --all      both
#   update.sh --rollback restore the previous code + DB backup
set -euo pipefail
APP_DIR=/opt/brick-cellar; DATA_DIR=/var/lib/brick-cellar; BACKUPS=$DATA_DIR/backups
[[ $EUID -eq 0 ]] || { echo "Run as root" >&2; exit 1; }
DEPS=0; SYSTEM=0; ROLLBACK=0
for a in "$@"; do case $a in --deps) DEPS=1;; --system) SYSTEM=1;; --all) DEPS=1; SYSTEM=1;; --rollback) ROLLBACK=1;;
  *) echo "Unknown option $a"; exit 1;; esac; done

if [[ $ROLLBACK -eq 1 ]]; then
  last=$(ls -1t "$BACKUPS"/bricks-*.db 2>/dev/null | head -1 || true)
  [[ -n $last ]] || { echo "No backup found"; exit 1; }
  prev=$(cat "$BACKUPS/previous_commit" 2>/dev/null || true)
  systemctl stop brick-cellar
  cp "$last" "$DATA_DIR/bricks.db"; chown bricks: "$DATA_DIR/bricks.db"
  if [[ -d $APP_DIR.prev ]]; then   # release mode
    rm -rf "$APP_DIR.bad"; mv "$APP_DIR" "$APP_DIR.bad"; mv "$APP_DIR.prev" "$APP_DIR"
    [[ -d $APP_DIR.bad/.venv && ! -d $APP_DIR/.venv ]] && mv "$APP_DIR.bad/.venv" "$APP_DIR/.venv"
    "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
  fi
  [[ -n $prev ]] && git -C "$APP_DIR" checkout -q "$prev" && "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
  systemctl start brick-cellar; echo "Rolled back to ${prev:-current code} + $last"; exit 0
fi

mkdir -p "$BACKUPS"
echo ">> Backing up database"
if [[ -f $DATA_DIR/bricks.db ]]; then
  sqlite3 "$DATA_DIR/bricks.db" ".backup '$BACKUPS/bricks-$(date +%Y%m%d-%H%M%S).db'"
  ls -1t "$BACKUPS"/bricks-*.db | tail -n +8 | xargs -r rm -f   # keep last 7
fi

if [[ $SYSTEM -eq 1 ]]; then
  echo ">> Upgrading OS packages"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get -y -qq upgrade
fi

OLD=$(cat "$APP_DIR/VERSION")
if [[ -f /etc/brick-cellar.repo ]]; then
  echo ">> Checking latest GitHub release"
  source "$APP_DIR/scripts/lib-release.sh"
  NEW=$(cd /tmp && install_release "$(cat /etc/brick-cellar.repo)" "$APP_DIR")
  echo "Installed release $NEW"
elif [[ -d $APP_DIR/.git ]]; then
  git -C "$APP_DIR" rev-parse HEAD > "$BACKUPS/previous_commit"
  echo ">> Pulling latest code"
  git -C "$APP_DIR" pull -q --ff-only
else
  echo ">> $APP_DIR is not a git checkout; skipping code pull"
fi

echo ">> Updating Python dependencies"
PIP="$APP_DIR/.venv/bin/pip"
if [[ $DEPS -eq 1 ]]; then "$PIP" install -q --upgrade -r "$APP_DIR/requirements.txt"
else "$PIP" install -q -r "$APP_DIR/requirements.txt"; fi
"$PIP" freeze > "$BACKUPS/pip-freeze-$(date +%Y%m%d).txt"

ENV_FILE=/etc/brick-cellar.env
# v0.4.2: PLN is the default currency. Installs created with the old installer default (EUR) are switched over.
if [[ -f $ENV_FILE ]] && grep -q '^BRICKS_CURRENCY=EUR$' "$ENV_FILE"; then
  sed -i 's/^BRICKS_CURRENCY=EUR$/BRICKS_CURRENCY=PLN/' "$ENV_FILE"
  echo ">> Default currency switched from EUR to PLN in $ENV_FILE (set BRICKS_CURRENCY back if you want EUR)"
fi
if [[ -f $ENV_FILE ]] && ! grep -q '^BRICKS_MASTER_KEY=' "$ENV_FILE"; then
  MK=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')
  printf '\n# Encrypts API keys saved in the UI (added by update). Back this file up: without the key those values cannot be read.\nBRICKS_MASTER_KEY=%s\n' "$MK" >> "$ENV_FILE"
  echo ">> Added BRICKS_MASTER_KEY to $ENV_FILE (used to encrypt API keys saved in Settings)"
fi
if [[ -f $ENV_FILE ]] && ! grep -q '^BRICKS_PASSWORD=' "$ENV_FILE"; then
  PW=$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')
  KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')
  printf '\n# Login (added by update; empty password = no login)\nBRICKS_PASSWORD=%s\nBRICKS_SECRET_KEY=%s\n' "$PW" "$KEY" >> "$ENV_FILE"
  echo ">> Login enabled. Password: $PW   (stored in $ENV_FILE; change it there)"
fi

echo ">> Restarting"
systemctl restart brick-cellar
for i in {1..20}; do
  if curl -fs "http://127.0.0.1:${PORT:-8080}/api/health" >/dev/null; then
    echo "OK: $OLD -> $(cat "$APP_DIR/VERSION")"; exit 0; fi; sleep 1
done
echo "Service did not become healthy. Check: journalctl -u brick-cellar -e ; or run: update.sh --rollback" >&2; exit 1
