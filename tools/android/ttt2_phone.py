"""(CATONIX) The added fighters' importer (tools/characters/ttt2char) as the app runs it on a phone, for the fighters
made there: from the player's own disc image (Gon, from Tekken 3), or from the player's game alone (CATONIX the cat). launcher/fighters/packmaker.cpp starts it in a
program with Python, numpy and Pillow built in (tools/android/python.sh); what is made and how is the importer's own,
unchanged. Here is only what a phone has instead of a PC:

    the game      read from the player's .wua where it is (Archives and Rpx over the program's _ttt2game module), as the
                  app never unpacks it; a folder (tests) as on a PC
    the disc      the files the player chose in Android's file picker, each an open file with the name it has there: a
                  .cue and its .bin files, one .bin or an .iso. They are put side by side under their names, so that a
                  .cue finds its .bin as in a folder. Android gives the app only the files chosen, never the ones beside
                  them, so a .cue chosen alone is refused with the name of the file to choose with it.

    ttt2_phone.check(files)               -> what the launcher says of the files (a dict; one line of JSON)
    ttt2_phone.add(name, files, game, out) -> the fighter's pack in `out`, saying the launcher's progress lines

Nothing of the disc or the game goes to the log: names, sizes, and the digests of the two files checked.
"""
import builtins
import io
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import types
import zlib

import launcher_texts
from ttt2char import texts
from ttt2char.tekken3 import disc

texts._texts = launcher_texts               # (the launcher's catalogs, in this program's own zip)


def _catalog(code):
    """launcher_texts.catalog, its files read from the zip."""
    if code not in launcher_texts._catalogs:
        found = {}
        if code in launcher_texts.LANGUAGES and code != 'en':
            try:
                loader = launcher_texts.__spec__.loader
                data = loader.get_data(os.path.join(loader.archive, 'i18n', code + '.txt'))
                found = launcher_texts.parse_catalog(data.decode('utf-8'))[0]
            except (OSError, AttributeError, UnicodeDecodeError):
                pass
        launcher_texts._catalogs[code] = found
    return launcher_texts._catalogs[code]


launcher_texts.catalog = _catalog
tr = texts.tr


def say(*words):
    print('@' + ' '.join(str(w) for w in words).replace('\n', ' '), flush=True)


# ------------------------------------------------------------------------------------------------ the disc's files
class Inherited(io.RawIOBase):
    """An inherited open file read through its descriptor, with a position of its own. Opening /proc/self/fd/N again
    would ask for the file's permissions anew, which the app has not got: only the picker opened it (as
    runtime/src/android/descriptor_stream.h reads the .wua)."""

    def __init__(self, fd):
        self._fd, self._at = os.dup(fd), 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        self._at = offset + (0 if whence == 0 else self._at if whence == 1 else os.fstat(self._fd).st_size)
        return self._at

    def tell(self):
        return self._at

    def readinto(self, buffer):
        data = os.pread(self._fd, len(buffer), self._at)
        buffer[:len(data)] = data
        self._at += len(data)
        return len(data)

    def close(self):
        if not self.closed:
            os.close(self._fd)
        super().close()


def open_file(path, mode='r', *args, **kwargs):
    """open() for tekken3/disc.py: a link to an inherited file is read through its descriptor."""
    inherited = re.fullmatch(r'/proc/self/fd/(\d+)', os.readlink(path)) if os.path.islink(path) else None
    if inherited and mode == 'rb':
        return io.BufferedReader(Inherited(int(inherited.group(1))), 1 << 16)
    return builtins.open(path, mode, *args, **kwargs)


disc.open = open_file


class Disc:
    """The files the player chose, [(name, path)], side by side in a folder of links under their names. paths: what to
    read, in the order to try (a .cue first, then the largest file: the data track is). Close it when done."""

    def __init__(self, files):
        self.folder = tempfile.mkdtemp(prefix='disc-')
        self.files = []                     # [(name, link, size)]
        try:
            for name, path in files:
                name = os.path.basename(name.replace('\\', '/')).strip() or 'disc.bin'
                link = os.path.join(self.folder, name)
                n = 1
                while os.path.lexists(link):        # (the same name from two folders)
                    n += 1
                    link = os.path.join(self.folder, '%d-%s' % (n, name))
                os.symlink(path, link)
                self.files.append((name, link, os.stat(link).st_size))
        except OSError:
            self.close()
            raise
        cues = [f for f in self.files if f[0].lower().endswith('.cue')]
        others = sorted((f for f in self.files if f not in cues), key=lambda f: -f[2])
        self.paths = [f[1] for f in cues + others]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def named(self, text):
        """A message with the files' own names in place of the links' paths."""
        return text.replace(self.folder + os.sep, '') if text else text


