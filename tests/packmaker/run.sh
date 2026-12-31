#!/usr/bin/env bash
# (CATONIX) The tests of the app's pack maker (launcher/fighters/packmaker.cpp) as an ARM64 program on a PC: run.py.
#   tests/packmaker/run.sh PROGRAM [--no-units]
#     PROGRAM  the pack maker with its modules at its end (tools/android/build.sh: BUILD/libttt2-packmaker-app.so), or
#              tests/packmaker/CMakeLists.txt's ttt2-packmaker with $TTT2_PACKMAKER_ZIP naming the modules' zip
# Needs qemu-user (or qemu-user-static), Python 3.13 (PYTHON) with numpy; g++ and libzstd-dev for the .wua's test. Made-up discs only.
set -euo pipefail
exec "${PYTHON:-python3.13}" "$(dirname "$0")/run.py" "$@"
