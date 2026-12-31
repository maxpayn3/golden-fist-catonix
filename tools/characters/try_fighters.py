#!/usr/bin/env python3
"""Tries the shared Tekken 3 converter on the player's own two games before anything is installed: makes the fighters
into a folder of their own, which it deletes, and prints how it went. The disc image and the game are only read.
Prints sizes, counts and numbers (the moves' names are printed as "entry N"), no content of either game.

    python3 tools/characters/try_fighters.py [--disc FILE_OR_FOLDER] [--game FILE.wua_OR_FOLDER] [NAME ...]

First what the converter could not settle from the disc alone (the voice table, a few requirements of Tekken 3's rows as
the fighters both games have show them, the skin in the portraits), then each fighter made whole: Gun Jack and Julia
unless others are named (`catonix`, the project's own cat, needs no disc image and leaves the first part out). What one
of them needs and the game has not is said and made up for (another fighter's file, a step left out), so that one run
shows every such thing. Needs Python 3, numpy, Pillow and zstd.

Written for this project (no third-party code).
"""
import argparse
import collections
import contextlib
import itertools
import os
import sys
import tempfile
import time
import traceback
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, 'tools', 'android'), os.path.join(REPO, 'launcher', 'i18n')]

import check_tekken3  # noqa: E402
from check_tekken3 import say  # noqa: E402

NAMES = ('gun_jack', 'julia')
MOKUJIN = 15                                    # (no moveset of his own on the disc)
WELL_SEEN = (48, 61, 51, 58, 59, 60)            # requirements without a rule that Gon's rows have too, and does without
CONNECTS = range(19, 31)                        # TTT2's conditions about where the throw connects end
# a fighter's files in the game, and the fighters whose files stand in for missing ones
FILES = [(n, '%s.' + n) for n in ('xml', 'bon', 'mop', 'nud', 'nut')] + [
    (n, n + '_%s.nus3bank') for n in ('se_Chr', 'se_Dwi', 'rm_Dst', 'rm_Dwi')]
BANKS = ('se_Chr', 'se_Dwi', 'rm_Dst', 'rm_Dwi')
OTHERS = {'male': 'alx', 'female': 'jun'}
# the steps a fighter can do without when one fails: (module[:class], function, what it then gives)
OPTIONAL = (
    ('convert.art', 'pack_files', dict), ('convert.namecall', 'made_call', lambda: None),
    ('tekken3.importer3', 'costume_renders', dict), ('tekken3.importer3', 'breath', lambda: ({}, {})),
    ('tekken3.importer3', 'command_list', lambda: None), ('tekken3.importer3', 'outfit_files', dict),
    ('tekken3.importer3', 'with_body', lambda: None), ('tekken3.importer3', 'render_animation', lambda: None),
    ('tekken3.moveset3:Graft3', 'paired_bounds', dict), ('tekken3.moveset3:Graft3', 'foreign_presses', int),
    ('tekken3.moveset3:Graft3', 'open_loops', int), ('tekken3.moveset3:Graft3', 'stance_restarts', dict),
    ('tekken3.moveset3:Graft3', 'floor_air_hits', list), ('tekken3.moveset3:Graft3', 'ground_throw_twins', lambda: None),
)
# moves of Gun Jack and Julia with rows whose requirement has no rule
SEEN = ((16, (121, 122, 145, 148, 165, 183, 185)), (10, (94, 132, 136, 148, 152, 154, 175, 198, 255, 256, 257, 261)))
GON, GON_CELL, GON_RECORD = 0x13, 17, 18        # (his voice record is known: by ear)


def games(folder):
    """The .wua files under `folder`, the largest first, then the installed titles there (folders with content/hdd)."""
    found, installed = [], []
    for at, folders, files in os.walk(folder):
        if os.path.isfile(os.path.join(at, 'content', 'hdd', 'data000.ofs')):
            installed.append(at)
        folders[:] = [f for f in folders if not f.startswith('.') and f not in ('data', 'obb')]
        found += [os.path.join(at, n) for n in files if n.lower().endswith('.wua')]
    return sorted(found, key=lambda p: (-os.path.getsize(p), p)) + sorted(installed)


