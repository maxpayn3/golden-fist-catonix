"""The shared Tekken 3 converter for man-sized fighters (tekken3/roster3.py, commands3.py, and what importer3,
moveset3 and skeleton3 do for a definition that names its fighter by the moveset id alone), on made-up data: a made-up
program and movesets (test_tekken3_moves), a made-up model without a tail (no game files needed).

    python3 -m unittest tools/characters/tests/test_tekken3_roster.py
"""
import collections
import os
import struct
import sys
import types
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char import InputError  # noqa: E402
from ttt2char.characters import CHARACTERS, definition, game_of  # noqa: E402
from ttt2char.convert import outfits, weapons  # noqa: E402
from ttt2char.tekken3 import (bns, commands3, effects3, exe as X, importer3, moves3, moveset3, names3,  # noqa: E402
                              roster3, skeleton3)
from ttt2char.tekken3.moves3 import Ref  # noqa: E402
from ttt2char.ttt2 import bone, mop  # noqa: E402
import test_tekken3_body as TB  # noqa: E402
import test_tekken3_moves as TM  # noqa: E402
import test_tekken3_voice as TV  # noqa: E402
import ttt2_made_up as ttt2  # noqa: E402
from test_tekken3_moves import CELL, D, FID, STAND, dfile, move, program, record  # noqa: E402

QUIET = lambda *a: None
NEW = ('gun_jack', 'julia')


# ------------------------------------------------------------------------------------------------ definitions
class Definitions(unittest.TestCase):
    def test_named_by_the_moveset_alone(self):
        for name in NEW:
            d = definition(name)
            self.assertIn(name, CHARACTERS)
            self.assertEqual(game_of(d), 'tekken3')
            self.assertEqual(set(d.TEKKEN3), {'fid'})
            self.assertEqual(d.TEKKEN3['fid'], d.MOVESET['fid'])
            self.assertEqual(d.MOVESET['bounds'], moveset3.PAIRED)
            self.assertEqual(d.COMMANDS, commands3.AUTO)
            self.assertFalse(hasattr(d, 'BODY') or hasattr(d, 'CAMERA'))          # (a man's size: the donor's)
            self.assertFalse(importer3._complete(d))
        self.assertTrue(importer3._complete(definition('gon')))                   # (Gon names everything himself)

    def test_codes_are_free(self):
        seen = collections.Counter(definition(n).CODE for n in CHARACTERS)
        for n in CHARACTERS:
            if game_of(definition(n)) == 'tekken7':
                seen.update(outfits.codes(definition(n)))
            if game_of(definition(n)) == 'tekken3':
                seen.update(definition(n).OUTFITS)
        self.assertEqual([c for c, n in seen.items() if n > 1], [])
        prefixes = [definition(n).MOVESET.get('prefix') for n in NEW]
        self.assertEqual(len(set(prefixes)), len(NEW))
        for n in NEW:
            for c in definition(n).OUTFITS + (definition(n).CODE,):
                self.assertRegex(c, '^[a-z]{3}$')


# ------------------------------------------------------------------------------------------------ who is who
def voice_program(records):
    """A program with sample()'s groups and the voice records {record: (counts, entries)}, and its select grid: cell 4
    = slots 3, 5; cell 6 = slots 7 alone; the others empty."""
    exe = program(voices=records)
    return exe


class Disc:
    """A made-up copy: the BNS entries asked for, the select grid."""

    def __init__(self, exe, entries):
        self.exe, self.entries = exe, entries

    def bns(self, n):
        return self.entries.get(n, b'')


def container(parts):
    """A slot container holding `parts` (bytes) as bns.item reads them."""
    offsets, at = [], 4 * (len(parts) + 1)
    for p in parts:
        offsets.append(at)
        at += len(p)
    return struct.pack('<%dI' % (len(parts) + 1), *offsets, at) + b''.join(parts)


