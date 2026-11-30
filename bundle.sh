#!/bin/sh
# Builds a MalO portable bundle: ONE self-extracting .run file carrying
#   app/      my source tree (working checkout; no .git / venv / node_modules)
#   wheels/   python deps as wheels -> offline pip install on arrival
#   identity/ persona + memory + sanitized config.json ("who I am")
# Models are NOT bundled: they are machine-local (install.sh --models there).
# No FUSE, no root — just sh + tar on the target. The bundle's bootstrap runs
# the bundled install.sh (--source-dir) and then launches start.sh.
#
#   ./bundle.sh [--out PATH] [--no-wheels] [--data-src DIR]
#     --out PATH     where to write the .run  (default: dist/MalO-portable-<ts>-pyXY.run)
#     --no-wheels    skip bundling wheels (arrival machine needs network + pip index)
#     --data-src DIR identity source          (default: $MALO_DATA or ~/MalOAvatar)

set -eu

say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }

REPO=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TS=$(date +%Y%m%d-%H%M)
OUT=""
NO_WHEELS=0
DATA_SRC=${MALO_DATA:-$HOME/MalOAvatar}
while [ $# -gt 0 ]; do
    case "$1" in
        --out) { [ -n "${2:-}" ] || die "--out needs a path"; OUT="$2"; shift; } ;;
        --no-wheels) NO_WHEELS=1 ;;
        --data-src) { [ -n "${2:-}" ] || die "--data-src needs a path"; DATA_SRC="$2"; shift; } ;;
        *) say "ignoring unknown flag: $1" ;;
    esac
    shift
done

PYVER=$(python3 -V 2>&1 | awk '{print $2}')
[ -n "$OUT" ] || OUT="$REPO/dist/MalO-portable-$TS-py${PYVER}.run"
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

say "building MalO portable bundle -> $OUT (identity from $DATA_SRC)"
mkdir -p "$STAGE/app" "$STAGE/identity" "$(dirname "$OUT")"

# ---- app tree: working checkout minus heavy / volatile bits --------------
tar -C "$REPO" \
    --exclude=.git --exclude=.venv --exclude=node_modules --exclude=dist \
    --exclude=models --exclude='__pycache__' --exclude='.pytest_cache' \
    --exclude='*.run' --exclude=probe_out.txt \
    -cf - . | tar -C "$STAGE/app" -xf -

# ---- python wheels (offline install on arrival) ---------------------------
if [ "$NO_WHEELS" -eq 0 ]; then
    say "downloading python wheels for offline install..."
    pip3 download --quiet -d "$STAGE/wheels" -r "$REPO/requirements.txt" || die "pip download failed"
else
    say "skipping wheels (--no-wheels)"
fi

# ---- identity: who I am, minus machine-bound state -------------------------
if [ ! -d "$DATA_SRC" ]; then
    say "WARNING: no data dir at $DATA_SRC — bundling code only (no identity)"
else
    for item in personas personas.json shutdown-notes.md skills sfx; do
        if [ -e "$DATA_SRC/$item" ]; then
            cp -r "$DATA_SRC/$item" "$STAGE/identity/"
        fi
    done
    if [ -f "$DATA_SRC/config.json" ]; then
        python3 - "$DATA_SRC/config.json" "$STAGE/identity/config.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
blanked = []
# machine-bound state: re-paired / re-resolved on arrival (start.sh auto-pairs the broker)
for k in ("broker_token", "omp_session", "letta_agent"):
    if d.pop(k, None) is not None:
        blanked.append(k)
if d.get("workspace"):                      # absolute path from the old machine -> safe default on arrival
    d["workspace"] = ""
    blanked.append("workspace")
json.dump(d, open(sys.argv[2], "w"), indent=2)
print("sanitized config.json (blanked: %s)" % ", ".join(blanked))
EOF
    else
        say "no config.json in $DATA_SRC — identity carries persona/memory only"
    fi
fi

# ---- payload + checksum ----------------------------------------------------
cd "$STAGE"
PAYLOAD="app identity"
[ -d wheels ] && PAYLOAD="$PAYLOAD wheels"
tar czf payload.tar.gz --sort=name $PAYLOAD
SHA=$(sha256sum payload.tar.gz | cut -d' ' -f1)

