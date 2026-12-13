#!/usr/bin/env bash
# Install Lego Tracker inside a Debian/Ubuntu LXC (or any systemd host). Run as root.
#   REPO_URL=https://github.com/you/lego-tracker.git ./install.sh
#   ./install.sh --local      # use the checkout this script lives in
set -euo pipefail

APP_USER=lego
APP_DIR=/opt/lego-tracker
DATA_DIR=/var/lib/lego-tracker
ENV_FILE=/etc/lego-tracker.env
BRANCH="${BRANCH:-main}"
PORT="${PORT:-8080}"

[[ $EUID -eq 0 ]] || { echo "Run as root" >&2; exit 1; }
LOCAL=0; [[ "${1:-}" == "--local" ]] && LOCAL=1
[[ $LOCAL -eq 1 || -n "${REPO_URL:-}" ]] || { echo "Set REPO_URL or use --local" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
echo ">> Installing system packages"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl ca-certificates rsync sqlite3

id "$APP_USER" &>/dev/null || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR" "$DATA_DIR"

echo ">> Fetching application"
if [[ $LOCAL -eq 1 ]]; then
  SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  rsync -a --delete --exclude data --exclude .venv --exclude .git "$SRC"/ "$APP_DIR"/
else
  if [[ -d "$APP_DIR/.git" ]]; then git -C "$APP_DIR" fetch -q origin && git -C "$APP_DIR" checkout -q "$BRANCH" && git -C "$APP_DIR" pull -q --ff-only
  else rm -rf "$APP_DIR" && git clone -q --branch "$BRANCH" "$REPO_URL" "$APP_DIR"; fi
fi

echo ">> Creating virtualenv and installing dependencies"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

if [[ ! -f $ENV_FILE ]]; then
  cat > "$ENV_FILE" <<ENV
LEGO_DATA_DIR=$DATA_DIR
LEGO_CURRENCY=EUR
# Optional integrations (leave empty to disable)
REBRICKABLE_API_KEY=
BRICKLINK_CONSUMER_KEY=
BRICKLINK_CONSUMER_SECRET=
BRICKLINK_TOKEN=
BRICKLINK_TOKEN_SECRET=
ENV
  chmod 640 "$ENV_FILE"; chown root:"$APP_USER" "$ENV_FILE"
fi
chown -R "$APP_USER": "$DATA_DIR"; chown -R root:root "$APP_DIR"; chmod -R go+rX "$APP_DIR"

cat > /etc/systemd/system/lego-tracker.service <<UNIT
[Unit]
Description=Lego Tracker
After=network-online.target
Wants=network-online.target

[Service]
User=$APP_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=full
ReadWritePaths=$DATA_DIR

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now lego-tracker

IP=$(hostname -I | awk '{print $1}')
echo
echo "Lego Tracker installed: http://$IP:$PORT"
echo "The catalog downloads in the background on first start (a few minutes)."
echo "Config: $ENV_FILE   Update: $APP_DIR/scripts/update.sh"