class WhoIsWho(unittest.TestCase):
    GRID = [[]] * 4 + [[3, 5], [], [7]] + [[]] * 15

    def disc(self, fids):
        return Disc(None, {bns.slot_entry(s, 'moveset'): bytes([0, fid]) for s, fid in fids.items()})

    def cells(self, t3, fid):
        with mock.patch.object(X, 'select_grid', return_value=self.GRID):
            return roster3.cells_of(t3, fid)

    def test_cells_by_their_first_costumes_moveset(self):
        t3 = self.disc({3: 0x10, 5: 0x10, 7: 0x0A})
        self.assertEqual(self.cells(t3, 0x10), [(4, [3, 5])])
        self.assertEqual(self.cells(t3, 0x0A), [(6, [7])])
        self.assertEqual(self.cells(t3, 1), [])

    def test_resolved(self):
        d = types.SimpleNamespace(NAME='A', TEKKEN3={'fid': 0x0A}, OUTFITS=('aaa', 'aab'), DONOR='xyz',
                                  MOVESET={'fid': 0x0A})
        with mock.patch.object(X, 'select_grid', return_value=self.GRID), \
                mock.patch.object(roster3, 'donor_row', return_value=33):
            t3 = self.disc({3: 0x10, 5: 0x10, 7: 0x0A})
            got = roster3.resolved(d, t3, rpx=object())
            self.assertEqual(got.TEKKEN3, dict(fid=0x0A, cell=6, slots=(7, 7), voice_record=6))     # (one costume: twice)
            self.assertEqual(got.DONOR_ROW, 33)
            self.assertEqual(d.TEKKEN3, {'fid': 0x0A})                       # (the definition itself is left alone)
            again = roster3.resolved(got, t3, rpx=object())
            self.assertEqual((again.TEKKEN3, again.DONOR_ROW), (got.TEKKEN3, 33))
            with self.assertRaises(InputError):
                roster3.resolved(types.SimpleNamespace(NAME='B', TEKKEN3={'fid': 2}), t3)

    def test_gon_is_left_as_he_is(self):
        gon = definition('gon')
        got = roster3.resolved(gon, None, rpx=None)                          # (nothing of a game asked for)
        self.assertEqual(got.TEKKEN3, gon.TEKKEN3)
        self.assertEqual(got.DONOR_ROW, gon.DONOR_ROW)

    def test_donor_row(self):
        codes = ['aaa', 'bbb', 'ccc']
        words, text = {}, {}
        for i in range(roster3.CODE_COUNT):
            words[roster3.CODES + 4 * i] = 0x9000 + 8 * i
            text[0x9000 + 8 * i] = (codes[i] if i < 3 else 'z%02d' % i).encode() + b'\0'
        for r in range(roster3.RECORD_COUNT):
            at = roster3.RECORDS + roster3.RECORD_SIZE * r
            for o in (0, 4, 12, 80):
                words[at + o] = 0
        at = roster3.RECORDS + roster3.RECORD_SIZE
        words.update({at: 2, at + 4: 1, at + 12: 9, at + 80: 1})                              # his second costume
        at += roster3.RECORD_SIZE
        words.update({at: 2, at + 4: 0, at + 12: 21, at + 80: 1})
        rpx = types.SimpleNamespace(u32=words.__getitem__, read=lambda a, n: text[a][:n].ljust(n, b'\0'))
        self.assertEqual(roster3.donor_row(rpx, 'ccc'), 21)
        with self.assertRaises(InputError):
            roster3.donor_row(rpx, 'nob')
        self.assertEqual(roster3.donor_rows(rpx)[:3], [('aaa', None), ('bbb', None), ('ccc', 21)])

    def test_record_of_a_cell(self):
        self.assertEqual([roster3.record_of(c) for c in (0, 11, 12, 15, 17)], [0, 11, 13, 16, 18])      # (Gon: 17)
        gon = definition('gon').TEKKEN3
        self.assertEqual(roster3.record_of(gon['cell']), gon['voice_record'])


