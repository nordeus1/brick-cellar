#!/usr/bin/env bash
# Run on the PROXMOX HOST as root. Creates a Debian LXC and installs Lego Tracker in it.
#   REPO_URL=git@github.com:nordeus1/lego-tracker.git ./proxmox-lxc.sh   (private repo, SSH deploy key)
# Optional env: CTID, HOSTNAME_CT, STORAGE, TEMPLATE_STORAGE, BRIDGE, DISK_GB, RAM_MB, CORES, IP (dhcp|x.x.x.x/24,gw=...)
set -euo pipefail
command -v pct >/dev/null || { echo "Run this on a Proxmox host" >&2; exit 1; }
: "${REPO_URL:?Set REPO_URL}"
CTID="${CTID:-$(pvesh get /cluster/nextid)}"
HOSTNAME_CT="${HOSTNAME_CT:-lego-tracker}"
STORAGE="${STORAGE:-local-lvm}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"
BRIDGE="${BRIDGE:-vmbr0}"
DISK_GB="${DISK_GB:-8}"; RAM_MB="${RAM_MB:-1024}"; CORES="${CORES:-2}"
NET_IP="${NET_IP:-dhcp}"

echo ">> Looking for a Debian 12 template"
pveam update >/dev/null
TEMPLATE=$(pveam available --section system | awk '/debian-12-standard/ {print $2}' | sort -V | tail -1)
[[ -n $TEMPLATE ]] || { echo "No debian-12 template found"; exit 1; }
pveam list "$TEMPLATE_STORAGE" | grep -q "$TEMPLATE" || pveam download "$TEMPLATE_STORAGE" "$TEMPLATE"

echo ">> Creating container $CTID"
pct create "$CTID" "$TEMPLATE_STORAGE:vztmpl/$TEMPLATE" \
  --hostname "$HOSTNAME_CT" --cores "$CORES" --memory "$RAM_MB" --swap 512 \
  --rootfs "$STORAGE:$DISK_GB" --net0 "name=eth0,bridge=$BRIDGE,ip=$NET_IP" \
  --unprivileged 1 --features nesting=1 --onboot 1 --ostype debian
pct start "$CTID"
echo ">> Waiting for network"
for i in {1..30}; do pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1 && break; sleep 2; done

echo ">> Installing inside container"
pct exec "$CTID" -- bash -c "apt-get update -qq && apt-get install -y -qq curl git ca-certificates openssh-client"
if [[ "$REPO_URL" == git@* || "$REPO_URL" == ssh://* ]]; then
  # Private repo: deploy key generated inside the container; the private key never leaves it.
  pct exec "$CTID" -- bash -c 'mkdir -p /root/.ssh && chmod 700 /root/.ssh && [ -f /root/.ssh/lego_deploy ] || ssh-keygen -q -t ed25519 -N "" -C lego-tracker -f /root/.ssh/lego_deploy; printf "Host github.com\n  IdentityFile /root/.ssh/lego_deploy\n  IdentitiesOnly yes\n  StrictHostKeyChecking accept-new\n" > /root/.ssh/config; chmod 600 /root/.ssh/config'
  echo; echo "Add this as a READ-ONLY deploy key on the repo (Settings -> Deploy keys):"; echo
  pct exec "$CTID" -- cat /root/.ssh/lego_deploy.pub; echo
  until pct exec "$CTID" -- bash -c 'ssh -o BatchMode=yes -T git@github.com 2>&1 | grep -q "successfully authenticated"'; do
    read -r -p "Press Enter once the key is added... "
  done
fi
pct exec "$CTID" -- bash -c "git clone -q '$REPO_URL' /tmp/lego-src && REPO_URL='$REPO_URL' bash /tmp/lego-src/scripts/install.sh && rm -rf /tmp/lego-src"
echo "Done. Container $CTID — open http://$(pct exec "$CTID" -- hostname -I | awk '{print $1}'):8080"
