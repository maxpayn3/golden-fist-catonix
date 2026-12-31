#!/bin/sh
# (CATONIX) renderer_copies_test's frames with shaders compiled in the background (as phones have them) against
# compiled at once. $1: the program. The stream-out is the same in every frame; a picture may lack a new thing for a
# few frames, and is the same again after that; also where the driver refuses the first ways to make a pipeline.
set -e
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
run() { mkdir -p "$d/$1"; name=$1; shift; env HOME="$d/$name" "$@" > "$d/$name.txt" 2> "$d/$name.err" || { cat "$d/$name.err"; exit 1; }; }
run once TEST_NEW_THINGS=1 "$1" 60
run later TEST_NEW_THINGS=1 TEST_ASYNC_SHADERS=1 "$1" 60
run spared_once TEST_NEW_THINGS=1 TTT2_KEEP_SPEED=3 "$1" 60
run spared TEST_NEW_THINGS=1 TEST_ASYNC_SHADERS=1 TTT2_KEEP_SPEED=3 TTT2_PIPELINE_FAIL=3 "$1" 60
run refused TEST_NEW_THINGS=1 TEST_ASYNC_SHADERS=1 TTT2_PIPELINE_FAIL=3 "$1" 60
# (The ways for an older compiler, each alone; and the start after that, which knows them.)
run older TEST_NEW_THINGS=1 TEST_ASYNC_SHADERS=1 TTT2_PIPELINE_FAIL=8 "$1" 60
run simple TEST_NEW_THINGS=1 TEST_ASYNC_SHADERS=1 TTT2_PIPELINE_FAIL=9 "$1" 60
grep -q "as the SPIR-V of older drivers, with its kill" "$d/older.err" || { echo "renderer background: not made as asked"; exit 1; }
grep -q "inputs and helpers at their simplest" "$d/simple.err" || { echo "renderer background: not made as asked"; exit 1; }
mkdir -p "$d/again" && cp -r "$d/simple/.cache" "$d/again/"
run again TEST_NEW_THINGS=1 TEST_ASYNC_SHADERS=1 TTT2_PIPELINE_FAIL=9 "$1" 60
! grep -q "the driver refuses" "$d/again.err" || { echo "renderer background: asked again"; exit 1; }
for b in later refused spared older simple again; do
  a=once; [ $b = spared ] && a=spared_once
  grep -q "shaders compile in the background" "$d/$b.err" || { echo "renderer background: not on"; exit 1; }
  paste -d' ' "$d/$a.txt" "$d/$b.txt" | awk -v b=$b '
    { if ($6 != $12) { print "frame " $2 ": other stream-out"; bad = 1 }
      if ($4 != $10) { ++late; last = NR } }
    END { if (bad || NR != 60 || last < 21 || last > 40) { print "renderer background (" b "): WRONG, last other picture " last; exit 1 }
          print "renderer background (" b "): ALL OK, " NR " frames, " late + 0 " with something still to come" }'
done
