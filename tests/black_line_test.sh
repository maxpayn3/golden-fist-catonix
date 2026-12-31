#!/bin/sh
# The cat's black line casts no shadow: his model made as on the phone (made-up donor), then black_line_test.cpp on it.
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
(cd "$here/tools/characters" && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$here/tools/characters:$here/tools/characters/tests" "${PYTHON:-python3}" - "$out" <<'PY'
import sys, types
import numpy as np
try:
    import PIL.Image
except ImportError:                      # not needed: the shape is what counts
    sys.modules['PIL'] = pil = types.ModuleType('PIL')
    sys.modules['PIL.Image'] = pil.Image = types.ModuleType('PIL.Image')
import test_tekken3_body as made_up
from ttt2char.own import body
from ttt2char.ttt2 import bone
body.picture = lambda costume: np.full((64, 64, 4), 255, np.uint8)
f = body.fit(made_up.donor_skeleton(), log=lambda s: None)
nud, _ = body.convert(f, {'skin': made_up.template()['skin']}, code='ctx', log=print)
open(sys.argv[1] + '/ctx.nud', 'wb').write(nud)
open(sys.argv[1] + '/ctx.bon', 'wb').write(bone.write(f.skel))
PY
)
${CC:-cc} -O2 -c "$here/tools/characters/ttt2char/convert/decimate.c" -o "$out/decimate.o"
${CXX:-c++} -std=c++20 -O2 -Wall -Wextra -I "$here/runtime/src" "$here/tests/black_line_test.cpp" \
    "$here/runtime/src/title/fighter_detail.cpp" "$here/runtime/src/host/display_settings.cpp" "$out/decimate.o" -o "$out/test" -lm -lpthread
"$out/test" "$out/ctx.nud" "$out/ctx.bon"