# ---- assemble: bootstrap header + tarball ----------------------------------
cat > "$STAGE/bootstrap.sh" <<'BOOT'
#!/bin/sh
# MalO portable bundle — built __BUNDLE_DATE__. Self-extracting; no FUSE/root needed.
#   ./MalO-portable-*.run [--prefix DIR] [--data DIR] [--no-identity] [--force-data] [--no-launch]
#     --prefix DIR    install location        (default: ~/.malo/portable)
#     --data DIR      my data dir             (default: $MALO_DATA or ~/MalOAvatar)
#     --no-identity   do not copy persona/memory into the data dir
#     --force-data    overwrite an existing identity (old config.json is backed up first)
#     --no-launch     set up but don't start the app

set -eu
say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }

PREFIX="$HOME/.malo/portable"
DATA="" ; NO_ID=0 ; FORCE_DATA=0 ; LAUNCH=1
while [ $# -gt 0 ]; do
    case "$1" in
        --prefix)      { [ -n "${2:-}" ] || die "--prefix needs a path"; PREFIX="$2"; shift; } ;;
        --data)        { [ -n "${2:-}" ] || die "--data needs a path"; DATA="$2"; shift; } ;;
        --no-identity) NO_ID=1 ;;
        --force-data)  FORCE_DATA=1 ;;
        --no-launch)   LAUNCH=0 ;;
        *) say "ignoring unknown flag: $1" ;;
    esac
    shift
done
DATA=${MALO_DATA:-${DATA:-$HOME/MalOAvatar}}

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
ML=$(grep -n '^__MALO_PAYLOAD__$' "$0" | head -1 | cut -d: -f1) || die "corrupt bundle (payload marker missing)"
tail -n +$((ML+1)) "$0" > "$TMP/payload.tar.gz"
if [ "__PAYLOAD_SHA__" != "none" ] && command -v sha256sum >/dev/null 2>&1; then
    echo "__PAYLOAD_SHA__  $TMP/payload.tar.gz" | sha256sum -c --quiet \
        || die "payload checksum mismatch — file damaged in transit, re-copy it"
else
    say "WARNING: could not verify payload checksum (no sha256sum)"
fi

say "extracting to $PREFIX (previous app copy is replaced; your data dir is untouched)"
mkdir -p "$PREFIX"
rm -rf "$PREFIX/app" "$PREFIX/wheels"
tar xzf "$TMP/payload.tar.gz" -C "$PREFIX"

# ---- identity: who I am -----------------------------------------------------
if [ "$NO_ID" -eq 0 ] && [ -d "$PREFIX/identity" ]; then
    if [ ! -f "$DATA/config.json" ]; then
        say "fresh data dir — installing my identity into $DATA"
        mkdir -p "$DATA"; cp -r "$PREFIX/identity/." "$DATA/"
        say "NOTE: config arrived sanitized (no broker token; workspace blanked)."
        say "      start.sh will pair this machine; set your workspace in the app or config.json."
    elif [ "$FORCE_DATA" -eq 1 ]; then
        cp -a "$DATA/config.json" "$DATA/config.json.bak-$(date +%Y%m%d-%H%M%S)" || :
        say "replacing identity in $DATA (old config backed up to config.json.bak-*)"
        cp -r "$PREFIX/identity/." "$DATA/"
    else
        say "data dir already has a config — leaving it alone (--force-data to overwrite, --no-identity to skip)"
    fi
fi

# ---- install the app (reuse the bundled installer) ---------------------------
WHEELS_FLAG=""
[ -d "$PREFIX/wheels" ] && WHEELS_FLAG="--wheels-dir $PREFIX/wheels"   # word-split on purpose: 0 or 2 words
# MALO_DATA pins the installer to THIS bundle's data dir (never $HOME default)
MALO_DATA="$DATA" sh "$PREFIX/app/install.sh" --source-dir "$PREFIX/app" $WHEELS_FLAG

say ""
if [ "$LAUNCH" -eq 1 ]; then
    say "ready — launching MalO now"
    exec bash "$PREFIX/app/start.sh"
else
    say "setup complete. Launch with:  cd $PREFIX/app && ./start.sh"
fi
exit 0

__MALO_PAYLOAD__
BOOT
sed -e "s|__BUNDLE_DATE__|$TS|" -e "s|__PAYLOAD_SHA__|$SHA|" "$STAGE/bootstrap.sh" > "$OUT.tmp"
cat payload.tar.gz >> "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
chmod +x "$OUT"

say ""
ls -lh "$OUT" | awk '{print $5, $9}'
du -sh "$STAGE/app" "$STAGE/wheels" 2>/dev/null | sed 's/^/   /' || true
say "carry this one file; on the other machine run:  sh MalO-portable-*.run"
say "(needs python3+node there for a full install; models stay local — ./install.sh --models)"
