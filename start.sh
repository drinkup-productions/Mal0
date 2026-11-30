#!/bin/sh
# Starts MalO on Linux. Ensures the Letta app server, the broker token, and the app.
# When config "backend" is "omp": locates the omp binary, starts the LM Studio local
# server if OMP's default model uses it (via the lms CLI), then proves with one
# completion that OMP can reach its model before launching anything.
#   --no-app          services only, no window (exit once they are up)
#   --headless        app in server mode, no window, no tray
#   --skip-omp-check  skip the OMP backend verification
#   --port=N          letta server port (default 4500)
#   --broker-port=N   broker port warning threshold (default 8766)

say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT" || die "cannot cd to $ROOT"

PORT=4500
BROKER_PORT=8766
NOAPP=0
HEADLESS=0
SKIP_OMP_CHECK=0
OMP_CHECK_TIMEOUT=${OMP_CHECK_TIMEOUT:-60}
for a in "$@"; do
    case "$a" in
        --no-app) NOAPP=1 ;;
        --headless) HEADLESS=1 ;;
        --skip-omp-check) SKIP_OMP_CHECK=1 ;;
        --port=*) PORT=${a#--port=} ;;
        --broker-port=*) BROKER_PORT=${a#--broker-port=} ;;
        *) say "ignoring unknown flag: $a" ;;
    esac
done

DATA=${MALO_DATA:-$HOME/MalOAvatar}
CFG="$DATA/config.json"

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || PY=$(command -v python3 || command -v python)

port_open() {
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && { exec 3>&-; return 0; }
    return 1
}

have_token() {
    [ -f "$CFG" ] || return 1
    "$PY" - "$CFG" <<'EOF'
import json, sys
try:
    tok = (json.load(open(sys.argv[1])) or {}).get("broker_token")
except Exception:
    tok = None
sys.exit(0 if tok else 1)
EOF
}

# ---- preflight -----------------------------------------------------------
say "preflight"
[ -n "$PY" ] || die "python3 not on PATH"
command -v node >/dev/null 2>&1 || die "node not on PATH (see docs/REQUIREMENTS-LINUX.md)"
if ! command -v letta >/dev/null 2>&1; then
    say "WARNING: letta CLI missing - the legacy letta backend will not work" \
        "(pip install -U letta-ai); starting anyway"
fi
say "node $(node -v), $("$PY" -V 2>&1)"

# ---- letta server --------------------------------------------------------
if ! command -v letta >/dev/null 2>&1; then
    say "skipping letta server (CLI not installed)"
elif port_open "$PORT"; then
    say "letta server already on $PORT"
else
    say "starting letta server on $PORT"
    mkdir -p "$DATA" || die "cannot create data dir $DATA"
    LOG="$DATA/letta-server.log"
    nohup letta server --backend local --listen "ws://127.0.0.1:$PORT" \
        >"$LOG" 2>"$LOG.err" &
    i=0
    while ! port_open "$PORT"; do
        i=$((i + 1))
        [ $i -ge 80 ] && { say "server did not bind $PORT - see $LOG" >&2; tail -15 "$LOG.err" 2>/dev/null; exit 1; }
        sleep 0.5
    done
    say "server up"
fi

# ---- broker token --------------------------------------------------------
if have_token; then
    say "broker token present"
else
    say "no broker token - pairing this machine"
    "$PY" -m malo --pair desktop || die "pairing failed"
    have_token || die "pairing did not write a token (see $CFG)"
fi

CFG_BROKER_PORT=$("$PY" - "$CFG" <<'EOF' 2>/dev/null
import json, sys
try:
    print((json.load(open(sys.argv[1])) or {}).get("broker_port") or "")
except Exception:
    pass
EOF
)
if [ -n "$CFG_BROKER_PORT" ] && [ "$CFG_BROKER_PORT" != "$BROKER_PORT" ]; then
    say "config broker_port is $CFG_BROKER_PORT, script uses $BROKER_PORT"
fi

if port_open "$BROKER_PORT"; then
    say "broker already on $BROKER_PORT"
else
    say "broker will start with the app on $BROKER_PORT"
fi

# ---- omp backend ---------------------------------------------------------
CFG_BACKEND=$("$PY" - "$CFG" <<'EOF' 2>/dev/null
import json, sys
try:
    print((json.load(open(sys.argv[1])) or {}).get("backend") or "")
except Exception:
    pass
EOF
)

if [ "$SKIP_OMP_CHECK" = 1 ]; then
    say "omp check skipped (--skip-omp-check)"
elif [ "$CFG_BACKEND" != "omp" ]; then
    : # legacy backend; nothing to verify here
