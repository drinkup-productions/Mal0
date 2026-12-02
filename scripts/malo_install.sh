#!/bin/sh
# malo_install.sh — install portable MaloLink on a POSIX system.
# Copies the MaloLink scripts into ~/.malo/app (repo-independent), creates the
# data/staging dirs and prints the run command. Idempotent: re-running just
# refreshes the scripts. Secrets are NOT copied — each machine generates its
# own token on first run.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="${MALO_APP:-$HOME/.malo/app}"
DATA="${MALO_DATA:-$HOME/.malo/data}"
STAGING="${MALO_STAGING:-$HOME/.malo/staging}"

command -v python3 >/dev/null 2>&1 || {
  echo "python3 not found — install Python 3.8+ first" >&2; exit 1; }

mkdir -p "$APP" "$DATA" "$STAGING"
for f in malo_link.py malo_bundle.py malo_travel.py; do
  cp "$HERE/$f" "$APP/$f"
done

cat <<EOF
Installed MaloLink:
  scripts   -> $APP (malo_link.py, malo_bundle.py, malo_travel.py)
  data      -> $DATA  (MALO_DATA override)
  staging   -> $STAGING  (MALO_STAGING override)

First run auto-generates a token at ~/.config/malo_link_token (shown once).
Start it:
  python3 $APP/malo_link.py

Travel between systems:
  python3 $APP/malo_travel.py status
  python3 $APP/malo_travel.py vacate --to HOST:PORT
EOF