class VoiceFits(unittest.TestCase):
    def test_the_record_whose_sounds_are_in_his_bank(self):
        own = lambda *tones: [0xC000 | t for t in tones]
        exe = program(voices={0x0A: ([1, 1, 1, 1], own(0, 1, 2, 9)),          # names a tone the bank lacks
                              0x0B: ([1, 1, 1, 1], own(0, 1, 2, 3)),          # his move says shout 1: past its list
                              0x0C: ([2, 1, 1, 1], own(0, 1, 2, 3, 4)),       # fits
                              0x0D: ([2, 1, 1, 0], own(0, 1, 2, 3))})         # fits, a tone unplayed
        head, body = TV.vab([(0, k, 60, 0, 1) for k in range(5)], [TV.block([1], flags=3)])
        sounds = struct.pack('<4H', 0x2001, moves3.SOUND_END, 0, 0)
        ids = [TM.NONE] * 64
        ids[3], ids[40] = 0, 0
        own_file = dfile(0x0A, [move(sounds=0)], [record(X.END, move=3)], ids, sounds)
        f = moves3.Fighter(moves3.DFile(own_file), moves3.DFile(own_file), exe, 6)
        self.assertEqual(roster3.said_shouts(f), {2: {1}})
        t3 = Disc(exe, {bns.slot_entry(7, 'voice_header'): head, bns.slot_entry(7, 'container'): b''})
        with mock.patch.object(bns, 'item', return_value=body):
            fits = roster3.voice_fits(t3, f, 7)
        self.assertEqual(fits[0][:4], (0x0C, 0, 0, 0))
        self.assertEqual(fits[1][:4], (0x0D, 0, 0, 1))
        by = {v.record: v for v in fits}
        self.assertEqual((by[0x0A].missing, by[0x0B].past), (1, 1))


# ------------------------------------------------------------------------------------------------ hit points
class HitPoints(unittest.TestCase):
    def test_locations_of_his_own(self):
        self.assertEqual(moveset3.hit_location(23), 71)                          # Gon's
        self.assertEqual(moveset3.hit_location(23, {23: 70, 30: 9}), 70)
        self.assertEqual(moveset3.hit_location(30, {23: 70, 30: 9}), 9)
        self.assertIsNone(moveset3.hit_location(27, {23: 70}))
        self.assertEqual(moveset3.hit_location(6, {}), moveset3.SLOT_BONES[6])   # (the body's as ever)
        self.assertEqual(effects3.own_flash_rows([(3, 0, 23)], {'hit0': ('TE_R_jnt', (0,))}, {23: 70})[0]['value'],
                         effects3.body_part('TE_R_jnt'))

    def fitted(self, parts, fits, slots=None):
        model = TB.FakeModel()
        model.joints = {s: j for s, j in model.joints.items() if s < 18}
        for s, up in (slots or {}).items():
            model.joints[s] = model.joints[17]._replace(draw=s, record=s, parent=up, offset=np.array([5.0, 6.0, 7.0]))
        fighter = types.SimpleNamespace(models=[model], animations=None, ac=None)
        model.rest_rotations = lambda: {}
        d = types.SimpleNamespace(TEKKEN3={'fid': 1, 'cell': 1})
        lines = []
        with mock.patch.object(roster3, 'fighter_moves'), \
                mock.patch.object(roster3, 'point_parts', return_value=collections.Counter(parts)), \
                mock.patch.object(importer3, 'fitted_point', side_effect=lambda f, m, a, c, part: fits.get(part)):
            out, where = importer3.own_points(None, fighter, d, lines.append)
        return out, where, lines

    def test_four_points_then_the_nearest_bone(self):
        at = lambda slot: (slot, np.array([1.0, 2, 3]), 1.0, 5)
        fits = {23: at(6), 24: at(10), 25: at(14), 26: at(17), 27: at(5)}
        out, where, lines = self.fitted({23: 9, 24: 8, 25: 7, 26: 6, 27: 5, 28: 4}, fits)
        self.assertEqual({s: slot for s, (slot, _) in out.items()}, {0: 6, 1: 10, 2: 14, 3: 17})
        self.assertEqual(where, {23: 70, 24: 71, 25: 72, 26: 73, 27: moveset3.SLOT_BONES[5]})
        self.assertEqual(sum('hits from the hips' in x for x in lines), 1)      # (28: nothing to fit it to)

    def test_hair_he_hits_with(self):
        out, where, _ = self.fitted({18: 2}, {}, {18: 2})
        self.assertEqual(where, {18: 70})
        self.assertEqual(out[0][0], 2)
        np.testing.assert_allclose(out[0][1], [5, 6, 7])

    def test_points_on_his_skeleton(self):
        donor = TB.donor_skeleton()
        model = TB.FakeModel()
        model.joints = {s: j for s, j in model.joints.items() if s < 18}
        model.rest_rotations = lambda: {}
        skel, tp = skeleton3.build(model, donor)
        self.assertIsNone(tp.tail)
        d = types.SimpleNamespace(TEKKEN3={})
        fitted = {0: (6, np.array([10.0, 0, 0])), 1: (14, np.array([0, 20.0, 0]))}
        out, numbers, at = importer3.points(skel, tp, model, d, log=QUIET, fitted=fitted)
        names = out['names']
        self.assertEqual(weapons.points_of(names), {70: 70, 71: 71})
        parents = [names[up][4:] for _, up, _, _ in weapons.of_skeleton(out)]
        self.assertEqual(parents, [skeleton3.SLOT_BONE[6], skeleton3.SLOT_BONE[14]])
        r, t = tp.world[6]
        np.testing.assert_allclose(at[0], TB.AXES @ (t + r @ [10.0, 0, 0]))
        self.assertEqual(importer3.points(skel, tp, model, d, log=QUIET, fitted={})[1], [])     # (none needed: none)


