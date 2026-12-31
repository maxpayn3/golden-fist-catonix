"""Reads a .wua (Cemu's ZArchive) in Python, for the checks a player runs in Termux: the interface of the pack maker's
_ttt2game module (launcher/fighters/packmaker.cpp): Wua(path), .names(folder), .read(path[, offset, size]). The game's
folders are taken together as runtime/src/wua.cpp takes them: the update's over the base game's.

The format (ZArchive's zarchivecommon.h, big-endian): a FOOTER at the end names the sections: the data in BLOCK-byte
blocks, each compressed with zstd alone (one as long as a block is stored as it is); an offset record per 16 blocks (the
first one's offset, each one's compressed size less 1); the names (a length byte, or two, before each); the tree (16
bytes a node: a file's offset in the data and size, a folder's first node and count). Read-only.

Written for this project (no third-party code; zstd is the system's library or Python's own).
"""
import collections
import ctypes
import ctypes.util
import os
import re
import struct

BLOCK, PER_RECORD, RECORD, NODE, FOOTER = 1 << 16, 16, 40, 16, 144
MAGIC, VERSION = 0x169F52D6, 0x61BF3A01
KEPT = 64                                   # blocks kept decompressed
TITLE = re.compile(r'^([0-9a-f]{8})([0-9a-f]{8})_v(\d+)$', re.I)
GAME, UPDATE = 0x00050000, 0x0005000E       # a title id's upper half


def decompressor():
    """zstd's one-call decompression: f(data) -> bytes (a block at most)."""
    try:
        from compression import zstd                                        # (Python 3.14)
        return zstd.decompress
    except ImportError:
        pass
    prefix = os.environ.get('PREFIX', '')
    for name in (prefix + '/lib/libzstd.so' if prefix else None, 'libzstd.so.1', 'libzstd.so', 'zstd'):
        try:
            name = ctypes.util.find_library(name) if name == 'zstd' else name
            library = ctypes.CDLL(name) if name else None
        except OSError:
            continue
        if library is not None:
            break
    else:
        raise RuntimeError('zstd is not installed (Termux: pkg install zstd)')
    f, error = library.ZSTD_decompress, library.ZSTD_isError
    f.restype, f.argtypes = ctypes.c_size_t, (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t)
    error.restype, error.argtypes = ctypes.c_uint, (ctypes.c_size_t,)

    def decompress(data):
        out = ctypes.create_string_buffer(BLOCK)
        n = f(out, BLOCK, bytes(data), len(data))
        if error(n):
            raise RuntimeError('the .wua is damaged')
        return out.raw[:n]
    return decompress


class Wua:
    def __init__(self, path):
        self.file = open(path, 'rb')
        try:
            self._open()
        except BaseException:
            self.file.close()
            raise

    def _open(self):
        self.file.seek(0, 2)
        size = self.file.tell()
        if size < FOOTER:
            raise RuntimeError('not a .wua archive')
        foot = self._at(size - FOOTER, FOOTER)
        sections = struct.unpack_from('>12Q', foot, 0)
        total, version, magic = struct.unpack_from('>QII', foot, 128)
        if magic != MAGIC or version != VERSION or total != size:
            raise RuntimeError('not a .wua archive')
        self.data = sections[0]
        self.records = self._at(sections[2], sections[3])
        self._names = self._at(sections[4], sections[5])
        self.tree = self._at(sections[6], sections[7])
        self._blocks = collections.OrderedDict()
        self._decompress = decompressor()
        self.layers = self._layers()
        if not self.layers:
            raise RuntimeError('the .wua holds no game (no title with code/Tekken.rpx)')

    def _at(self, offset, n):
        self.file.seek(offset)
        return self.file.read(n)

    # ------------------------------------------------------------------------------------------------ the tree
    def _node(self, i):
        """(name, whether a file, its three words) of node i."""
        flag, a, b, c = struct.unpack_from('>4I', self.tree, NODE * i)
        at = flag & 0x7FFFFFFF
        if at == 0x7FFFFFFF:
            return '', bool(flag >> 31), (a, b, c)
        n = self._names[at]
        at += 1
        if n & 0x80:
            n = n & 0x7F | self._names[at] << 7
            at += 1
        return self._names[at:at + n].decode('utf-8', 'replace'), bool(flag >> 31), (a, b, c)

    def _entries(self, i):
        _, is_file, (first, count, _) = self._node(i)
        return [] if is_file else range(first, first + count)

    def _find(self, path):
        at = 0
        for part in [p for p in path.split('/') if p]:
            at = next((k for k in self._entries(at) if self._node(k)[0].lower() == part.lower()), None)
            if at is None:
                return None
        return at

    def _layers(self):
        folders = [self._node(k)[0] for k in self._entries(0) if not self._node(k)[1]]
        game = next((n for n in folders if self._find(n + '/code/Tekken.rpx') is not None), None)
        if game is None:
            return []
        title = lambda n: (lambda m: m and (int(m.group(1), 16), int(m.group(2), 16), int(m.group(3))))(TITLE.match(n))
        own = title(game)
        if not own or own[0] not in (GAME, UPDATE):
            return [game]
        parts = [(title(n), n) for n in folders if title(n)]
        parts = [(t, n) for t, n in parts if t[0] in (GAME, UPDATE) and t[1] == own[1]]
        return [n for t, n in sorted(parts, key=lambda p: (p[0][0] != UPDATE, -p[0][2]))]

    # ------------------------------------------------------------------------------------------------ the data
    def _block(self, k):
        if k in self._blocks:
            self._blocks.move_to_end(k)
            return self._blocks[k]
        r, sub = divmod(k, PER_RECORD)
        base, *sizes = struct.unpack_from('>Q16H', self.records, RECORD * r)
        data = self._at(self.data + base + sum(sizes[:sub]) + sub, sizes[sub] + 1)
        if len(data) != BLOCK:
            data = self._decompress(data)
        self._blocks[k] = data
        if len(self._blocks) > KEPT:
            self._blocks.popitem(last=False)
        return data

    def names(self, folder):
        """The names of the files in `folder` of the game, each once."""
        out, seen = [], set()
        for layer in self.layers:
            at = self._find(layer + '/' + folder)
            for k in self._entries(at) if at is not None else ():
                name, is_file, _ = self._node(k)
                if is_file and name.lower() not in seen:
                    seen.add(name.lower())
                    out.append(name)
        return out

    def read(self, path, offset=0, size=None):
        """`size` bytes from `offset` of a file of the game (to its end), or None: there is none."""
        node = next((n for n in (self._find(layer + '/' + path) for layer in self.layers) if n is not None), None)
        if node is None:
            return None
        _, is_file, (low, length, high) = self._node(node)
        if not is_file:
            return None
        start, total = low | (high & 0xFFFF) << 32, length | (high >> 16) << 32
        if offset >= total:
            return b''
        n = total - offset if size is None else min(size, total - offset)
        out, at, end = [], start + offset, start + offset + n
        while at < end:
            k, inside = divmod(at, BLOCK)
            piece = self._block(k)[inside:inside + end - at]
            if not piece:
                raise RuntimeError('the .wua is damaged')
            out.append(piece)
            at += len(piece)
        return b''.join(out)
