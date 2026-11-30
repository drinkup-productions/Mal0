#!/usr/bin/env bash
# malo-preflight — detect this machine's hardware and pick a MalO model tier.
#
# Usage: malo-preflight [--check] [--tier low|mid|high] [--models-dir DIR]
#                       [--out FILE] [--slow-brain]
#
#   --check          print the decision, write nothing
#   --tier T         override detection (low|mid|high) — always honored
#   --models-dir D   where GGUFs live            (default /malo/models)
#   --out FILE       tier.conf to write          (default /etc/malo/tier.conf)
#   --slow-brain     enable the 27B overnight brain (needs >=56 GiB RAM + file present)
#
# Detection rule: VRAM from nvidia-smi / amdgpu sysfs; integrated GPUs are PCI bus 0,
# domain 0 — so a K8-style 16 GiB iGPU carveout is mid tier while a discrete card with
# >=12 GiB real VRAM is high. Intel iGPUs expose no usable VRAM -> CPU-only (low).
set -eu

die() { echo "malo-preflight: $*" >&2; exit 1; }
TIER_OVERRIDE="${MALO_TIER:-}"
CHECK=0 ; MODELS_DIR="/malo/models" ; OUT="/etc/malo/tier.conf" ; SLOW=""
while [ $# -gt 0 ]; do
    case "$1" in
        --check)      CHECK=1 ;;
        --tier)       { [ -n "${2:-}" ] || die "--tier needs a value"; TIER_OVERRIDE="$2"; shift; } ;;
        --models-dir) { [ -n "${2:-}" ] || die "--models-dir needs a value"; MODELS_DIR="$2"; shift; } ;;
        --out)        { [ -n "${2:-}" ] || die "--out needs a value"; OUT="$2"; shift; } ;;
        --slow-brain) SLOW=1 ;;
        *) echo "malo-preflight: ignoring unknown flag: $1" >&2 ;;
    esac
    shift
done

# --- collect GPU candidates --------------------------------------------------
DISCRETE_MB=0 ; INTEGRATED_MB=0 ; GPUS=""
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=name,memory.total \
        --format=csv,noheader,nounits >/dev/null 2>&1; then
    while IFS='|' read -r name mb; do
        mb=${mb//[[:space:]]/}
        case "$mb" in ''|*[!0-9]*) continue ;; esac   # skip header/malformed lines (no =~ here: not portable to every test builtin)
        GPUS="$GPUS $name (discrete, ${mb} MB)"
        if [ "$mb" -gt "$DISCRETE_MB" ]; then DISCRETE_MB=$mb; fi
    done < <(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits | tr ',' '|')
