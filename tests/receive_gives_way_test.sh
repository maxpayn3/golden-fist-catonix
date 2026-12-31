#!/usr/bin/env bash
# (CATONIX) receive_gives_way_test.cpp: the runtime's threads, mutexes and sockets (Linux; needs clang++).
set -euo pipefail
cd "$(dirname "$0")/.."
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
C="${CXX:-clang++} -std=c++23 -O1 -g -w -Iruntime/include -Iruntime/src"
$C tests/receive_gives_way_test.cpp -c -o "$W/t.o" &
$C runtime/src/os/thread.cpp -c -o "$W/thread.o" &
$C runtime/src/os/sync.cpp -c -o "$W/sync.o" &
$C runtime/src/exports.cpp -c -o "$W/exports.o" &
wait
${CXX:-clang++} "$W"/*.o -no-pie -Wl,--unresolved-symbols=ignore-all -lpthread -o "$W/t"
timeout 60 "$W/t"
