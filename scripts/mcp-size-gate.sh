#!/usr/bin/env bash
set -euo pipefail
repo=${REPO:-/home/boi/.hermes/src/cu-unleashed}
elf=$repo/firmware/objects/application.out
[ -f "$elf" ] || { echo "build first"; exit 2; }
read -r text data bss _ < <(arm-none-eabi-size "$elf" | awk 'NR==2 {print $1, $2, $3}')
ram=$((data + bss))
base=${BASE:-$repo/.cache/mcp/dev-size-baseline}
if [ -f "$base" ]; then
  read -r base_text base_ram < "$base"
  echo "dev size: text +$((text - base_text)), RAM +$((ram - base_ram))"
  [ $((text - base_text)) -le 8192 ] || { echo "flash over budget"; exit 1; }
  [ $((ram - base_ram)) -le 1536 ] || { echo "RAM over budget"; exit 1; }
else
  echo "$text $ram" > "$base"
  echo "recorded baseline text=$text ram=$ram"
fi
