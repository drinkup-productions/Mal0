#!/bin/sh
# Convert the trained PEFT adapter into llama.cpp GGUF for the phone body.
# Output lands where malo_bundle.py already looks: lora/malo-lora.gguf in the bundle.
#   usage: scripts/lora_export.sh [adapter_dir]     (default ~/MalOAvatar/lora/adapter)
set -e
V=$HOME/MalOAvatar/lora/venv/bin/python
ADAPTER=${1:-$HOME/MalOAvatar/lora/adapter}
OUT="$HOME/MalOAvatar/lora/adapter/malo-lora.gguf"
[ -f "$ADAPTER/adapter_model.safetensors" ] || { echo "no adapter_model.safetensors in $ADAPTER (training done?)"; exit 1; }
"$V" "$HOME/tools/llama.cpp/convert_lora_to_gguf.py" "$ADAPTER" \
    --base "$HOME/MalOAvatar/lora/base/Qwen3-1.7B" \
    --outfile "$OUT" --outtype f16
ls -la "$OUT"
echo "next: malo_bundle.py stage && carry to phone (bundle carries lora/ automatically)"
