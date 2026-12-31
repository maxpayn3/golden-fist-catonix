"""A made-up Tekken 3 copy for the tests (disc.Tekken3's interface: exe, bns(), archive.portrait(), title(), close()):
one man-sized fighter of a box per joint with two costumes, a small moveset, a voice bank, a command list and a
portrait, each written as the disc lays it out. Nothing of the game is in it, and none of its numbers."""
import os
import struct
import sys
import types
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.tekken3 import anim3, bns, exe as X, model3, moves3, names3, pictures3, voice3  # noqa: E402
import test_tekken3_anim as TA  # noqa: E402
import test_tekken3_body as TB  # noqa: E402
import test_tekken3_model as TMD  # noqa: E402
import test_tekken3_moves as TM  # noqa: E402
import test_tekken3_names as TN  # noqa: E402
import test_tekken3_pictures as TP  # noqa: E402
import test_tekken3_voice as TV  # noqa: E402
from test_tekken3_moves import STAND, D, move, record  # noqa: E402

FID, CELL, SLOTS = 0x10, 5, (3, 9)
HAIR = 18                                                    # a slot the game moves itself, on the head
MODEL = model3.Constants([(s, s, False) for s in range(19)], 18, 64, 300, 0, 19198)


def anim_constants():
    """anim3.Constants of the made-up man: the program's channels, his slots (0 root, 1 torso, 2 head, 3/7 clavicles,
    11 pelvis, arms 4-6 / 8-10, legs 12-14 / 15-17)."""
    chain = (anim3.Joint(1, -1, (0, -300, 0)), anim3.Joint(3, 0, (0, -200, 60)), anim3.Joint(7, 0, (0, -200, -60)),
             anim3.Joint(11, -1, (0, 0, 0)))
    limbs = (anim3.Limb(3, 15, 1, 4, 5, True, (0, 0, 0)), anim3.Limb(6, 16, 2, 8, 9, True, (0, 0, 0)),
             anim3.Limb(9, 17, 3, 12, 13, False, (0, 0, 0)), anim3.Limb(12, 18, 3, 15, 16, False, (0, 0, 0)))
    return anim3.Constants([2] * anim3.CHANNELS, 19, (0, 1, 11, 2, 3, 7, 6, 10, 14, 17), np.eye(3), (2, 3, 7), chain,
                           limbs, {True: TA.ARM, False: TA.LEG})


def model(shapes=6):
    """The 3DMK bytes: a tetrahedron on every slot but the root and the hair, the head's with `shapes` shapes."""
    fake = TB.FakeModel()
    count = 19
    data = bytearray(struct.pack('<II4sI', count, 100, model3.MAGIC, 0) + bytes(count * model3.RECORD))

    def put(blob):
        data.extend(bytes(-len(data) % 4))
        at = len(data)
        data.extend(blob)
        return at
    corners = [(80, 0, 0), (0, 70, 0), (0, 0, 60), (-40, -40, -40)]
    for r in range(count):
        joint = fake.joints[r] if r < 18 else None
        off = [int(round(2 * v)) for v in joint.offset] if joint is not None else (0, -90, 0)
        parent = joint.parent if joint is not None else 2
        pointers = (0,) * 5
        if 0 < r < 18:
            v = put(TMD.vertex_block(2, corners))
            alt = 0
            if r == 2 and shapes > 1:
                more = [put(TMD.vertex_block(2, [(x, y + 5 * k, z) for x, y, z in corners])) for k in range(1, shapes)]
                alt = put(struct.pack('<%dI' % model3.ALTERNATES, *([v] + more + [v] * model3.ALTERNATES)
                                      [:model3.ALTERNATES]))
            n = put(TMD.normal_block(4, [(0, 0, 4096), (4096, 0, 0), (0, -4096, 0), (0, 4096, 0)]))
            p = put(TMD.prim_lists(c=[((a, b, c), (1, 2, 3), False, 0) for a, b, c in
                                      ((0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2))]))
            u = put(TMD.uv_block([0x0102], [0x0000, 0x0010, 0x0800], [[], [], [(0, (0, 1, 2))] * 4, []]))
            pointers = (v, alt, n, p, u)
        struct.pack_into('<5I3ii3iII', data, model3.HEADER + r * model3.RECORD, *pointers, off[0], off[1], -off[2],
                         -1 if parent is None else parent, 0, 0, 0, int(any(pointers)), 0)
    return bytes(data)