# ------------------------------------------------------------------------------------------------ what is open
def voices(t3):
    """The voice table's records (each type's tones), every fighter's bank (each tone's length) and how the records
    fit; then the tables of the program that could say which record is whose."""
    import numpy as np
    from ttt2char.tekken3 import exe as X, roster3, voice3
    out = []
    for r in range(X.VOICE_RECORDS):
        try:
            lists = X.voice_lists(t3.exe, r)
        except ValueError as error:
            out.append('record %d: %s' % (r, error))
            continue
        out.append('record %d: %s' % (r, ' | '.join(' '.join(
            '%d%s' % (X.tone(e), '' if e & voice3.OWN_BANK == voice3.OWN_BANK else '*') for e in lists[t]) or '-'
            for t in X.VOICE_TYPES)))
    sound = voice3.Sound.from_exe(t3.exe)
    for fid in range(0x14):
        for cell, slots in roster3.cells_of(t3, fid) if fid != MOKUJIN else ():
            bank = voice3.bank(t3, slots[0])
            made = []
            for tone in bank.tones:
                n = len(bank.vag(tone.vag)) // 16 * 28
                made.append('%d:%d' % (tone.record, round(1000 * n / sound.rate(tone))))
            f = roster3.fighter_moves(t3, fid, cell)
            fits = sorted(roster3.voice_fits(t3, f, slots[0]))
            said = roster3.said_shouts(f)
            out.append('fighter %d cell %d: tones (ms) %s; says %s; fits %s' % (
                fid, cell, ' '.join(made), ' '.join('%d:%s' % (t, ','.join(map(str, sorted(n))))
                                                    for t, n in sorted(said.items())) or '-',
                ' '.join('%d(%d/%d/%d)' % (v.record, v.missing, v.past, v.unused) for v in fits)))
    image, program = np.frombuffer(t3.exe.image, np.uint8), 0x80000000 | t3.exe.load
    wanted = [i for i in range(20) if i != MOKUJIN]
    found = []
    for size in (1, 2, 4):
        for stride in [size] + [s for s in range(size, 129, size) if s != size]:
            for by, at in (('cell', GON_CELL), ('fid', GON)):
                n = len(image) - 20 * stride - size
                values = image[:n + 20 * stride + size].astype(np.int64)
                word = values[:len(values) - size + 1].copy()
                for k in range(1, size):
                    word += values[k:len(values) - size + 1 + k] << 8 * k
                base = np.nonzero(word[at * stride:at * stride + n] == GON_RECORD)[0]
                base = base[base % size == 0]
                table = np.stack([word[base + i * stride] for i in wanted], 1) if len(base) else np.zeros((0, 19))
                keep = (table < X.VOICE_RECORDS).all(1)
                for b, row in zip(base[keep], table[keep]):
                    if len(set(row.tolist())) >= 15:
                        found.append('0x%X, %d bytes every %d by %s: %s' % (program + b, size, stride, by,
                                                                           ' '.join(map(str, row))))
    out.append('tables that give Gon\'s record: %d' % len(found))
    return out + found[:30]


def requirements(t3, archives):
    """For the requirements of Tekken 3's rows without a rule (and the ones moveset3.LEARNT_RULES took from here): what
    the same fighter's TTT2 moves test on the row of the same input into the same kind of move, over the fighters both
    games have, by the row's own param."""
    from ttt2char.convert import idmaps as M, movelist_rows as MR
    from ttt2char.tekken3 import bns, exe as X, moves3, moveset3 as G
    from ttt2char.ttt2 import motbin
    votes, seen = collections.defaultdict(collections.Counter), collections.Counter()
    common = moves3.DFile(t3.bns(bns.COMMON_MOVES))
    for fid, row in sorted(G.PAIRS.items()):
        f = moves3.Fighter(moves3.DFile(t3.bns(bns.MOVESET_COPIES + fid)), common, t3.exe, fid)
        m = motbin.read(archives.entry('data006', row))
        walk = MR.Walk(m.tables, m.aliases)
        for ref, j in G.pair(f, m):
            theirs = collections.defaultdict(list)
            for r in walk.rows(j):
                step = G.ttt2_step(walk, r)
                if step is not None:
                    theirs[step].append(M.reqs(m, r['req']))
            for x in f.rows(ref):
                r = x.record
                step = G.t3_step(f, r) if r.cmd != X.END else None
                if r.req in G.REQUIREMENT_RULES or r.req in WELL_SEEN or step is None:
                    continue
                key = (r.req, r.param)
                seen[key] += 1
                for rows in theirs.get(step, ()):
                    for condition, param in rows:
                        votes[key]['%d(%d)' % (condition, param)] += 1
    return ['%d(%d), %d rows: %s' % (q + (seen[q], ' '.join('%s:%d' % kv for kv in votes[q].most_common(8)) or '-'))
            for q in sorted(seen)]


