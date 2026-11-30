#!/bin/sh
# Nightly safety net (systemd user timer): git checkpoint -> push attempt -> snapshot.
# Never fails the timer on push problems; local snapshots are the guarantee, GitHub is a bonus.
R=/home/labs/Documents/Mal0
cd "$R" || exit 1
"$R/.venv/bin/python" scripts/malo_backup.py touch-epoch >/dev/null
git add -A 2>/dev/null
git diff --cached --quiet || git commit -q -m "safety-net $(date +%F) nightly checkpoint"
timeout 60 git push -q origin HEAD 2>&1 || echo "$(date): push failed (auth/offline) - local snapshots still current"
exec "$R/.venv/bin/python" scripts/malo_backup.py snapshot --tag nightly --prune 14
