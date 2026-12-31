#!/bin/sh
# (CATONIX) renderer_copies_test both ways: guest memory shared with the GPU, and copied for it. $1: the program.
set -e
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
export HOME="$d"
for way in import copy copy,streamout copy,sets refuse refuse-late; do
  case $way in import) TTT2_GPU_MEMORY=import "$1" 30 > "$d/$way" 2> "$d/err" ;; *) TTT2_GPU_FORCE=$way "$1" 30 > "$d/$way" 2> "$d/err" ;; esac \
    || { cat "$d/err"; exit 1; }
  cmp "$d/import" "$d/$way" || { echo "renderer copies: $way draws otherwise"; exit 1; }
done
echo "renderer copies: ALL OK ($(wc -l < "$d/import") frames, 6 ways)"