def connects(archives, row):
    """The rows of TTT2 motion row `row` that test one of the conditions after the throw connects Tekken 3's four sides
    and states have (CONNECTS): its move, the conditions, the window and the move it goes to."""
    from ttt2char.convert import idmaps as M
    from ttt2char.ttt2 import motbin
    m = motbin.read(archives.entry('data006', row))
    out = []
    for i, mv in enumerate(m.tables['moves']):
        for r in M.cancels(m, mv['cancel']):
            reqs = M.reqs(m, r['req'])
            if any(c in CONNECTS for c, _ in reqs):
                out.append('m%d %s win %d-%d > %#x' % (i, '+'.join('%d(%d)' % x for x in reqs), r['win_start'],
                                                     r['win_end'], r['move_id']))
    return ['%d rows' % len(out)] + ['; '.join(out[k:k + 6]) for k in range(0, len(out), 6)][:12]


def ref_text(ref):
    return '-' if ref is None else ('c%d' if ref.common else 'm%d') % ref.index


def row_text(f, record):
    return '%X%s win %d-%d > %s' % (record.cmd, ' req %d(%d)' % (record.req, record.param) if record.req else '',
                                    record.win_start, record.win_end, ref_text(f.target(record.move)))


def moves_seen(t3, fid, wanted):
    """The moves `wanted` of one fighter: its numbers, the moves that go to it and its own rows."""
    from ttt2char.tekken3 import exe as X, moves3, roster3
    f = roster3.fighter_moves(t3, fid, fid)
    into = collections.defaultdict(list)
    for ref in f.refs():
        for x in f.rows(ref):
            if x.record.cmd != X.END:
                into[f.target(x.record.move)].append('%s by %s' % (ref_text(ref), row_text(f, x.record)))
    out = []
    for index in wanted:
        ref = moves3.Ref(False, index)
        if index >= len(f.own.moves):
            continue
        mv = f.move(ref)
        out.append('m%d: hit type %X, active %s-%s, reaction %s, damage %s, then %s; from: %s' % (
            index, mv.hit_type, mv.first_active, mv.last_active, mv.reaction, mv.damage, mv.transition,
            ' | '.join(into.get(ref, [])[:4]) or '-'))
        rows = [row_text(f, x.record) for x in f.rows(ref)]
        out.append('m%d: %d rows: %s' % (index, len(rows), ' | '.join(rows[:14])))
    return out


def not_played(t3, d):
    """The entries of a fighter's list that are left out: how far their inputs go, and the rows with a button there."""
    from ttt2char.tekken3 import commands3, exe as X, moves3, names3, roster3
    f = roster3.fighter_moves(t3, d.TEKKEN3['fid'], d.TEKKEN3['cell'])
    names, out = names3.read(t3, d.TEKKEN3['slots'][0], lambda s: None), []
    for e in names.entries:
        words = names.state(e)
        if not isinstance(commands3.found(f, e, words, True), str):
            continue
        out.append('entry %d: %d ways, %d signs not read' % (e.index, len(e.inputs or ()), len(e.rest or ())))
        for way in (e.inputs or ())[:1]:
            inputs, at, k = commands3.played_inputs(way), f.target(commands3.STANCE), 0
            for k in range(len(inputs), 0, -1):
                got = commands3.play(f, f.target(commands3.STANCE), inputs[:k])
                if got is not None:
                    at = got[0]
                    break
            else:
                k = 0
            rows = [row_text(f, x.record) for x in f.rows(at) if x.record.cmd != X.END and x.record.cmd & moves3.BUTTONS]
            out.append('entry %d: %s: %d of %d inputs, to %s, whose rows: %s' % (
                e.index, inputs_text(inputs), k, len(inputs), ref_text(at), ' | '.join(rows[:12])))
    return out or ['none']


def inputs_text(inputs):
    return ' '.join('%s/%d' % (','.join(map(str, sorted(d))), b) for d, b in inputs)


# ------------------------------------------------------------------------------------------------ made whole
def files_of(archives, rpx):
    """TTT2's own fighters: their code, motion row and which of a fighter's files (FILES) the game has not."""
    from ttt2char.tekken3 import roster3
    from ttt2char.ttt2.archive import key_of
    out = []
    for code, row in roster3.donor_rows(rpx):
        lacks = [n for n, pattern in FILES if not archives.has(key_of(pattern % code))]
        out.append('%s %s%s' % (code or '?', '-' if row is None else row,
                                ' has none' if len(lacks) == len(FILES) else ' -' + ' -'.join(lacks) if lacks else ''))
    known = {code for code, _ in roster3.donor_rows(rpx)}
    letters = 'abcdefghijklmnopqrstuvwxyz'
    more = [c for n in (2, 3, 4) for c in map(''.join, itertools.product(letters, repeat=n))
            if c not in known and all(archives.has(key_of(c + end)) for end in ('.xml', '.nud', '.bon'))]
    return ['; '.join(out[k:k + 8]) for k in range(0, len(out), 8)] + [
        'codes with files that are in no table: %s' % (' '.join(more) or 'none')]


