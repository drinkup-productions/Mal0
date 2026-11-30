#!/bin/sh
# Installs MalO on a fresh Linux machine: system packages, repo clone, python
# venv, node bridge deps, the OMP agent binary, and (optionally) points the
# data-dir config at the OMP backend. With --models it also provisions the
# local model stack (llama.cpp engine + GGUFs from models/manifest.txt).
#
#   ./install.sh [--dir PATH] [--no-system] [--no-omp] [--models] [--models-dry]
#                 [--models-only] [--source-dir DIR] [--wheels-dir DIR]
#     --dir PATH    where to clone MalO            (default: ~/Documents/Mal0)
#     --no-system   skip package-manager step      (packages already present)
#     --no-omp      skip installing the omp binary
#     --models      also install llama.cpp + download models/manifest.txt GGUFs
#     --models-dry  like --models, but only print what would be downloaded
#     --models-only manifest downloads ONLY — no engine/venv/npm (stick builds; needs --source-dir)
#     --source-dir  install from an existing checkout at DIR (no clone/pull;
#                   DIR becomes the app dir) — used by bundle.sh / air-gapped installs
#     --wheels-dir  prefer offline wheels in DIR for pip (falls back to network)
#
# Provider setup is yours: after this finishes, configure OMP with your
# preferred provider first — see README-OMP.md.

set -eu

say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "ERROR: $*" >&2; exit 1; }
trim() {  # print $1 with leading/trailing whitespace stripped (pure shell, no fork)
    t="$1"
    t="${t#"${t%%[![:space:]]*}"}"
    printf '%s' "${t%"${t##*[![:space:]]}"}"
}

REPO_URL="${MALO_REPO:-https://github.com/drinkup-productions/Mal0.git}"
DIR="$HOME/Documents/Mal0"
NO_SYSTEM=0
NO_OMP=0
MODELS=0
MODELS_DRY=0
MODELS_ONLY=0
SOURCE_DIR=""
WHEELS_DIR=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dir) { [ -n "${2:-}" ] || die "--dir needs a path"; DIR="$2"; shift; } ;;
        --no-system) NO_SYSTEM=1 ;;
        --no-omp) NO_OMP=1 ;;
        --models) MODELS=1 ;;
        --models-dry) MODELS=1; MODELS_DRY=1 ;;
        --models-only) { MODELS=1; MODELS_ONLY=1; } ;;
        --source-dir) { [ -n "${2:-}" ] || die "--source-dir needs a path"; SOURCE_DIR="$2"; shift; } ;;
        --wheels-dir) { [ -n "${2:-}" ] || die "--wheels-dir needs a path"; WHEELS_DIR="$2"; shift; } ;;
        --help|-h) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) say "ignoring unknown flag: $1" ;;
    esac
    shift
done

[ "$MODELS_ONLY" -eq 0 ] || [ -n "$SOURCE_DIR" ] || die "--models-only requires --source-dir (where models/manifest.txt lives)"

DATA=${MALO_DATA:-$HOME/MalOAvatar}

# ---- system packages -------------------------------------------------------
if [ "$NO_SYSTEM" -eq 1 ]; then
    say "skipping system packages (--no-system)"
