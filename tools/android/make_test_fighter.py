#!/usr/bin/env python3
"""The CATONIX test fighter file: catonix-test.fighters (CATONIX).

A file of fighters, as the launcher's importer reads one (launcher/fighters/fighter_file.cpp), that holds one fighter
made only of placeholder text: no game's data at all, nothing from Tekken or any other game. It checks on a phone
that importing a file works and that the game finds what was imported:

- the launcher's importer reads and checks the file, unpacks the fighter into the characters folder (zzt) and says
  where in its log (Settings > Launcher > Share the fighters' log);
- the game, at its start, says in its log "test fighter found in ..." and leaves it out of the roster
  (runtime/src/title/roster.cpp), as it has nothing a fighter needs.

usage: tools/android/make_test_fighter.py OUT.fighters
"""
import hashlib
import json
import sys
import zipfile

CODE = "zzt"           # (fighter_file.h kTestCode: no fighter's code)
PLACE = 127            # (the last of packs::kMaxFighters places)
PACK_FORMAT = 1        # (packs::kPackFormat)
ENDS = [".xml", ".nud", ".nut", ".bon", ".moveset", ".motion"]  # (packs::kFiles: every pack has these)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = sys.argv[1]
    ini = ("# CATONIX test fighter: placeholder files only, no game's data.\n"
           "code = %s\ndonor = none\nslot = %d\nformat = %d\nrevision = 1\ntest = 1\n" % (CODE, PLACE, PACK_FORMAT))
    files = {"character.ini": ini.encode()}
    for end in ENDS:
        files[CODE + end] = ("CATONIX test fighter placeholder (%s): not a game file.\n" % end).encode()
    listed = {name: [len(data), hashlib.sha256(data).hexdigest()] for name, data in files.items()}
    manifest = {
        "kind": "golden-fist-fighters",
        "version": 1,
        "pack_format": PACK_FORMAT,
        "launcher": "CATONIX test",
        "date": "2026-12-21",
        "fighters": [{
            "code": CODE, "place": PLACE, "revision": 1, "format": PACK_FORMAT, "donor": "none",
            "display": "CATONIX test fighter", "test": True, "files": listed,
        }],
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name, data):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 21, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
        put("manifest.json", json.dumps(manifest, indent=1).encode())
        for name, data in files.items():
            put("packs/%s/%s" % (CODE, name), data)
    print(out)


if __name__ == "__main__":
    main()
