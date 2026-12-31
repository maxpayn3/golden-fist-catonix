#!/usr/bin/env python3
"""(CATONIX) Compile present.cpp's screen-turning shaders with glslangValidator for Vulkan 1.3: the game compiles them
on the phone at its start (shaderc), where an error would stop it."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(sys.argv[1]).read_text()
shaders = {"kTurnShader": "comp", "kScaleShader": "comp", "kTurnVertexShader": "vert", "kTurnFragmentShader": "frag"}
failed = False
with tempfile.TemporaryDirectory() as tmp:
    for name, stage in shaders.items():
        m = re.search(r'constexpr const char\* %s = R"\((.*?)\)";' % name, source, re.S)
        if not m:
            print("error: no %s in %s" % (name, sys.argv[1]))
            failed = True
            continue
        f = Path(tmp) / ("%s.%s" % (name, stage))
        f.write_text(m.group(1))
        r = subprocess.run(["glslangValidator", "--target-env", "vulkan1.3", "-o", str(f) + ".spv", str(f)],
                           capture_output=True, text=True)
        print("%s (%s): %s" % (name, stage, "ok" if r.returncode == 0 else "FAILED"))
        if r.returncode != 0:
            print(r.stdout + r.stderr)
            failed = True
sys.exit(1 if failed else 0)