else
    PKG=""
    if command -v pacman >/dev/null 2>&1;   then PKG="pacman"
    elif command -v apt-get >/dev/null 2>&1; then PKG="apt"
    elif command -v dnf >/dev/null 2>&1;     then PKG="dnf"
    elif command -v zypper >/dev/null 2>&1;  then PKG="zypper"
    fi

    if [ -n "$PKG" ]; then
        SUDO=""
        [ "$(id -u)" = "0" ] || { command -v sudo >/dev/null 2>&1 && SUDO="sudo"; }

        want_git=0;    command -v git >/dev/null 2>&1 || want_git=1
        want_py=0;     command -v python3 >/dev/null 2>&1 && python3 -c "import venv" 2>/dev/null || want_py=1
        want_tk=0;     python3 -c "import tkinter" >/dev/null 2>&1 || want_tk=1
        want_node=0;   command -v node >/dev/null 2>&1 || want_node=1
        want_ff=0;     { command -v ffplay >/dev/null 2>&1 || command -v mpv >/dev/null 2>&1 \
                         || command -v aplay >/dev/null 2>&1 || command -v paplay >/dev/null 2>&1; } || want_ff=1
        want_notify=0; command -v notify-send >/dev/null 2>&1 || want_notify=1

        # accumulate only what is missing (|| : keeps set -e quiet on "have it")
        add_pkg() { [ "$1" = "1" ] && PKGS="$PKGS $2" || :; }
        case "$PKG" in
            pacman) PKGS=""
                add_pkg $want_git git;      add_pkg $want_py python3
                add_pkg $want_tk tk; add_pkg $want_node npm
                add_pkg $want_ff ffmpeg;     add_pkg $want_notify libnotify ;;
            apt) PKGS=""
                add_pkg $want_git git;      add_pkg $want_py python3 python3-venv
                add_pkg $want_tk python3-tk; add_pkg $want_node nodejs npm
                add_pkg $want_ff ffmpeg;     add_pkg $want_notify libnotify-bin ;;
            dnf|zypper) PKGS=""
                add_pkg $want_git git;      add_pkg $want_py python3
                add_pkg $want_tk python3-tkinter; add_pkg $want_node nodejs npm
                add_pkg $want_ff ffmpeg;     add_pkg $want_notify libnotify ;;
        esac

        if [ -n "${PKGS// /}" ]; then
            say "installing system packages ($PKG):$PKGS"
            case "$PKG" in
                pacman)  $SUDO pacman -S --needed --noconfirm $PKGS || die "pacman failed (run manually: sudo pacman -S $PKGS)" ;;
                apt)     $SUDO apt-get update -qq && $SUDO apt-get install -y $PKGS || die "apt failed (run manually: sudo apt-get install $PKGS)" ;;
                dnf)     $SUDO dnf install -y $PKGS || die "dnf failed" ;;
                zypper)  $SUDO zypper --non-interactive install $PKGS || die "zypper failed" ;;
            esac
        else
            say "system packages: nothing missing"
        fi
    else
        say "WARNING: no known package manager (pacman/apt/dnf/zypper)."
        say "Install manually if missing: git, python3 (+venv, tkinter), node+npm,"
        say "ffmpeg or mpv (audio), libnotify (desktop notifications). Continuing."
    fi

    # uv / uvx — needed by the MCP servers (ddg/fetch) that MalO launches via uvx.
    if ! command -v uvx >/dev/null 2>&1; then
        say "installing uv (MCP server runtime)"
        curl -LsSf https://astral.sh/uv/install.sh | sh || die "uv install failed"
        export PATH="$HOME/.local/bin:$PATH"
    fi
fi

# ---- repo ------------------------------------------------------------------
if [ -n "$SOURCE_DIR" ]; then
    say "using existing checkout at $SOURCE_DIR (--source-dir; no clone/pull)"
    [ -f "$SOURCE_DIR/requirements.txt" ] || die "--source-dir $SOURCE_DIR has no requirements.txt (not a MalO checkout?)"
    DIR="$SOURCE_DIR"
elif [ -d "$DIR/.git" ]; then
    say "updating existing clone at $DIR (git pull --ff-only)"
    git -C "$DIR" pull --ff-only || die "pull failed — resolve local changes first, or remove the dir and re-run with a fresh --dir"
else
    [ ! -e "$DIR" ] || die "$DIR exists but is not a git clone; pick another --dir or move it aside"
    say "cloning $REPO_URL -> $DIR"
    git clone --depth 1 "$REPO_URL" "$DIR" || die "clone failed (is the repo public and reachable?)"
fi
cd "$DIR"

if [ "$MODELS_ONLY" -eq 0 ]; then

# ---- python venv -------------------------------------------------------------
PY=$(command -v python3 || command -v python) || die "python3 not on PATH"
if [ ! -x .venv/bin/python ]; then
    say "creating venv + installing python deps"
    "$PY" -m venv .venv || die "venv failed (on Debian/Ubuntu also install: python3-venv)"
fi
if [ -n "$WHEELS_DIR" ] && [ -d "$WHEELS_DIR" ]; then
    say "installing python deps from bundled wheels ($WHEELS_DIR)"
    ./.venv/bin/pip install --quiet --no-index --find-links "$WHEELS_DIR" -r requirements.txt \
        || { say "bundled wheels did not satisfy everything (python version mismatch?) — falling back to network"; \
             ./.venv/bin/pip install --quiet -r requirements.txt; } \
        || die "pip install failed"
else
    ./.venv/bin/pip install --quiet -r requirements.txt || die "pip install failed"
fi

# ---- node bridge -------------------------------------------------------------
command -v node >/dev/null 2>&1 || die "node not on PATH — install it (pacman: sudo pacman -S nodejs-npm) and re-run, or use --no-system after installing"
say "installing node deps (bridge SDK)"
npm install --no-audit --no-fund || die "npm install failed"

fi   # MODELS_ONLY: venv + node bridge skipped

# ---- OMP agent -----------------------------------------------------------------
if [ "$NO_OMP" -eq 1 ]; then
    say "skipping omp install (--no-omp)"
elif command -v omp >/dev/null 2>&1; then
    say "omp already installed: $(omp --version 2>/dev/null | head -1)"
else
    export PATH="$HOME/.local/bin:$PATH"
    if command -v omp >/dev/null 2>&1; then
        say "omp found at $HOME/.local/bin/omp (add it to your login PATH)"
    else
        say "installing omp (prebuilt binary, sha256-verified) -> ~/.local/bin/omp"
        curl -fsSL https://omp.sh/install | sh || die "omp install failed — see README-OMP.md for manual steps"
        command -v omp >/dev/null 2>&1 || die "omp not found after install (check that \$HOME/.local/bin is on your PATH)"
        say "omp installed: $(omp --version | head -1)"
    fi
