"""(CATONIX) The app's pack maker tested as an ARM64 program under qemu-aarch64-static (run.sh says how): on made-up disc
images and a made-up game only, nothing of Tekken 3 or of Tekken Tag Tournament 2.

    every import   the importer's modules, and all they import, are in the program
    unit tests     the importer's own Tekken 3 tests in the program's Python, on two very different processors (a
                   Cortex-A53's plain ARMv8.0 and qemu's newest), whose every intermediate result must be the same bit
                   for bit: two phones make the same pack
    disc images    what the launcher asks and the player reads: a .cue with its .bin files, one track's .bin, an .iso, a
                   .cue alone, another game or release, a changed or cut image, no image at all
    the .wua       the game's archives read from it as from an installed folder
    adding         a disc image that turns out wrong while a fighter is made leaves nothing behind and says why; Cancel
"""
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
TESTS = os.path.join(REPO, 'tools', 'characters', 'tests')
sys.path[:0] = [os.path.join(REPO, 'tools', 'android'), TESTS]

import python_zip                                           # noqa: E402

# (qemu's own quick pointer signing for its newest: the real one's numbers take it most of its time, and no result holds them)
PROCESSORS = ('cortex-a53', 'max,pauth-impdef=on')
QEMU = shutil.which('qemu-aarch64-static') or 'qemu-aarch64'    # (newer Ubuntu: the package qemu-user)
# (they start this Python as a program of its own: the app has none to start)
NOT_HERE = ('test_needs_no_numpy', 'test_look_argument',
            # (their made-up clip must dip a toe: it does with numpy's own random numbers, not with on_phone_python's)
            'test_toes_on_the_floor', 'test_raw_clips',
            # (the same of a hiss in noise; Tekken 7's own; a source file found beside the modules, here in a zip)
            'test_the_last_word_starts_at_its_hiss', 'test_lzma_container', 'test_cells_as_the_port',
            # (tools/characters/try_fighters.py's in a terminal, not the app's: test_app makes the same fighter)
            'test_trial')

failed = []