def cue_tracks(path):
    """The files a .cue sheet names, in its order."""
    with open_file(path, 'rb') as f:
        text = f.read(disc.CUE_LIMIT).decode('latin1')
    found = [a or b for a, b in re.findall(r'^\s*FILE\s+(?:"([^"]*)"|(\S+))', text, re.I | re.M)]
    return [os.path.basename(n.replace('\\', '/')) for n in found]


def look(files):
    """(the path to read Tekken 3 from, or None; what disc.check says of it, its messages naming the player's files;
    what the log says). The first of the files that is the disc; when none is, the .cue's own refusal, else the
    largest file's."""
    first = None
    for path in files.paths:
        found = disc.check(path)
        if found['found']:
            return path, found
        if first is None:
            first = found
            if found['kind'] == 'not_cd' and path.lower().endswith('.bin') and os.stat(path).st_size and \
                    os.stat(path).st_size % disc.RAW == 0:
                first = dict(found, kind='audio')   # (whole CD sectors, none marked as data: one of its music tracks)
            if found['kind'] == 'cue' and path.lower().endswith('.cue'):
                # (Its first track's file not chosen with it: which one to choose.)
                try:
                    tracks = cue_tracks(path)
                except OSError:
                    tracks = []
                chosen = {name.lower() for name, _, _ in files.files}
                if tracks and tracks[0].lower() not in chosen:
                    first = dict(found, kind='cue_alone', why=tracks[0])
    return None, first or {'found': False, 'path': None, 'error': None, 'kind': 'none', 'why': None, 'title': None}


def refusal(found, files):
    """Why the files are refused, for the player, in the launcher's language, with what to choose instead."""
    kind, why = found['kind'], files.named(found.get('why') or '')
    path = files.named(found['path'] or '')
    ask = tr('worker.tekken3_ask', 'Choose the Tekken 3 (Europe) disc image (SCES-01237).')
    said = {
        'missing': tr('worker.copy_missing', 'There is no file {path}.', path=path),
        'folder': tr('worker.copy_folder', '{path} is a folder, not a file.', path=path),
        'packed': tr('worker.copy_packed', '{path} is {why}, which is not read: a .cue, .bin or .iso file is.',
                     path=path, why=why),
        'not_cd': tr('worker.copy_not_cd', '{path} is not a CD image (.cue, .bin or .iso).', path=path),
        'cue': tr('worker.copy_cue', '{path} cannot be used ({why}).', path=path, why=why),
        'other_game': tr('worker.copy_other_game', '{path} is another game ({why}).', path=path, why=why),
        'other_release': tr('worker.copy_other_release', '{path} is another release of Tekken 3 (it starts {why}).',
                            path=path, why=why),
        'modified': tr('worker.copy_modified', '{path} is not the original disc ({why}).', path=path, why=why),
        'partial': tr('worker.copy_partial', '{path} is incomplete ({why}).', path=path, why=why),
        'unreadable': tr('worker.copy_unreadable', '{path} cannot be read ({why}).', path=path, why=why),
    }.get(kind)
    if kind == 'cue_alone':
        return tr('worker.copy_cue_alone', 'Choose {bin} together with {path}: hold one of them in the list, then tap '
                                           'the other. Or choose {bin} alone.', bin=why, path=path)
    if kind == 'audio':
        return tr('worker.copy_audio', '{path} is one of the disc\'s music tracks: choose Track 1, the largest .bin.',
                  path=path)
    return '%s %s' % (said, ask) if said else files.named(found['error']) or ask