fi

# ---- local model stack (--models) -------------------------------------------------
if [ "$MODELS" -eq 1 ]; then
    MODELSDIR="${MALO_MODELS_DIR:-$DATA/models}"
    MANIFEST="$DIR/models/manifest.txt"

    if [ "$MODELS_DRY" -eq 1 ]; then
        say "models (dry run): would download to $MODELSDIR:"
    else
        if [ "$MODELS_ONLY" -eq 1 ]; then
            say "models-only mode: skipping engine install (stick build); GGUFs -> $MODELSDIR"
        elif ! command -v llama-bench >/dev/null 2>&1; then
            if command -v pacman >/dev/null 2>&1; then
                MSUDO=""
                [ "$(id -u)" = "0" ] || { command -v sudo >/dev/null 2>&1 && MSUDO="sudo"; }
                say "installing llama-cpp + vulkan-radeon (Arch/CachyOS multi-backend build)"
                $MSUDO pacman -S --needed --noconfirm llama-cpp vulkan-radeon \
                    || say "WARNING: package install failed — if you have a working llama.cpp elsewhere, continuing; otherwise see https://github.com/ggml-org/llama.cpp#building"
            else
                say "WARNING: no pacman found — install a multi-backend llama.cpp (Vulkan/CPU) yourself and re-run --models for the downloads."
            fi
        else
            say "llama.cpp already present: $(command -v llama-bench)"
        fi
    fi

    [ -f "$MANIFEST" ] || die "manifest not found at $MANIFEST (incomplete checkout?)"
    [ "$MODELS_DRY" -eq 1 ] || mkdir -p "$MODELSDIR"

    while IFS='|' read -r fname rest; do
        f="$(trim "$fname")"                             # trim filename field
        [ -n "$f" ] || continue                          # blank line
        case "$f" in \#*) continue ;; esac               # comment line
        r="$(trim "${rest%%#*}")"                        # repo id, inline comment stripped + trimmed
        [ -n "$r" ] || die "malformed manifest line: $fname|$rest"
        if [ "$MODELS_DRY" -eq 1 ]; then
            say "  would fetch: https://huggingface.co/$r/resolve/main/$f?download=true -> $MODELSDIR/$f"
            continue
        fi
        target="$MODELSDIR/$f"
        if [ -f "$target" ]; then
            say "  exists : $f"
            continue
        fi
        url="https://huggingface.co/${r}/resolve/main/${f}?download=true"
        say "  fetch  : $f ($r)"
        curl -L --fail --retry 3 --continue-at - --output "$target.part" "$url" \
            || { rm -f "$target.part"; die "download failed: $url (re-run to resume)"; }
        mv "$target.part" "$target"
    done < "$MANIFEST"

    if [ "$MODELS_DRY" -eq 1 ]; then
        say "models dry run complete — nothing was downloaded."
    else
        command -v sha256sum >/dev/null 2>&1 && (cd "$MODELSDIR" && sha256sum *.gguf > SHA256SUMS.txt) || :
        ls -lh "$MODELSDIR" | sed 's/^/  /'
        if command -v llama-server >/dev/null 2>&1; then
            say "model stack ready — serve with llama-server and point OMP at it (README-OMP.md, step 2)."
        else
            say "WARNING: models downloaded but no llama-server on PATH yet."
        fi
    fi
fi

# ---- point existing config at the OMP backend ------------------------------------
CFG="$DATA/config.json"
if [ "$MODELS_ONLY" -eq 0 ] && [ -f "$CFG" ]; then
    ./.venv/bin/python - "$CFG" <<'EOF' || say "WARNING: could not patch $CFG (skipped)"
import json, sys
path = sys.argv[1]
cfg = json.load(open(path))
if cfg.get("backend") is None:                      # never overwrite an explicit choice
    cfg["backend"] = "omp"
json.dump(cfg, open(path, "w"), indent=2)
print("[config] set \"backend\": \"omp\" in %s" % path)
EOF
fi

# ---- done ---------------------------------------------------------------------------
if [ "$MODELS_ONLY" -eq 1 ]; then
    say ""
    say "models-only complete: GGUFs in $MODELSDIR (engine + venv skipped by design)"
    exit 0
fi

say ""
say "install complete: $DIR"
say ""
say "NEXT STEPS (in order):"
say " 1. Set up OMP with your preferred provider FIRST — see README-OMP.md."
say "    Quick check afterwards:  omp -p \"Reply with exactly: OK\""
say " 2. Launch:  cd $DIR && ./start.sh"
if [ "$MODELS" -eq 1 ] && [ "$MODELS_DRY" -ne 1 ]; then
    say " 3. Local models live in $MODELSDIR — serve one with llama-server and point OMP at it (README-OMP.md, step 2)."
fi