# ------------------------------------------------------------------------------------------------ no tail
class NoTail(unittest.TestCase):
    def test_hair_follows_the_head(self):
        model = TB.FakeModel()
        joint = model.joints[18]
        model.joints[18] = joint._replace(parent=2)
        model.joints[19] = model.joints[19]._replace(parent=18)
        self.assertEqual(skeleton3.tail_slots(model), ())
        self.assertEqual(skeleton3.loose_slots(model), {18: 2, 19: 2})
        skel, tp = skeleton3.build(model, TB.donor_skeleton())
        self.assertIsNone(tp.tail)
        self.assertEqual(skel['names'], TB.donor_skeleton()['names'])                 # (the donor's bones, no more)

    def test_springs_without_a_tail(self):
        capsule = bytearray(skeleton3.CAPSULE)
        struct.pack_into('>3f', capsule, 32, 40.0, 0.0, 30.0)
        records = [bytes(skeleton3.SPRING)]
        donor = mop.write(dict(records=records, tail=struct.pack('>I', 1) + bytes(12) + bytes(capsule)))
        out = mop.read(skeleton3.springs(donor, {'scale': 1.0}, {'scale': 0.5}, tail=False))
        self.assertEqual(out['records'], records)                                     # (the donor's, as they are)
        self.assertAlmostEqual(struct.unpack_from('>f', out['tail'], 16 + 32)[0], 20.0)

    def test_a_donor_without_springs(self):
        donor, _, _, _ = TB.made()
        names = {'dvj.mop': mop.write(dict(records=[struct.pack('>I', 600) + bytes(skeleton3.SPRING - 4)],
                                           tail=struct.pack('>I', 1) + bytes(12) + bytes(skeleton3.CAPSULE))),
                 'jac.bon': bone.write(donor)}
        d = types.SimpleNamespace(DONOR='jac')
        none = mop.read(importer3.spring_file(ttt2.Archives(names), d, donor, [], tail=False))
        self.assertEqual((none['records'], struct.unpack_from('>I', none['tail'])[0]), ([], 0))
        one = mop.read(importer3.spring_file(ttt2.Archives(names), d, donor, [900], tail=False))
        self.assertEqual([struct.unpack_from('>I', r)[0] for r in one['records']], [900])       # (a hit point's bone)

    def test_gons_tail_is_one(self):
        self.assertEqual(skeleton3.tail_slots(TB.FakeModel()), (18, 19))


