#!/usr/bin/env bash
# Shared helpers: download + verify the latest GitHub release tarball. Source this file.
# Private repos need a read-only token; it is kept in a root-only file and passed to curl via stdin
# (never on a command line or in the environment).
TOKEN_FILE=/etc/lego-tracker.token

_curl() {  # _curl <curl args...>; adds auth header if a token file exists
  if [[ -s $TOKEN_FILE ]]; then
    printf 'header = "Authorization: Bearer %s"\n' "$(cat "$TOKEN_FILE")" | curl -fsSL -K - "$@"
  else curl -fsSL "$@"; fi
}

# fetch_release <owner/repo> <dest_dir>  -> extracts into dest_dir, prints tag on stdout
fetch_release() {
  local repo=$1 dest=$2 json tmp
  tmp=$(mktemp -d)
  if ! json=$(_curl -H "Accept: application/vnd.github+json" "https://api.github.com/repos/$repo/releases/latest" 2>/dev/null); then
    if [[ ! -s $TOKEN_FILE && -t 0 ]]; then
      echo "Repo looks private (or has no release). Paste a fine-grained READ-ONLY token (Contents: read) for $repo." >&2
      echo "It is stored root-only in $TOKEN_FILE (0600). Input is hidden." >&2
      read -rs -p "Token: " t </dev/tty; echo >&2
      (umask 077; printf '%s' "$t" > "$TOKEN_FILE"); unset t
      json=$(_curl -H "Accept: application/vnd.github+json" "https://api.github.com/repos/$repo/releases/latest") || { echo "Cannot read releases" >&2; return 1; }
    else echo "Cannot read releases of $repo (private? create $TOKEN_FILE)" >&2; return 1; fi
  fi
  local tag tar_id sha_id
  read -r tag tar_id sha_id < <(python3 -I -c '
import json,sys
d=json.loads(sys.stdin.read()); a={x["name"]:x["id"] for x in d["assets"]}
t=[n for n in a if n.endswith(".tar.gz")][0]
print(d["tag_name"],a[t],a.get(t+".sha256",""))' <<<"$json") || { echo "No tarball asset in latest release" >&2; return 1; }
  local base="https://api.github.com/repos/$repo/releases/assets"
  _curl -H "Accept: application/octet-stream" -o "$tmp/app.tar.gz" "$base/$tar_id"
  if [[ -n $sha_id ]]; then
    _curl -H "Accept: application/octet-stream" -o "$tmp/app.sha" "$base/$sha_id"
    [[ "$(awk '{print $1}' "$tmp/app.sha")" == "$(sha256sum "$tmp/app.tar.gz" | awk '{print $1}')" ]] || { echo "Checksum mismatch" >&2; return 1; }
  fi
  mkdir -p "$dest" && tar -xzf "$tmp/app.tar.gz" -C "$dest" --strip-components=1
  rm -rf "$tmp"; echo "$tag"
}

# install_release <owner/repo> <app_dir>: swap code, keep .venv, keep previous copy for rollback
install_release() {
  local repo=$1 app=$2 new="$2.new" tag
  rm -rf "$new"; tag=$(fetch_release "$repo" "$new") || return 1
  [[ -d $app/.venv ]] && mv "$app/.venv" "$new/.venv"
  rm -rf "$app.prev"; [[ -d $app ]] && mv "$app" "$app.prev"
  mv "$new" "$app"; echo "$tag"
}
