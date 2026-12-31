#!/bin/sh
# (CATONIX) renderer_copies_test's frames with every third one spared (vulkan/keep_speed.h, TTT2_KEEP_SPEED=3) against
# all of them drawn. $1: the program. Every frame leaves the same stream-out in memory; a spared one's picture is the
# frame before's, every other frame's its own. Then the same with a scene whose width changes every ten frames
# (vulkan/steady.h): a spared frame draws it only when it has just changed.
set -e
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
for way in import copy; do
  for k in 0 3; do
    mkdir -p "$d/$k"
    HOME="$d/$k" TEST_SPARED=1 TTT2_GPU_MEMORY=$way TTT2_KEEP_SPEED=$k "$1" 60 > "$d/$k.txt" 2> "$d/err" || { cat "$d/err"; exit 1; }
  done
  paste -d' ' "$d/0.txt" "$d/3.txt" | awk -v way=$way '
    { frame = $2 + 0; if ($6 != $12) { print "frame " frame ": other stream-out"; bad = 1 }
      if ($4 != $10) { if (frame % 3 == 0 && $10 == before) ++spared; else { print "frame " frame ": another picture"; bad = 1 } }
      before = $4 }
    END { if (bad || spared < 9) { print "renderer spared (" way "): WRONG, " spared " frames spared"; exit 1 }
          print "renderer spared (" way "): ALL OK, " NR " frames, " spared " spared" }'
done
HOME="$d/0" TEST_SPARED=1 TEST_WIDTHS=10 TTT2_KEEP_SPEED=0 "$1" 120 > "$d/0.txt" 2> "$d/err" || { cat "$d/err"; exit 1; }
HOME="$d/3" TEST_SPARED=1 TEST_WIDTHS=10 TTT2_KEEP_SPEED=3 "$1" 120 > "$d/3.txt" 2> "$d/err" || { cat "$d/err"; exit 1; }
paste -d' ' "$d/0.txt" "$d/3.txt" | awk '
  { frame = $2 + 0; if ($6 != $12) { print "frame " frame ": other stream-out"; bad = 1 }
    if ($4 != $10) { if (frame % 3 == 0 && $10 == before && frame % 10 != 0) ++spared; else { print "frame " frame ": another picture"; bad = 1 } }
    before = $4 }
  END { if (bad || spared < 24) { print "renderer spared, widths: WRONG, " spared + 0 " frames spared"; exit 1 }
        print "renderer spared, widths: ALL OK, " NR " frames, " spared " spared" }'
