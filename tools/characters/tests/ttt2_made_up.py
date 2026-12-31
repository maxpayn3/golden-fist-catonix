"""A made-up Tekken Tag Tournament 2 as far as try_fighters.py's questions go: one moveset for every motion row, the
fighters' tables of the executable, and archives that hold what they are told to."""
import collections
import types

from ttt2char.movesets import TABLE_ORDER, TTT2
from ttt2char.tekken3 import roster3
from ttt2char.ttt2 import motbin
from ttt2char.ttt2.archive import key_of


def moveset(lists):
    """A moveset whose move n has lists[n]: (direction, button, [(condition, param)], win_start, win_end, move id)."""
    tables = {t: [] for t in TABLE_ORDER}

    def row(table, **kw):
        return dict({name: b'' if 's' in fmt else 0 for name, _, fmt, _ in TTT2[table][1]}, **kw)
    for cancels in lists:
        tables['moves'].append(row('moves', cancel=len(tables['cancels'])))
        for direction, button, reqs, start, end, target in cancels + [(0x8000, 0, [], 0, 0, 0)]:
            tables['cancels'].append(row('cancels', direction=direction, button=button, req=len(tables['requirements']),
                                         win_start=start, win_end=end, move_id=target))
            tables['requirements'] += [row('requirements', condition=c, param=p) for c, p in reqs + [(END, 0)]]
    header = bytearray(motbin.BASE)
    header[4:8] = b'COM\0'
    return motbin.build(header, b'[X]\0', tables, b'MOTA' + bytes(28), [0] + [None] * 12)


END = 690                               # a requirement list's end (idmaps.END_REQ)


class Archives:
    """names: the files it has ({name: bytes}); every motion row's moveset is `m`."""

    def __init__(self, names, m=b''):
        self.names, self.m = {key_of(n): v for n, v in names.items()}, m

    def has(self, key):
        return key in self.names

    def read(self, key):
        if key not in self.names:
            raise KeyError('the game has no archive entry %08x' % key)
        return self.names[key]

    raw = read

    def read_name(self, name):
        return self.read(key_of(name))

    def entry(self, archive, index):
        return self.m


def rpx(fighters):
    """The executable's tables for `fighters` [(code, motion row)], by select id."""
    words, text = collections.defaultdict(int), {}
    for i in range(roster3.CODE_COUNT):
        words[roster3.CODES + 4 * i] = 0x9000 + 8 * i
        text[0x9000 + 8 * i] = (fighters[i][0] if i < len(fighters) else '').encode() + b'\0'
    for r, (_, row) in enumerate(fighters):
        at = roster3.RECORDS + roster3.RECORD_SIZE * r
        words.update({at + roster3.RECORD_ID: r, at + roster3.RECORD_ROW: row, at + roster3.RECORD_IN_USE: 1})
    return types.SimpleNamespace(u32=words.__getitem__, read=lambda a, n: text[a][:n].ljust(n, b'\0'))