# ------------------------------------------------------------------------------------------------ the command list
def fighter3():
    """A made-up fighter: 0 stance, 1 jab, 2 jab,2, 3 qcf+1, 4 dash, 5 dash 2, 6 crouch kick, 7 rising, 8 rising 1,
    9 a move going on by itself to 10 (whose 4 is 11), 12 back-turned 3, 13 a held b's step, 14 its 2."""
    lists = [
        [record(0xC00E, move=13), record(X.DASH, move=14), record(STAND | 1, move=11), record(D(2) | 4, move=19),
         record(D(5, 6) | 4, move=20, req=36), record(D(4) | 8, move=19), record(D(4), move=23)],
        [record(STAND | 2, move=12, win=(5, 20))], [], [],
        [record(D(5, 6) | 2, move=15)], [],
        [record(STAND | 0, move=17), record(D(2) | 4, move=16)],
        [record(STAND | 1, move=18)], [],
        [record(0x10, move=20)], [record(STAND | 8, move=21)], [], [], [record(STAND | 2, move=24)], []]
    gids = {3: 0, 11: 1, 12: 2, 13: 3, 14: 4, 15: 5, 40: 6, 16: 6, 17: 7, 18: 8, 19: 9, 20: 10, 21: 11, 22: 12,
            23: 13, 24: 14}
    cancels, moves = [], []
    for rows in lists:
        moves.append(move(cancel=len(cancels)))
        cancels += rows + [record(X.END, move=3)]
    ids = [TM.NONE] * 64
    for g, i in gids.items():
        ids[g] = i
    data = dfile(FID, moves, cancels, ids)
    common = dfile(0, [move()], [record(X.END, move=3)], [TM.NONE] * 64)
    exe = program(sequences={X.DASH: (0, [6, 5, 6]), 0xC00E: (12, [2, 3, 6 | 1 << 8])})
    return moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL)


def steps(text):
    """'d, d/f, f+1' -> the inputs play() takes."""
    out = []
    for part in text.split(','):
        bits = part.strip().split('+')
        stick = bits.pop(0) if bits[0] in commands3.NUMPAD else None
        out.append(commands3.step(names3.Step(stick, False, tuple(int(b) for b in bits))))
    return tuple(out)