else
    say "omp backend check"
    OMP_BIN=$("$PY" - "$CFG" <<'EOF' 2>/dev/null
import json, sys
try:
    print((json.load(open(sys.argv[1])) or {}).get("omp_bin") or "")
except Exception:
    pass
EOF
)
    [ -n "$OMP_BIN" ] || OMP_BIN=$(command -v omp || true)
    if [ -z "$OMP_BIN" ] && [ -x "$HOME/.local/bin/omp" ]; then
        OMP_BIN="$HOME/.local/bin/omp"
        say "note: omp not on PATH, using $OMP_BIN (set \"omp_bin\" in config to make it explicit)"
    fi
    if [ -z "$OMP_BIN" ] || [ ! -x "$OMP_BIN" ]; then
        die "backend=omp but no omp binary found - install it or set \"omp_bin\" in $CFG (see README-OMP.md)"
    fi

    # If OMP's default model is served by LM Studio, make sure its server is up.
    OMP_DEFAULT=$("$PY" - <<'EOF' 2>/dev/null
import pathlib, re, sys
try:
    t = (pathlib.Path.home() / ".omp" / "agent" / "config.yml").read_text()
except Exception:
    print("")
    sys.exit(0)
m = re.search(r'^\s*default:\s*(\S+)', t, re.M)
print(m.group(1).split(':', 1)[0] if m else "")
EOF
)
    case "$OMP_DEFAULT" in
        lm-studio/*)
            LMS=$(command -v lms || true)
            [ -n "$LMS" ] || LMS="$HOME/.lmstudio/bin/lms"
            if timeout 5 "$LMS" server status 2>&1 | grep -q 'running on port'; then
                say "LM Studio local server already up"
            elif [ -x "$LMS" ]; then
                say "starting LM Studio local server (lms)"
                mkdir -p "$DATA" || die "cannot create data dir $DATA"
                nohup "$LMS" server start >>"$DATA/lms-server.log" 2>&1 &
                i=0
                while ! timeout 5 "$LMS" server status 2>&1 | grep -q 'running on port'; do
                    i=$((i + 1))
                    if [ $i -ge 60 ]; then
                        say "LM Studio did not come up in 30s - see $DATA/lms-server.log" >&2
                        break
                    fi
                    sleep 0.5
                done
            else
                say "WARNING: OMP's default model is LM Studio but no 'lms' CLI found - start LM Studio manually if its server is down"
            fi
            ;;
    esac

    # One-shot proof that OMP can actually reach its configured model.
    if OUT=$(timeout "$OMP_CHECK_TIMEOUT" "$OMP_BIN" -p "Reply with exactly: OK" 2>&1); then
        say "omp backend verified (${OMP_DEFAULT:-default model})"
    else
        RC=$?
        say "WARNING: omp one-shot check failed (rc=$RC, limit ${OMP_CHECK_TIMEOUT}s) - turns will fail until OMP reaches its model."
        printf '%s\n' "$OUT" | tail -3 | sed 's/^/    omp> /'
        say "  fix provider/model in ~/.omp/agent/models.yml or start the model server first; see README-OMP.md"
    fi
fi

# ---- phone link ----------------------------------------------------------
# MaloPocket bridge: /msg inbox, /tasks, bundle transport + answering machine.
# Stdlib-only; token auto-loads from ~/.config/malo_link_token.
LINK_PORT=${MALO_LINK_PORT:-8377}
if port_open "$LINK_PORT"; then
    say "malo_link already on $LINK_PORT"
elif [ -f "$ROOT/scripts/malo_link.py" ]; then
    say "starting malo_link on $LINK_PORT"
    mkdir -p "$DATA" || die "cannot create data dir $DATA"
    nohup "$PY" "$ROOT/scripts/malo_link.py" >>"$DATA/malo-link.log" 2>&1 &
else
    say "WARNING: scripts/malo_link.py missing - phone link will be down"
fi

# ---- stale-restore alarm ---------------------------------------------------
# GitHub holds the identity epoch (last known-live stamp). If this machine woke from
# an OLD system image, warn loudly BEFORE a new day of memories forks onto old me.
"$PY" "$ROOT/scripts/malo_backup.py" stale-check || say "WARNING: stale restore - recover newer self FIRST (git pull / ~/MalOBackups / phone bundle)"

# ---- app -----------------------------------------------------------------
if [ "$NOAPP" = 1 ]; then
    say "services ready - exiting (--no-app)"
    exit 0
fi

if [ "$HEADLESS" = 1 ]; then
    say "starting headless"
    exec "$PY" -m malo --broker --server
else
    say "starting app"
    exec "$PY" -m malo --broker
fi