def check(ok, what, more=''):
    print('%s %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok or not more else '\n' + more), flush=True)
    if not ok:
        failed.append(what)


def modules_of(program):
    return os.environ.get('TTT2_PACKMAKER_ZIP') or program


def test_zip(program, target):
    """The program's modules with the tests' in place of ttt2_phone (kept as ttt2_phone_app), and unittest."""
    import unittest
    with zipfile.ZipFile(modules_of(program)) as a, zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as b:
        for name in a.namelist():
            if name != 'ttt2_phone.pyc':
                b.writestr(name, a.read(name))
        b.writestr('ttt2_phone_app.pyc', a.read('ttt2_phone.pyc'))
        b.writestr('ttt2_phone.pyc', python_zip.pyc('ttt2_phone.py', os.path.join(HERE, 'on_phone_python.py')))
        for name, path in python_zip.files(os.path.dirname(unittest.__file__), prefix='unittest/').items():
            b.writestr(name[:-3] + '.pyc', python_zip.pyc(name, path))


class Program:
    def __init__(self, program, work):
        self.program, self.work = os.path.abspath(program), work
        self.zip = os.path.join(work, 'test.zip')
        test_zip(program, self.zip)

    def start(self, *args, cpu='cortex-a53', tests=True, **kwargs):
        env = dict(os.environ, TMPDIR=os.path.join(self.work, 'tmp'), TTT2_TEXT_LANGUAGE='en')
        os.makedirs(env['TMPDIR'], exist_ok=True)
        if tests:
            env['TTT2_PACKMAKER_ZIP'] = self.zip
        return subprocess.Popen([QEMU, '-cpu', cpu, self.program] + [str(a) for a in args],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, **kwargs)

    def run(self, *args, **kwargs):
        """-> (its exit code, what it said)"""
        p = self.start(*args, **kwargs)
        try:
            said = p.communicate(timeout=1800)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            said = p.communicate()[0] + '\n(ended after 1800 s)'
        return p.returncode, said


def units(program):
    # (the cat's first: the whole of his making as the app does it, the longest)
    names = ['test_catonix.py'] + sorted(n for n in os.listdir(TESTS) if re.fullmatch(r'test_tekken3_\w+\.py', n)) + [
        'test_%s.py' % n for n in ('animation_encode', 'art_sources', 'bounds', 'fighter_phases', 'formats', 'itemdb',
                                   'model', 'movelist_rows', 'namecall', 'packs', 'particles', 'retarget', 'shared_step',
                                   'tagsystem')]

    def one(job):
        name, cpu = job
        return job, program.run('check', TESTS, name, *('-' + n for n in NOT_HERE), cpu=cpu)
    said, total = {}, 0
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        for job, (code, text) in pool.map(one, [(n, c) for n in names for c in PROCESSORS]):
            said[job] = re.search(r'(\d+) tests, .*', text)
            if code or not said[job]:
                check(False, '%s on %s' % job, text[-3000:])
    for name in names:
        a, b = (said[name, c] for c in PROCESSORS)
        if a and b:
            total += int(a.group(1))
            check(a.group() == b.group(), '%s: the same on both processors: %s' % (name, a.group()), b.group())
    check(total > 400, '%d tests of the importer in the program\'s Python' % total)


def discs(program):
    import test_tekken3_disc as made
    folder = os.path.join(program.work, 'discs')
    os.makedirs(folder)

    def write(name, data):
        with open(os.path.join(folder, name), 'wb') as f:
            f.write(data)
        return name

    # The player's: a .cue naming three .bin files, a data track and two of audio.
    data = made.raw(made.iso9660(made.game_files()))
    track = write('Fighter 3 (Track 1).bin', data)
    audio = [write('Fighter 3 (Track %d).bin' % n, bytes((n * 37 + i) % 251 for i in range(2352)) * 40) for n in (2, 3)]
    cue = write('Fighter 3.cue', ''.join(
        'FILE "%s" BINARY\r\n  TRACK %02d %s\r\n    INDEX 01 00:00:00\r\n' % (n, i + 1, 'AUDIO' if i else 'MODE2/2352')
        for i, n in enumerate([track] + audio)).encode())
    iso = write('plain.iso', made.iso9660(made.game_files()))
    one = write('one.bin', data + b'\0' * 2352 * 40)
    pins = os.path.join(program.work, 'pins.json')
    with open(pins, 'w') as f:
        json.dump(made.pinned(), f)

    def ask(*names, pinned=True, before=()):
        """The program's answer about the files, each an open file it inherits, as the app starts it."""
        fds = [os.open(os.path.join(folder, n), os.O_RDONLY) for n in names]
        args = []
        for n, fd in zip(names, fds):
            args += ['--disc', n, '/proc/self/fd/%d' % fd]
        code, said = program.run('check', *(('pinned', pins) if pinned else ()), *args, tests=pinned, pass_fds=fds)
        for fd in fds:
            os.close(fd)
        try:
            return json.loads(said.splitlines()[-1]) if code == 0 else {'code': code, 'said': said}
        except (ValueError, IndexError):
            return {'said': said}

    def accepted(what, *names, path):
        r = ask(*names)
        check(r.get('found') is True and r['path'] == path and not r['error'], 'taken: ' + what, str(r))

    def refused(what, kind, words, *names, pinned=True):
        r = ask(*names, pinned=pinned)
        ok = r.get('found') is False and r['kind'] == kind and all(w in r['error'] for w in words)
        log = ' '.join(r.get('log', []))
        ok = ok and all(n in log for n in names) and '/tmp' not in str(r) and '/proc' not in str(r)
        check(ok, 'refused: %s: "%s"' % (what, r.get('error')), json.dumps(r, indent=1))
        return r

    accepted('the .cue and its three .bin files', cue, track, *audio, path=cue)
    accepted('the same, chosen in another order', audio[1], track, cue, audio[0], path=cue)
    accepted('the .cue and its first track only', cue, track, path=cue)
    accepted('track 1 alone', track, path=track)
    accepted('the three .bin files without the .cue', audio[0], audio[1], track, path=track)
    accepted('one .bin of all tracks', one, path=one)
    accepted('an .iso', iso, path=iso)
    refused('the .cue alone', 'cue_alone', [track, cue], cue)
    refused('the .cue with the wrong track', 'cue_alone', [track, cue], cue, audio[0])
    refused('an audio track alone', 'audio', [audio[0], 'Track 1'], audio[0])
    refused('both audio tracks', 'audio', [audio[0], 'Track 1'], *audio)
    refused('a picture', 'not_cd', ['SCES-01237'], write('cat.bin', b'\x89PNG\r\n' + bytes(5000)))
    refused('an empty file', 'not_cd', ['SCES-01237'], write('nothing.bin', b''))
    refused('a zip', 'packed', ['SCES-01237'], write('disc.zip', b'PK\x03\x04' + bytes(4000)))
    refused('another game', 'other_game', ['SCES-01237'], write('other.bin', made.raw(made.iso9660(
        {'/SYSTEM.CNF': b'BOOT = cdrom:\\OTHER.EXE;1\r\n', '/OTHER.EXE': b'x' * 3000}, volume='OTHER'))))
    refused('another release', 'other_release', ['SLUS_004.02', 'SCES-01237'], write('usa.bin', made.raw(made.iso9660(
        made.game_files(cnf=b'BOOT = cdrom:\\TEKKEN3\\SLUS_004.02;1\r\n')))))
    changed = bytearray(made.EXE_DATA)
    changed[0x900] ^= 1
    r = refused('a changed one', 'modified', ['SCES-01237'], write('patched.bin', made.raw(made.iso9660(
        made.game_files(exe=bytes(changed))))))
    check(hashlib.sha1(changed).hexdigest() in ' '.join(r.get('log', [])), 'its log has the changed file\'s SHA-1')
    refused('one cut short', 'partial', ['SCES-01237'], write('cut.bin', data[:len(data) // 2 + 1000]))
    # (The real pins: a made-up disc is never taken for the real one.)
    refused('a made-up disc by the app itself', 'modified', ['SCES-01237'], track, pinned=False)
    return folder, track, pins


def made_up_game(program):
    """An installed folder with a few made-up archive entries, and the same as a .wua."""
    import struct
    sys.path.insert(0, os.path.dirname(TESTS))
    from ttt2char.ttt2 import archive
    game = os.path.join(program.work, 'game')
    os.makedirs(os.path.join(game, 'content', 'hdd'))
    os.makedirs(os.path.join(game, 'code'))
    entries = {'made/up_%d.xml' % n: bytes((n * 7 + i) % 256 for i in range(100 + 37000 * n)) for n in range(5)}
    for k, names in enumerate((sorted(entries)[:3], sorted(entries)[2:])):
        payload, offsets, table = bytearray(), [], []
        for name in names:
            key = archive.key_of(name)
            stored = archive.pack(entries[name] + bytes([k]), key)
            tail = len(stored) % 16
            offsets.append(len(payload) | tail)
            table.append((key, 0))
            payload += stored + bytes(-len(stored) % 16)
        offsets.append(len(payload))
        index = [(b'ofsi', b''.join(struct.pack('>II', *t) for t in table)),
                 (b'ofsd', struct.pack('>%dI' % len(offsets), *offsets))]
        with open(os.path.join(game, 'content', 'hdd', 'data%03d.ofs' % k), 'wb') as f:
            f.write(b''.join(struct.pack('>I4s', 8 + len(d), t) + d for t, d in index))
        with open(os.path.join(game, 'content', 'hdd', 'data%03d.bin' % k), 'wb') as f:
            f.write(bytes(archive.PAYLOAD) + payload)
    body = b'a made-up section' * 50
    section = struct.pack('>10I', 0, 1, 2, 0x02000000, 52 + 40, len(body), 0, 0, 4, 0)
    elf = bytearray(52)
    elf[:4] = b'\x7fELF'
    struct.pack_into('>I', elf, 32, 52)
    struct.pack_into('>H', elf, 48, 1)
    with open(os.path.join(game, 'code', 'Tekken.rpx'), 'wb') as f:
        f.write(bytes(elf) + section + body)
    maker, wua = os.path.join(program.work, 'make_wua'), os.path.join(program.work, 'game.wua')
    z = os.path.join(REPO, 'third_party', 'ZArchive')
    sha = maker + '-sha.o'
    subprocess.run(['gcc', '-O1', '-w', '-c', os.path.join(z, 'src', 'sha_256.c'), '-o', sha], check=True)
    subprocess.run(['g++', '-std=c++20', '-O1', '-w', '-include', 'cstdlib', '-I' + os.path.join(z, 'include'),
                    os.path.join(HERE, 'make_wua.cpp'), os.path.join(z, 'src', 'zarchivewriter.cpp'), sha, '-lzstd', '-o',
                    maker], check=True)
    # (as the player's .wua holds it: the title's folder, named by its id and version)
    title = os.path.join(program.work, 'wua', '000500001010ed00_v0')
    shutil.copytree(game, title)
    subprocess.run([maker, os.path.dirname(title), wua], check=True)
    return game, wua


def adding(program, folder, track, pins, wua):
    """A fighter asked for from a made-up disc: it passes the check (its pins are the test's) but holds no fighter, so
    making him fails: said in one @error line, nothing left in the characters folder."""
    out = os.path.join(program.work, 'packs')

    def add(*more, **kwargs):
        fds = [os.open(p, os.O_RDONLY) for p in (os.path.join(folder, track), wua)]
        p = program.start('check', 'pinned', pins, 'add', 'gon', '--disc', track, '/proc/self/fd/%d' % fds[0],
                          '--game', '/proc/self/fd/%d' % fds[1], '--out', out, *more, pass_fds=fds, **kwargs)
        for fd in fds:
            os.close(fd)
        return p
    p = add()
    said = p.communicate(timeout=300)[0]
    errors = [line for line in said.splitlines() if line.startswith('@error ')]
    left = [os.path.join(r, n) for r, _, names in os.walk(out) for n in names]
    check(p.returncode == 1 and len(errors) == 1 and not left and '@step fighter gon 1 1' in said and
          'sectors, mode 2' in said.replace('raw sectors, ', 'sectors, '),
          'a wrong disc found out while adding: ' + ' '.join(errors), said + '\n'.join(left))
    left = os.listdir(os.path.join(program.work, 'tmp'))
    check(not left, 'no working files are left', ' '.join(left))
    p = add()
    for line in p.stdout:
        if line.startswith('@step'):
            p.send_signal(signal.SIGTERM)
            break
    said = p.communicate(timeout=300)[0]
    check(p.returncode in (143, 1) and '@done' not in said, 'Cancel while adding: ends with %d' % p.returncode, said)


def main():
    program_file = sys.argv[1]
    work = tempfile.mkdtemp(prefix='packmaker-')
    try:
        program = Program(program_file, work)
        code, said = program.run('check', 'imports')
        check(code == 0, 'every module of the importer and all it imports: ' + said.strip().split('\n')[0], said)
        folder, track, pins = discs(program)
        game, wua = made_up_game(program)
        code, said = program.run('check', 'wua', game, wua)
        check(code == 0, 'the game read from a .wua as from its folder: ' + said.strip(), said)
        adding(program, folder, track, pins, wua)
        if '--no-units' not in sys.argv:
            units(program)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print('\n%s' % ('ALL OK' if not failed else '%d FAILED: %s' % (len(failed), '; '.join(failed))))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
