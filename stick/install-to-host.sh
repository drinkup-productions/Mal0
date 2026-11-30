#!/usr/bin/env bash
# install-to-host.sh — run FROM a booted stick, on the target machine: install MalO
# onto one of this machine's disks (e.g. /dev/nvme0n1). Reuses make-stick.sh exactly
# as-is, with source = the app tree living on the stick and identity from /malo/avatar.
# The stick keeps running; you boot the internal disk next restart. UEFI x86-64 only.
set -euo pipefail

say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }

DISK="" ; DRY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --disk) { [ -n "${2:-}" ] || die "--disk needs a device"; DISK="$2"; shift; } ;;
        --dry)  DRY=1 ;;
        *) say "ignoring unknown flag: $1" ;;
    esac
    shift
done

[ "$(id -u)" = "0" ] || die "run as root (sudo /opt/malo/stick-tools/install-to-host.sh ...)"
[ -n "$DISK" ] || { say "usage: install-to-host.sh --disk /dev/nvmeXnY [--dry]"; exit 1; }

STICK_TOOLS=/opt/malo/stick
[ -x "$STICK_TOOLS/install-to-host.sh" ] || die "$STICK_TOOLS not found — is this a booted MalO stick?"

if [ ! -t 0 ]; then die "interactive terminal needed (password prompt)"; fi
printf 'This installs MalO onto %s, DESTROYING its current contents. Target model: %s\n' \
    "$DISK" "$(tr -d '\n' < "/sys/block/${DISK##*/}/device/model" 2>/dev/null || echo '?')"
read -r -p "Continue? [type 'yes' to continue] " ans
[ "$ans" = "yes" ] || { say "aborted."; exit 1; }
read -r -s -p "Password for user 'malo' on the installed system: " PW ; echo
[ -n "$PW" ] || die "empty password refused"

exec "$STICK_TOOLS/make-stick.sh" \
    --disk "$DISK" \
    --source /opt/malo \
    --data-src /malo/avatar \
    --models-src /malo/models \
    --omp-bin "$(command -v omp)" \
    --password "$PW" ${DRY:+--dry} --yes
