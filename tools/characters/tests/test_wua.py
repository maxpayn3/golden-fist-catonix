"""wua.py: a .wua (ZArchive) written here as the format lays it out, its blocks stored as they are (no zstd needed).

    python3 -m unittest tools/characters/tests/test_wua.py
"""
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

import wua  # noqa: E402

BASE, UPDATE = '0005000010110000_v0', '0005000e10110000_v32'
BIG = bytes(range(256)) * 700                               # (more than two blocks)
TREE = {BASE: {'code': {'Tekken.rpx': b'the old one'}, 'content': {'hdd': {'a.bin': BIG, 'b.ofs': b'old'}}},
        UPDATE: {'code': {'Tekken.rpx': b'the new one'}, 'content': {'hdd': {'B.ofs': b'newer'}}}}


def archive(tree):
    data, names, nodes = bytearray(), bytearray(), [None]

    def name(text):
        at = len(names)
        names.extend(bytes([len(text)]) + text.encode())
        return at

    def folder(i, at, entries):
        first = len(nodes)
        nodes[i] = struct.pack('>4I', at, first, len(entries), 0)
        nodes.extend([None] * len(entries))
        for k, (n, what) in enumerate(sorted(entries.items(), key=lambda e: e[0].lower())):
            if isinstance(what, dict):
                folder(first + k, name(n), what)
            else:
                nodes[first + k] = struct.pack('>4I', name(n) | 1 << 31, len(data), len(what), 0)
                data.extend(what)
    folder(0, 0x7FFFFFFF, tree)
    data.extend(bytes(-len(data) % wua.BLOCK))
    blocks, records = len(data) // wua.BLOCK, b''
    for k in range(0, blocks, wua.PER_RECORD):
        records += struct.pack('>Q16H', k * wua.BLOCK, *[0xFFFF if k + j < blocks else 0 for j in range(16)])
    out, sections = b'', []
    for part in (bytes(data), records, bytes(names), b''.join(nodes), b'', b''):
        sections += [len(out), len(part)]
        out += part
    return out + struct.pack('>12Q', *sections) + bytes(32) + struct.pack('>QII', len(out) + wua.FOOTER, wua.VERSION,
                                                                          wua.MAGIC)


class Reading(unittest.TestCase):
    def opened(self, data):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'g.wua')
            with open(path, 'wb') as f:
                f.write(data)
            w = wua.Wua(path)
            self.addCleanup(w.file.close)
            return w

    def test_the_update_over_the_game(self):
        w = self.opened(archive(TREE))
        self.assertEqual(w.layers, [UPDATE, BASE])
        self.assertEqual(w.read('code/tekken.rpx'), b'the new one')
        self.assertEqual(sorted(w.names('content/hdd')), ['B.ofs', 'a.bin'])
        self.assertEqual(w.read('content/hdd/b.ofs'), b'newer')
        self.assertEqual(w.read('content/hdd/a.bin'), BIG)
        self.assertEqual(w.read('content/hdd/a.bin', 65000, 70000), BIG[65000:135000])
        self.assertEqual(w.read('content/hdd/a.bin', len(BIG)), b'')
        self.assertIsNone(w.read('content/hdd/none'))
        self.assertEqual(w.names('nowhere'), [])

    def test_refused(self):
        whole = archive(TREE)
        for data in (b'', whole[:-1], whole[:-4] + bytes(4), archive({'x': {'y.txt': b'z'}})):
            with self.assertRaises(RuntimeError):
                self.opened(data)


if __name__ == '__main__':
    unittest.main()
