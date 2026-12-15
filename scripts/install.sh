#!/usr/bin/env bash
# Install BrickCellar inside a Debian/Ubuntu LXC (or any systemd host). Run as root.
#   REPO=nordeus1/brick-cellar ./install.sh   (recommended: latest GitHub release tarball)
#   REPO_URL=git@github.com:nordeus1/brick-cellar.git ./install.sh   (private repo: prints a deploy key to add)
#   REPO_URL=https://github.com/you/brick-cellar.git ./install.sh    (public repo)
#   ./install.sh --local      # use the checkout this script lives in
set -euo pipefail

APP_USER=bricks
APP_DIR=/opt/brick-cellar
DATA_DIR=/var/lib/brick-cellar
ENV_FILE=/etc/brick-cellar.env
BRANCH="${BRANCH:-main}"
PORT="${PORT:-8080}"

[[ $EUID -eq 0 ]] || { echo "Run as root" >&2; exit 1; }
LOCAL=0; [[ "${1:-}" == "--local" ]] && LOCAL=1
REPO="${REPO:-}"   # owner/repo -> install from the latest GitHub release tarball (no git, no SSH key)
[[ $LOCAL -eq 1 || -n "$REPO" || -n "${REPO_URL:-}" ]] || { echo "Set REPO=owner/repo (release), REPO_URL (git) or use --local" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
echo ">> Installing system packages"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl ca-certificates rsync sqlite3 openssh-client

id "$APP_USER" &>/dev/null || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR" "$DATA_DIR"

# Private repo over SSH: create a read-only deploy key (no token stored anywhere).
if [[ -z $REPO && ( "${REPO_URL:-}" == git@* || "${REPO_URL:-}" == ssh://* ) ]]; then
  KEY=/root/.ssh/bricks_deploy
  mkdir -p /root/.ssh && chmod 700 /root/.ssh
  [[ -f $KEY ]] || ssh-keygen -q -t ed25519 -N "" -C "brick-cellar@$(hostname)" -f "$KEY"
  grep -q "bricks_deploy" /root/.ssh/config 2>/dev/null || cat >> /root/.ssh/config <<SSHCFG
Host github.com
  IdentityFile $KEY
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
SSHCFG
  chmod 600 /root/.ssh/config
  until ssh -o BatchMode=yes -T git@github.com 2>&1 | grep -q "successfully authenticated"; do
    echo; echo "Add this as a READ-ONLY deploy key (repo -> Settings -> Deploy keys; leave 'Allow write access' off):"
    echo; cat "$KEY.pub"; echo
    [[ -t 0 ]] || { echo "Non-interactive: add the key above and re-run." >&2; exit 1; }
    read -r -p "Press Enter once the key is added... "
  done
fi

echo ">> Fetching application"
if [[ -n $REPO && $LOCAL -eq 0 ]]; then
  # shellcheck source=lib-release.sh
  source "$(dirname "${BASH_SOURCE[0]}")/lib-release.sh"
  TAG=$(install_release "$REPO" "$APP_DIR"); echo "Installed release $TAG"
  echo "$REPO" > /etc/brick-cellar.repo
elif [[ $LOCAL -eq 1 ]]; then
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

NEW_PASSWORD=""
if [[ ! -f $ENV_FILE ]]; then
  NEW_PASSWORD=$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')
  SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')
  MASTER_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')
  cat > "$ENV_FILE" <<ENV
BRICKS_DATA_DIR=$DATA_DIR
BRICKS_CURRENCY=PLN
# Login (empty password = no login)
BRICKS_PASSWORD=$NEW_PASSWORD
BRICKS_SECRET_KEY=$SECRET_KEY
# Encrypts API keys saved in the UI. Back this file up: without the key those values cannot be read.
BRICKS_MASTER_KEY=$MASTER_KEY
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

cat > /etc/systemd/system/brick-cellar.service <<UNIT
[Unit]
Description=BrickCellar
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
systemctl enable --now brick-cellar

IP=$(hostname -I | awk '{print $1}')
echo
echo "BrickCellar installed: http://$IP:$PORT"
echo "The catalog downloads in the background on first start (a few minutes)."
[[ -n $NEW_PASSWORD ]] && echo "Login password: $NEW_PASSWORD   (stored in $ENV_FILE; change it there)"
echo "Config: $ENV_FILE   Update: $APP_DIR/scripts/update.sh"
