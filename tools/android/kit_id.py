#!/usr/bin/env python3
"""The build kit's identity from what is in it (CATONIX).

The game program a phone builds depends on the kit's files (the runtime's archives, the headers, the sysroot,
kit.ini's lines) and on the programs that build it (cafe-recomp, the compiler). Its version used to be the
launcher's version and the repository's commit, so every new APK asked for a new build of the game, even when
only the launcher's look had changed. The kit's version is now the launcher's version and a digest of those
files: an APK whose kit is the same, file for file, leaves the installed game as it is.

usage: tools/android/kit_id.py KIT_FOLDER LAUNCHER_VERSION [PROGRAM...]
prints three lines:
  the kit's files' digest (SHA-256, hex): the folder alone, as the app can check an unpacked kit on the phone
  the kit's version: LAUNCHER_VERSION-<12 hex>, from the files' digest and the programs' (cafe-recomp, the compiler)
  what the game's code is compiled with (16 hex): the programs, kit.ini's compile lines and the files the compiler
    reads (as launcher/builder/src/compile_key.h has it). While it stays the same a phone's update only links the game
    again, a minute; a new one costs every phone one to two hours. So tools/android/game_compile.txt names the one
    the phones have, and check_apk.py refuses an APK with another until that file is changed on purpose.

What is left out, the same here and on the phone (launcher/app/backend_android.cpp, kit_files_digest):
VERSION and the app's .unpacked stamp, and kit.ini's "version =" line (they name the version, they are not what
builds). Each file counts as its path (from the kit's folder, '/' between names), a 0 byte, its size (8 bytes,
little-endian) and its bytes, in the order of the paths' bytes.
"""
import hashlib
import os
import re
import sys

SKIPPED = {"VERSION", ".unpacked"}


def normalised(path, data):
    if path == "kit.ini":
        data = b"\n".join(l for l in data.split(b"\n") if not (b"=" in l and l.split(b"=", 1)[0].strip() == b"version"))
    return data


def files_digest(kit):
    paths = []
    for root, dirs, files in os.walk(kit):
        for name in files:
            full = os.path.join(root, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, kit).replace(os.sep, "/")
            if rel not in SKIPPED:
                paths.append(rel)
    paths.sort(key=lambda p: p.encode("utf-8"))
    h = hashlib.sha256()
    for rel in paths:
        with open(os.path.join(kit, rel), "rb") as f:
            data = normalised(rel, f.read())
        h.update(rel.encode("utf-8") + b"\0" + len(data).to_bytes(8, "little"))
        h.update(data)
    return h.hexdigest(), len(paths)


def headers_read(kit):
    """The headers of include/ the generated code reads (compile_key.h: headers_read)."""
    out, wanted = set(), ["include/cafe/ppc_ops.h", "include/cafe/generated.h"]
    while wanted:
        rel = wanted.pop()
        path = os.path.join(kit, rel)
        if rel in out or not os.path.isfile(path):
            continue
        out.add(rel)
        with open(path, encoding="utf-8") as f:
            wanted += ["include/" + h for h in re.findall(r'^[ \t]*#[ \t]*include[ \t]*["<](cafe/[^">]+)[">]', f.read(), re.M)]
    return out


def compile_digest(kit, programs):
    """`programs`: name -> SHA-256 (hex)."""
    headers = headers_read(kit)
    h = hashlib.sha256()
    for name in sorted(programs):
        h.update(("program %s %s\n" % (name, programs[name])).encode())
    with open(os.path.join(kit, "kit.ini"), encoding="utf-8") as f:
        for line in f:
            if "=" in line and line.split("=", 1)[0].strip() in ("compiler_name", "compile", "ordered", "ordered_ldapr"):
                h.update(line.strip().encode() + b"\n")
    files = list(headers)
    for part in ("clang", "sysroot"):
        for root, dirs, names in os.walk(os.path.join(kit, part)):
            for name in names:
                full = os.path.join(root, name)
                if os.path.isfile(full) and not os.path.islink(full):
                    files.append(os.path.relpath(full, kit).replace(os.sep, "/"))
    for rel in sorted(files):
        with open(os.path.join(kit, rel), "rb") as f:
            h.update(("file %s %s\n" % (rel, hashlib.sha256(f.read()).hexdigest())).encode())
    return h.hexdigest()[:16]


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    kit, launcher_version, programs = sys.argv[1], sys.argv[2], sys.argv[3:]
    digest, count = files_digest(kit)
    whole = hashlib.sha256(digest.encode())
    shas = {}
    for program in programs:
        with open(program, "rb") as f:
            shas[os.path.basename(program)] = hashlib.sha256(f.read()).hexdigest()
        whole.update(os.path.basename(program).encode() + b"\0" + shas[os.path.basename(program)].encode())
    print(digest)
    print("%s-%s" % (launcher_version, whole.hexdigest()[:12]))
    print(compile_digest(kit, shas))
    print("kit_id: %d files, digest %s" % (count, digest), file=sys.stderr)


if __name__ == "__main__":
    main()