def report(files, log):
    """What a log needs to tell a wrong or damaged disc image without having it: the files' names and sizes, how their
    sectors lie, and the names, sizes and digests of the two files the importer checks (no contents)."""
    for name, link, size in files.files:
        line = 'disc: %s, %d bytes' % (name, size)
        try:
            if name.lower().endswith('.cue'):
                log(line + '; it names %s' % (', '.join(cue_tracks(link)) or 'no file'))
                continue
            with open_file(link, 'rb') as f:
                head = f.read(16)
            raw = head[:12] == disc.SYNC
            step = disc.RAW if raw else disc.SECTOR
            log(line + '; %s, %d sectors%s' % (
                'data, raw sectors, mode %d' % head[15] if raw else 'no sector marks (an .iso or an audio track)',
                size // step, ', cut in a sector (%d bytes over)' % (size % step) if raw and size % step else ''))
            image = disc.open_image(link)
        except (disc.NotTekken3, OSError, ValueError) as error:
            log('disc: %s: %s' % (name, files.named(str(error))))
            continue
        try:
            volume = disc.Volume(image, link)
            cnf = volume.find('/SYSTEM.CNF')
            boot = disc._boot(volume.read('/SYSTEM.CNF').decode('latin1')) if cnf and cnf[1] <= 1 << 16 else None
            log('disc: %s: volume %r, starts %s' % (name, volume.name, boot or 'no program'))
            for path, (size, digest) in disc.PINNED.items():
                found = volume.find(path)
                if found is None:
                    log('disc:   %s is not there' % path)
                    continue
                here = volume.sha1(path) if found[1] == size else 'not read'
                log('disc:   %s: sector %d, %d bytes (the original: %d), SHA-1 %s (%s)' % (
                    path, found[0], found[1], size, here, 'the original\'s' if here == digest else 'the original: '
                    + digest))
        except (disc.NotTekken3, OSError, ValueError, IndexError) as error:
            log('disc: %s: %s' % (name, files.named(str(error))))
        finally:
            image.close()


def check(chosen):
    """launcher.py tekken3() for the chosen files [(name, path)]: {found, path (the name of the file read), error (for
    the player), kind, title}."""
    try:
        files = Disc(chosen)
    except OSError as error:
        return {'found': False, 'path': chosen[0][0] if chosen else None, 'title': None, 'kind': 'unreadable',
                'error': tr('worker.copy_unreadable', '{path} cannot be read ({why}).',
                            path=chosen[0][0] if chosen else '', why=error.strerror or str(error))}
    with files:
        path, found = look(files)
        out = {'found': found['found'], 'path': files.named(found['path']), 'title': files.named(found['title']),
               'kind': found['kind'], 'error': None if path else refusal(found, files)}
        if path is None:
            out['log'] = []
            report(files, out['log'].append)
        return out


# ------------------------------------------------------------------------------------------------ the game in a .wua
def _open_game(game):
    """The importer's readers of the game made to read the .wua `game` (a file: the program's _ttt2game.Wua); a folder
    is read as on a PC."""
    if os.path.isdir(game):
        return
    import _ttt2game
    from ttt2char import InputError, importer
    from ttt2char.ttt2 import archive, rpx
    try:
        wua = _ttt2game.Wua(game)
    except (RuntimeError, OSError) as error:
        raise InputError('the game cannot be read: %s' % error)

    class WuaArchives(archive.Archives):
        def __init__(self):
            names = sorted(n[:-4] for n in wua.names('content/hdd') if re.fullmatch(r'data\d{3}\.ofs', n))
            if 'data000' not in names:
                raise InputError('the .wua holds no Tekken Tag Tournament 2 archives (content/hdd)')
            self.indices, self.where, self._files = {}, {}, {}
            for n in names:
                self.indices[n] = archive.parse_index(wua.read('content/hdd/%s.ofs' % n))
                for i, (key, _, _, _) in enumerate(self.indices[n]):
                    self.where[key] = (n, i)

        def stored(self, name, index):
            _, _, start, size = self.indices[name][index]
            data = wua.read('content/hdd/%s.bin' % name, archive.PAYLOAD + start, size)
            if data is None or len(data) != size:
                raise InputError('the .wua is damaged (content/hdd/%s.bin)' % name)
            return data

    class WuaRpx(rpx.Rpx):
        def __init__(self):
            data = wua.read('code/Tekken.rpx')
            if data is None:
                raise InputError('the .wua has no code/Tekken.rpx')
            with tempfile.NamedTemporaryFile(prefix='rpx-') as f:       # (Rpx reads a file)
                f.write(data)
                f.flush()
                super().__init__(f.name)

    importer.ttt2_folder = lambda folder: folder
    importer._archives = lambda folder: WuaArchives()
    importer._rpx = lambda folder: WuaRpx()


# ------------------------------------------------------------------------------------------------ adding
def stand_ins():
    """Modules the importer names at its files' tops that this Python is built without, as empty ones: nothing a Tekken 3
    fighter is made with calls into them (tests/packmaker/on_phone_python.py's `imports` checks that all others are
    there)."""
    import numpy                    # (first: it looks for ctypes itself, and does without)
    for name in ('urllib.request',  # xml.sax.saxutils (escape(), for the game's XML): its file opener's network
                 'socket',          # tekken7/autodump.py: runs Tekken 7 on a PC
                 'ctypes',          # convert/decimate.py: the C part that thins out Tekken 7's and 8's models
                 'lzma'):           # tekken7/tkmvst.py: movesets saved from Tekken 7
        sys.modules.setdefault(name, types.ModuleType(name))
    return numpy


def fingerprint(folder):
    """One number for a pack's files (their names and contents, not when they were made): two phones that made the same
    pack say the same one in their logs."""
    total = 0
    for root, folders, names in os.walk(folder):
        folders.sort()
        for name in sorted(names):
            path = os.path.join(root, name)
            total = zlib.crc32(os.path.relpath(path, folder).encode() + b'\0', total)
            with open(path, 'rb') as f:
                while chunk := f.read(1 << 20):
                    total = zlib.crc32(chunk, total)
    return total


def needs_disc(name):
    """Whether fighter `name` is made from the disc image (CATONIX, the project's own, is not; a guest is made from his
    own game's files: is_guest)."""
    from ttt2char.characters import definition, game_of
    return game_of(definition(name)) not in ('catonix', 'guests')


def is_guest(name):
    """Whether fighter `name` is a guest from another game, made from the files the player picked for him."""
    from ttt2char.characters import definition, game_of
    return game_of(definition(name)) == 'guests'


def add(name, chosen, game, out, at=1, of=1):
    """Makes fighter `name` from the disc image's files and the game (CATONIX: from the game alone), into the characters folder `out` (what the packs
    share is the caller's to make again: the C++ importer's only-shared); it is number `at` of `of` asked for. -> 0, or
    the exit code of a failure whose @error line said why."""
    stand_ins()
    from ttt2char import InputError, importer, signals
    signals.stop_on_signals()
    log = lambda line: print(line, flush=True)
    files = None
    try:
        try:
            say('step', 'fighter', name, at, of)
            path, guest = None, None
            if is_guest(name):
                files = Disc(chosen)
                for fname, link, size in files.files:
                    log('file: %s, %d bytes' % (fname, size))
                guest = [(fname, open_file(link, 'rb')) for fname, link, _ in files.files]
            elif needs_disc(name):
                files = Disc(chosen)
                path, found = look(files)
                report(files, log)
                if path is None:
                    raise InputError(refusal(found, files))
            _open_game(game)
            target = importer.run(name, None, None, game, out=out, make_shared=False, tekken3=path, guests_files=guest,
                                  log=lambda s: log(files.named(str(s)) if files else str(s)),
                                  progress=lambda done, total, *part: say('progress', done, total, *part))
            log('pack: %s, fingerprint %08x' % (os.path.basename(target), fingerprint(target)))
            return 0
        except InputError as error:
            # (The player's .wua, an open file here, by the game's name.)
            said = str(error).replace(game, 'Tekken Tag Tournament 2')
            say('error', files.named(said) if files else said)
            return 1
        except MemoryError:
            say('error', tr('worker.phone_memory', 'The phone ran short of memory: close other apps, then try again.'))
            return 1
        except Exception as error:
            traceback.print_exc()
            sys.stderr.flush()
            say('error', 'the importer failed: %s: %s' % (type(error).__name__, error))
            return 1
    finally:
        if files:
            files.close()


def main(argv):
    """packmaker.cpp's: check [--disc NAME PATH]... ; add FIGHTER [--disc NAME PATH]... --game GAME --out FOLDER."""
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace', line_buffering=True)
        sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    command, rest, chosen, options, names = argv[0], argv[1:], [], {}, []
    while rest:
        word = rest.pop(0)
        if word == '--disc':
            chosen.append((rest.pop(0), rest.pop(0)))
        elif word in ('--game', '--out'):
            options[word[2:]] = rest.pop(0)
        else:
            names.append(word)
    if command == 'check':
        print(json.dumps(check(chosen)), flush=True)
        return 0
    if command == 'add' and names and 'game' in options and 'out' in options:
        for at, name in enumerate(names, 1):        # (one that fails ends it: those before it stay)
            code = add(name, chosen, options['game'], options['out'], at, len(names))
            if code:
                return code
        return 0
    print('ttt2_phone: check | add FIGHTER..., [--disc NAME PATH]... --game GAME --out FOLDER', file=sys.stderr)
    return 2