class StandIn:
    """What a donor lacks in the game, taken from another fighter (OTHERS by the definition's SEX) so that the making
    goes on: `said` holds each file. The four voice banks go together (the voice list is theirs)."""

    def __init__(self, archives, rpx, d):
        from ttt2char.convert import voice
        from ttt2char.ttt2.archive import key_of
        self.said, self.archives, self.voice_list = [], archives, voice.voice_list
        self.other = OTHERS[getattr(d, 'SEX', 'male')]
        self.keys = {key_of(pattern % d.DONOR): (pattern % d.DONOR, key_of(pattern % self.other))
                     for _, pattern in FILES}
        banks = [key_of(pattern % d.DONOR) for n, pattern in FILES if n in BANKS]
        self.banks = frozenset(banks if any(not archives.has(k) for k in banks) else ())
        self.donor = d.DONOR

    def key(self, key):
        name, other = self.keys.get(key, (None, None))
        if name is None or self.archives.has(key) and key not in self.banks:
            return key
        self.said.append(name)
        say('  MISSING %s%s: went on with %s\'s' % (name, '' if not self.archives.has(key) else ' (with the other banks)',
                                                self.other))
        return other

    def voices(self, rpx, donor):
        return self.voice_list(rpx, self.other if self.banks and donor == self.donor else donor)


@contextlib.contextmanager
def going_on(archives, rpx, d, failed):
    """The importer reading `archives` with StandIn, its steps a fighter can do without (OPTIONAL) left out when one
    fails: said, and added to `failed`."""
    import importlib
    from ttt2char import importer
    from ttt2char.convert import voice
    from ttt2char.own import importer as own
    from ttt2char.tekken3 import importer3
    stand = StandIn(archives, rpx, d)
    read, raw = archives.read, archives.raw

    def guarded(name, function, default):
        def run(*args, **kw):
            try:
                return function(*args, **kw)
            except Exception as error:                                  # noqa: BLE001 (said, and the rest goes on)
                failed.append(name)
                say('  LEFT OUT %s: %s' % (name, why(error)))
                return default()
        return run
    patches = [mock.patch.object(importer, '_archives', lambda folder: archives),
               mock.patch.object(importer, '_rpx', lambda folder: rpx),
               mock.patch.object(importer3, 'definition', lambda name: d), mock.patch.object(own, 'definition', lambda name: d),
               mock.patch.object(archives, 'read', lambda key: read(stand.key(key))),
               mock.patch.object(archives, 'raw', lambda key: raw(stand.key(key))),
               mock.patch.object(voice, 'voice_list', stand.voices)]
    for module, name, default in OPTIONAL:
        owner = importlib.import_module('ttt2char.' + module.partition(':')[0])
        for part in filter(None, module.partition(':')[2].split('.')):
            owner = getattr(owner, part)
        patches.append(mock.patch.object(owner, name, guarded(name, getattr(owner, name), default)))
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        yield stand


def why(error):
    at = ['%s:%d' % (os.path.basename(x.filename), x.lineno) for x in traceback.extract_tb(error.__traceback__)]
    return '%s %s at %s' % (type(error).__name__, str(error)[:300], ' < '.join(at[::-1][:8]))