class Commands(unittest.TestCase):
    def setUp(self):
        self.f = fighter3()

    def played(self, text, start=0, back=False):
        got = commands3.play(self.f, Ref(False, start), steps(text), back)
        return got and (got[0].index,) + got[1:]

    def test_inputs_as_the_game_takes_them(self):
        self.assertEqual(self.played('1'), (1, False, False))
        self.assertEqual(self.played('1, 2'), (2, False, False))
        self.assertEqual(self.played('d, d/f, f+1'), (3, False, False))      # a sequence row before the jab's
        self.assertEqual(self.played('f, f+2'), (5, False, True))            # the dash's second tap with the press
        self.assertEqual(self.played('f, f'), (4, False, True))
        self.assertEqual(self.played('d+3, 4'), (11, False, False))          # (through a move that goes on by itself)
        self.assertEqual(self.played('b, 2'), (14, True, False))             # a held direction's step
        self.assertIsNone(self.played('u/f+4'))
        self.assertIsNone(self.played('3'))                                  # (its row needs his back turned)
        self.assertEqual(self.played('3', back=True), (10, False, False))

    def test_states(self):
        self.assertEqual([commands3.state_of(t) for t in ('', 'While rising', 'While Crouching,', 'back turned',
                                                          'hopping')], [None, 'rising', 'crouch', 'back', ''])

    def names(self, entries):
        def one(k, state, text, rest=''):
            alternatives = [[names3.Step(b.pop(0) if b[0] in commands3.NUMPAD else None, False,
                                         tuple(int(x) for x in b)) for b in
                             (p.strip().split('+') for p in a.split(','))] for a in text.split(' or ')]
            return names3.Entry(k, ['Move %d' % k], [], [state] if state else [], alternatives, rest, b'', b'')
        out = object.__new__(names3.MoveList)
        out.entries, out.words = [one(k, *e) for k, e in enumerate(entries)], None
        return out

    def test_his_list(self):
        lines = []
        got = commands3.commands(self.f, self.names([
            ('', '1'), ('', 'u+4 or 1, 2'), ('While rising', '1'), ('', 'f, f+2'), ('hopping', '1'), ('', '1'),
            ('', 'u/f+4'), ('', '1', 'later'), ('', 'b, 2')]), log=lines.append)
        self.assertEqual(got, [('m1', 0), ('m2', 1), ('m8', 2, {'state': 'rising'}),
                               ('m5', 3, {'distance': commands3.RUN_DISTANCE}), ('m14', 8, {'taps': True})])
        self.assertIn('5 of his list\'s 9 entries', lines[0])

    def test_looser_ways(self):
        S = names3.Step
        held = [S('d/b', True, (3,)), S(None, False, (4,))]
        self.assertEqual(commands3.played_inputs(held), ((frozenset([1]), 4), (frozenset([5]), 8)))
        self.assertEqual(commands3.played_inputs(held, True), ((frozenset([1]), 4), (frozenset([1, 5]), 8)))
        lists = [[record(D(1) | 4, move=11), record(D(1), move=12), record(STAND | 2, move=14)],  # d/b+3; d/b held
                 [record(D(1, 2) | 8, move=13, win=(5, 20))],                                     # its 4, still down
                 [record(D(1) | 6, move=15)], [],                                                 # the crouch: d/b+2+3
                 [record(STAND | 2, move=16, req=26)], [], []]                                    # 2, then 2 on a hit
        cancels, moves = [], []
        for rows in lists:
            moves.append(move(cancel=len(cancels)))
            cancels += rows + [record(X.END, move=3)]
        ids = [TM.NONE] * 64
        for g, i in {3: 0, 11: 1, 12: 2, 13: 3, 14: 4, 15: 5, 16: 6, 40: 2}.items():
            ids[g] = i
        self.f = moves3.Fighter(moves3.DFile(dfile(FID, moves, cancels, ids)),
                                moves3.DFile(dfile(0, [move()], [record(X.END, move=3)], [TM.NONE] * 64)), program(), CELL)
        self.assertEqual(commands3.commands(self.f, self.names([('', 'd/b+3, 4'), ('', 'd/b+2+3'), ('', '2, 2')]),
                                            log=QUIET),
                         [('m3', 0), ('m5', 1, {'taps': True}), ('m6', 2)])

    def test_same_every_time(self):
        entries = [('', '1, 2'), ('', 'd, d/f, f+1'), ('', 'd+3, 4')]
        self.assertEqual(commands3.commands(self.f, self.names(entries), log=QUIET),
                         commands3.commands(fighter3(), self.names(entries), log=QUIET))


# ------------------------------------------------------------------------------------------------ bounds
class PairedBounds(unittest.TestCase):
    def test_the_donors_commands(self):
        f = fighter3()
        for i in (1, 2, 3):
            f.own.moves[i].first_active = 10
        g = object.__new__(moveset3.Graft3)
        g.f, g.prefix, g.log = f, 'Xx', QUIET
        g.newidx = {Ref(False, i): i for i in range(len(f.own.moves))}
        g.T = {'moves': [dict(hit_condition=None if i == 3 else 0) for i in range(len(f.own.moves))]}
        g.d = types.SimpleNamespace(tables={'moves': [dict(hit_condition=h) for h in (None, 0, 1, 1, 1)]})
        bound = [([(moveset3.tagsystem.BOUND, 0)], 1, 0)]
        conditions = {0: [([], 0, 0)], 1: bound, None: []}
        pairs = [(Ref(False, 1), 1), (Ref(False, 2), 2), (Ref(False, 3), 3), (Ref(False, 4), 4), (Ref(True, 0), 2)]
        with mock.patch.object(moveset3, 'pair', return_value=pairs), \
                mock.patch.object(moveset3.M, 'hitconds', side_effect=lambda m, h: conditions[h]):
            self.assertEqual(g.paired_bounds(), {g.name_of(Ref(False, 2)): True})
            # (1: the donor's is none; 3: hits nothing here; 4: no attack; the common file's: not his)


if __name__ == '__main__':
    unittest.main()