fi
for dev in /sys/class/drm/card[0-9]*/device; do
    [ -e "$dev" ] || continue
    vendor=$(cat "$dev/vendor" 2>/dev/null) || continue
    case "$vendor" in
        0x10de) continue ;;   # NVIDIA handled above (no vram sysfs on nvidia)
        0x8086) continue ;;   # Intel iGPU: no usable VRAM for our purposes
    esac
    vram_bytes=$(cat "$dev/mem_info_vram_total" 2>/dev/null) || vram_bytes=""
    case "$vram_bytes" in ''|*[!0-9]*) continue ;; esac
    [ "$vram_bytes" -gt 0 ] || continue
    mb=$(( vram_bytes / 1048576 ))
    bdf=$(basename "$(readlink -f "$dev")")          # e.g. 0000:63:00.2
    bus=${bdf#*:} ; bus=${bus%%:*}                   # hex bus number
    if [ $(( 16#$bus )) -eq 0 ]; then kind=integrated; else kind=discrete; fi
    GPUS="$GPUS amdgpu @$bdf ($kind, ${mb} MB)"
    case "$kind" in
        integrated) if [ "$mb" -gt "$INTEGRATED_MB" ]; then INTEGRATED_MB=$mb; fi ;;
        *)          if [ "$mb" -gt "$DISCRETE_MB" ];   then DISCRETE_MB=$mb;   fi ;;
    esac
done
RAM_GIB=$(awk '/MemTotal/ { print int($2 / 1048576) }' /proc/meminfo)

# --- tier decision -----------------------------------------------------------
if [ -n "$TIER_OVERRIDE" ]; then
    TIER=$TIER_OVERRIDE ; SRC="override"
elif   [ "$DISCRETE_MB" -ge 12288 ];                 then TIER=high ; SRC=detect
elif [ "$DISCRETE_MB" -ge 4096 ] || \
      [ "$INTEGRATED_MB" -ge 4096 ];                 then TIER=mid  ; SRC=detect
else                                                      TIER=low  ; SRC=detect
fi

# --- pick the best model set that exists at or below the tier ----------------
tier_rank() { case "$1" in high) echo 3 ;; mid) echo 2 ;; low) echo 1 ;; esac; }
RANK=$(tier_rank "$TIER") ; CHOSEN=""
for t in high mid low; do
    if [ "$(tier_rank $t)" -gt "$RANK" ]; then continue; fi
    case "$t" in
        low)  M="Huihui-Qwen3.5-4B-abliterated.Q8_0.gguf";   P="Huihui-Qwen3.5-4B-abliterated.mmproj-Q8_0.gguf" ;;
        mid)  M="Huihui-Qwen3.5-9B-abliterated.Q6_K.gguf";   P="Huihui-Qwen3.5-9B-abliterated.mmproj-Q8_0.gguf" ;;
        high) M="Huihui-Qwen3.5-9B-abliterated.Q8_0.gguf";   P="Huihui-Qwen3.5-9B-abliterated.mmproj-Q8_0.gguf" ;;
    esac
    if [ -f "$MODELS_DIR/$M" ]; then CHOSEN=$t; break; fi
done
if [ -z "$CHOSEN" ]; then
    echo "malo-preflight: no model files found under $MODELS_DIR — nothing to serve yet." >&2
    echo "  (download with: /opt/malo/install.sh --models, or copy GGUFs into place)" >&2
    exit 1
fi

case "$CHOSEN" in
    low)  CTX=8192 ; NGL=0   ; KV=auto  ; FA=0 ;;
    mid)  CTX=16384; NGL=999 ; KV=q8_0  ; FA=1 ;;
    high) CTX=32768; NGL=999 ; KV=q8_0  ; FA=1 ;;
esac

SLOW_BRAIN="off"
if [ -n "$SLOW" ] || [ "${MALO_SLOW_BRAIN:-}" = "1" ]; then
    if [ "$RAM_GIB" -ge 56 ]; then
        SLOW_BRAIN="on"
    else
        echo "malo-preflight: slow brain requested but only ${RAM_GIB} GiB RAM (<56) — leaving off." >&2
    fi
fi

CONF="# malo/tier.conf — written by malo-preflight on $(date -u +%FT%TZ); do not edit (re-run preflight)"
{
    echo "$CONF"
    echo "TIER=$CHOSEN"
    echo "MODEL=$MODELS_DIR/$M"
    echo "MMPROJ=$MODELS_DIR/$P"
    echo "CTX=$CTX" ; echo "KV_TYPE=$KV" ; echo "FLASH_ATTN=$FA" ; echo "NGL=$NGL"
    echo "PORT=8080"
    echo "SLOW_BRAIN=$SLOW_BRAIN"
} > /tmp/.malo-tier.$$

echo "malo-preflight: GPUs:${GPUS:- none} RAM=${RAM_GIB} GiB -> tier via $SRC = $TIER, serving tier=$CHOSEN"
echo "  model=$(basename "$M") ctx=$CTX kv=$KV ngl=$NGL fa=$FA slow_brain=$SLOW_BRAIN (models: $MODELS_DIR)"

if [ "$CHECK" -eq 1 ]; then rm -f /tmp/.malo-tier.$$; exit 0; fi
mkdir -p "$(dirname "$OUT")"
if [ -f "$OUT" ] && cmp -s "$OUT" /tmp/.malo-tier.$$; then
    echo "  $OUT unchanged." ; rm -f /tmp/.malo-tier.$$
else
    mv /tmp/.malo-tier.$$ "$OUT" ; chmod 644 "$OUT"
    echo "  wrote $OUT (first run or tier change — malo-llama picks it up on (re)start)"
fi