def moveset():
    """His D file and the common one: a stance, a jab, its 2, a dash and its 1, a crouch and a rising kick; the jab
    says his first shout; the 2 hits with a place past his joints (part 23), the rising kick with his hair."""
    still = TA.record(4, {1: (1, [-900]), 3: (1, [250]), 4: (1, [-300]), 6: (1, [250]), 10: (1, [700]),
                          13: (1, [700])})
    rows = [[record(STAND | 1, move=11), record(X.DASH, move=13), record(D(2) | 4, move=15)],
            [record(STAND | 2, move=12, win=(5, 20))], [], [record(D(5, 6) | 1, move=14)], [],
            [record(STAND, move=16)], [record(STAND | 8, move=17)], []]
    hits = {1: (moves3.HIGH, 0x7FF0), 2: (moves3.MID, 0x7FF1), 4: (moves3.MID, 0x7FF0), 7: (moves3.MID, 0x7FF2)}
    cancels, moves = [], []
    for i, rs in enumerate(rows):
        kind, shape = hits.get(i, (0, 0))
        moves.append(move(anim=2, cancel=len(cancels), hit_type=kind, hit_shape=shape, damage=10 if kind else 0,
                          active=(8, 10) if kind else (0, 0), **({'sounds': 0} if i == 1 else {})))
        cancels += rs + [record(X.END, move=3, win=(20, 255))]
    ids = [TM.NONE] * 64
    for g, i in {3: 0, 11: 1, 12: 2, 13: 3, 14: 4, 15: 5, 16: 6, 17: 7, 40: 5}.items():
        ids[g] = i
    sounds = struct.pack('<4H', 0x2000, moves3.SOUND_END, 0, 0)
    return (TM.dfile(FID, moves, cancels, ids, sounds, anims=still),
            TM.dfile(0, [move(anim=2)], [record(X.END, move=3)], [TM.NONE] * 64, anims=still))


def container(parts, count=8):
    out, table, at = b'', b'', 4 + 8 * count
    for k in range(count):
        p = parts.get(k, b'')
        p += bytes(-len(p) % 4)
        table += struct.pack('<II', at + len(out) if p else 0, len(p))
        out += p
    return struct.pack('<I', count) + table + out


def command_list():
    """Five entries: 1; 1, 2; f, F+1; 4 while rising; one no move of his has (u/f+4)."""
    one, two, four = (names3.BUTTON + (1 << b) for b in (0, 1, 3))
    entries = [(b'One', b'', [one]), (b'One two', b'', [one, two]), (b'Step in', b'', [0x84, 0x8C, one]),
               (b'Up', b'While rising', [four]), (b'Odd', b'', [0x87, four])]
    out = bytes([len(entries)])
    for name, state, codes in entries:
        out += TN.entry(name, state + bytes(codes))
    return out + bytes(names3.LIST_SIZE - len(out))


class Copy:
    """The copy: `with made_up() as t3` gives one, with the numbers the program's code holds made up too."""

    def __init__(self):
        values, widths = TN.texture()
        font = TP.tim(values, 4, at=names3.FONT_PLACE)
        name = TP.tim(np.tile(np.arange(16), (16, 4)), 4, at=pictures3.NAME_RECT)
        texels = TMD.tim(0, (0, 0, 16, 1), [0x7FFF] * 16, (0, 0, 16, 64), [[0x1111] * 16] * 64)
        head, body = TV.vab([(0, k, 60, 0, 1) for k in range(4)], [TV.block([1], flags=3)])
        grid = bytearray([X.NO_SLOT]) * (4 * X.GRID_CELLS)
        grid[4 * CELL:4 * CELL + len(SLOTS)] = bytes(SLOTS)
        puts = [(X.SELECT_GRID, bytes(grid)), (names3.WIDTHS, bytes(widths)),
                (voice3.PITCHES, struct.pack('<%dH' % voice3.PITCH_STEPS, *TV.TABLE)),
                (voice3.NOTE_AT, struct.pack('<I', 0x09 << 26 | 7 << 21 | 2 << 16 | 50)),
                (pictures3.SCREEN_MODE + 8, struct.pack('<2H', 384, 480))]
        puts += [(pictures3.PORTRAIT_DRAW[k], struct.pack('<I', 0x09 << 26 | 4 << 21 | 4 << 16 | v))
                 for k, v in (('first', 0), ('rows', 24), ('width', 12))]
        self.exe = TM.program(sequences={X.DASH: (0, [6, 5, 6])}, puts=puts,
                              builtins={0: bytes(4), 0x7FF0: bytes([6, 0, 0, 0]), 0x7FF1: bytes([23, 0, 0, 0]),
                                        0x7FF2: bytes([HAIR, 0, 0, 0])},
                              voices={FID - 1: ([1, 1, 1, 1], [0xC000 | k for k in range(4)]),
                                      FID: ([1, 1, 1, 1], [0xC000 | k for k in (0, 1, 2, 9)])})
        own, common = moveset()
        self.entries = {bns.MOVESET_COPIES + FID: own, bns.COMMON_MOVES: common}
        for slot in SLOTS:
            parts = {0: font + name + texels, voice3.VOICE_PART: body, names3.LIST_PART: command_list()}
            self.entries.update({bns.slot_entry(slot, 'model'): model(), bns.slot_entry(slot, 'voice_header'): head,
                                 bns.slot_entry(slot, 'container'): container(parts),
                                 bns.slot_entry(slot, 'moveset'): own})
        clut = [0, TP.RED, TP.WHITE] + [0] * 253
        self.archive = types.SimpleNamespace(portrait=lambda cell: TP.tim(TP.figure(), 8, clut))
        self.path, self.closed = 'made-up.cue', False

    def bns(self, n):
        return self.entries.get(n, b'')

    def title(self):
        return 'a made-up copy'

    def close(self):
        self.closed = True

    def __enter__(self):
        self.patches = [mock.patch.object(anim3.Constants, 'from_exe', staticmethod(lambda exe: anim_constants())),
                        mock.patch.object(model3.Constants, 'from_exe', staticmethod(lambda exe: MODEL))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


made_up = Copy
