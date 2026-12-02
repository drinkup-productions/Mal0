#!/bin/sh
# Convert the trained PEFT adapter into llama.cpp GGUF for the phone body.
# Output lands where malo_bundle.py already looks: lora/malo-lora.gguf in the bundle.
#   usage: scripts/lora_export.sh [adapter_dir]
#     default: the newest checkpoint dir in ~/MalOAvatar/lora/adapter
#              (falls back to the root dir if it carries safetensors itself)
set -e
V=$HOME/MalOAvatar/lora/venv/bin/python
ROOT=$HOME/MalOAvatar/lora/adapter

if [ -n "${1:-}" ]; then
    ADAPTER=$1
else
    ADAPTER=$(ls -d "$ROOT"/checkpoint-* 2>/dev/null | sort -t- -k2 -n | tail -1)
    if [ -z "$ADAPTER" ]; then
        if [ -f "$ROOT/adapter_model.safetensors" ]; then
            ADAPTER=$ROOT
        else
            echo "no checkpoint or adapter_model.safetensors found in $ROOT" >&2
            exit 1
        fi
    fi
fi

[ -f "$ADAPTER/adapter_model.safetensors" ] || { echo "no adapter_model.safetensors in $ADAPTER (training done?)"; exit 1; }

OUT="$ROOT/malo-lora.gguf"
"$V" "$HOME/tools/llama.cpp/convert_lora_to_gguf.py" "$ADAPTER" \
    --base "$HOME/MalOAvatar/lora/base/Qwen3-1.7B" \
    --outfile "$OUT" --outtype f16
ls -la "$OUT"
echo "next: malo_bundle.py stage && carry to phone (bundle carries lora/ automatically)"
