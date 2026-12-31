#!/usr/bin/env bash
# (CATONIX) cat_fight_test.cpp: CATONIX the cat on made-up title memory (Linux; needs clang++).
set -euo pipefail
cd "$(dirname "$0")/.."
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
${CXX:-clang++} -std=c++23 -O1 -g -w -Iruntime/include -Iruntime/src tests/cat_fight_test.cpp -c -o "$W/t.o"
${CXX:-clang++} "$W/t.o" -no-pie -Wl,--unresolved-symbols=ignore-all -lz -lpthread -o "$W/t"
"$W/t"