def make(name, disc, game, out):
    """Fighter `name` made into `out` as the app makes him: his log, then what the pack holds. -> whether he was made
    with nothing missing or left out."""
    import types
    import ttt2_phone
    from ttt2char import importer, pack
    from ttt2char.characters import definition
    from ttt2char.ttt2.archive import key_of
    start, failed, stand = time.time(), [], None
    try:
        archives, rpx = importer._archives(game), importer._rpx(game)
        d = definition(name)
        if not archives.has(key_of(d.DONOR + '.xml')):
            other = OTHERS[getattr(d, 'SEX', 'male')]
            say('  MISSING the donor %s: went on with %s' % (d.DONOR, other))
            failed.append('donor')
            d = types.SimpleNamespace(**{k: v for k, v in vars(d).items() if k.isupper() and k != 'DONOR_ROW'})
            d.DONOR = other
        with going_on(archives, rpx, d, failed) as stand:
            target = importer.run(name, None, None, game, out=out, make_shared=False, tekken3=disc,
                                  log=lambda s: say('  ' + str(s)))
    except Exception as error:                                          # noqa: BLE001 (the next one is still tried)
        say('  FAILED %s' % why(error))
        return False
    sizes = collections.Counter()
    for root, _, names in os.walk(target):
        for n in names:
            sizes[os.path.splitext(n)[1] or n] += os.path.getsize(os.path.join(root, n))
    installed = [p for p in pack.installed(out) if p['code'] == definition(name).CODE]
    say('  MADE %s in %.0f s, fingerprint %08x, %d KB (%s), current %s' % (
        name, time.time() - start, ttt2_phone.fingerprint(target), sum(sizes.values()) // 1024,
        ' '.join('%s %d' % (k, v // 1024) for k, v in sorted(sizes.items())), [p['current'] for p in installed]))
    if failed or stand.said:
        say('  BUT with files missing: %s; steps left out: %s' % (' '.join(stand.said) or '-', ' '.join(failed) or '-'))
    return not failed and not stand.said


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('names', nargs='*', help='the fighters to make: %s when none is named' % ', '.join(NAMES))
    p.add_argument('--disc', default=check_tekken3.STORAGE, help='the Tekken 3 disc image, or a folder to look in')
    p.add_argument('--game', default=check_tekken3.STORAGE, help='Tekken Tag Tournament 2: the .wua, or a folder')
    args = p.parse_args(argv)
    from ttt2char.characters import CHARACTERS, definition, game_of
    if args.names and all(n in CHARACTERS and game_of(definition(n)) == 'catonix' for n in args.names):
        return own_fighters(args)
    from ttt2char.tekken3 import names3
    t3, path = check_tekken3.opened(args.disc)
    if t3 is None:
        return 1
    say('TEKKEN 3 TRY 3: %s' % t3.title())
    names3.MoveList.text = lambda self, entry, own=None: 'entry %d' % entry.index        # (no name of the game's)
    c = check_tekken3.Check(t3)
    try:
        c.part('voices', lambda: voices(t3))
        for fid, wanted in SEEN:
            c.part('moves %d' % fid, lambda: moves_seen(t3, fid, wanted))
            c.part('not played %d' % fid, lambda: not_played(t3, c.spec(fid)))
        for fid in (16, 10):
            c.part('list %d' % fid, lambda: (lambda d: c._commands(d, c._moves(d, None)[1]))(c.spec(fid)))
        game = open_game(args.game)
        if game is None:
            say('CHECK DONE without the game: %d parts failed' % c.failed)
            return 1
        from ttt2char import importer
        archives, rpx = importer._archives(game), importer._rpx(game)
        c.part('files', lambda: files_of(archives, rpx))
        c.part('requirements', lambda: requirements(t3, archives))
        for row in (10, 18):
            c.part('connects %d' % row, lambda: connects(archives, row))
    finally:
        t3.close()
    made = 0
    with tempfile.TemporaryDirectory(prefix='try-', dir=os.getcwd()) as out:
        for name in args.names or NAMES:
            say('--- making %s' % name)
            made += make(name, path, game, out)
    say('TRY DONE: %d of %d made, %d parts failed' % (made, len(args.names or NAMES), c.failed))
    return 0


def own_fighters(args):
    """The project's own fighters made, from the game alone."""
    say('CATONIX TRY 1')
    game = open_game(args.game)
    if game is None:
        return 1
    with tempfile.TemporaryDirectory(prefix='try-', dir=os.getcwd()) as out:
        made = 0
        for name in args.names:
            say('--- making %s' % name)
            made += make(name, None, game, out)
    say('TRY DONE: %d of %d made' % (made, len(args.names)))
    return 0


def open_game(chosen):
    """The game the importer reads from here on: the installed folder, or the first of the .wua files that holds it
    (tools/android/ttt2_phone.py's readers over wua.py) -> its path, or None."""
    import ttt2_phone
    import wua
    from ttt2char import InputError
    sys.modules['_ttt2game'] = wua
    paths = [chosen]
    if os.path.isdir(chosen) and not os.path.isdir(os.path.join(chosen, 'content', 'hdd')):
        paths = games(chosen)
        say('Looking for Tekken Tag Tournament 2 in %s: %d possible' % (chosen, len(paths)))
    for path in paths:
        try:
            ttt2_phone._open_game(path)
            return path
        except (InputError, RuntimeError) as error:
            say('  %s' % error)
    say('No Tekken Tag Tournament 2 found: give it with --game')
    return None


if __name__ == '__main__':
    sys.exit(main())
