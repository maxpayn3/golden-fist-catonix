"""(CATONIX) Grand Theft Auto: San Andreas for Android, read from the player's own .obb archive (a zip): its IMG
archives (texdb/gta3.img, texdb/player.img, anim/anim.img), RenderWare models (.dff), animations (.ifp, ANP3) and
the mobile texture databases (texdb/<name>/<name>.txt, .<fmt>.toc, .<fmt>.dat).

Formats as the RenderWare files and the game have them (librw's and the GTA modding wiki's descriptions); the
mobile texture database's records and its RLE as MobileTexDBEditor reads them (by rod1onov98, MIT licence, through
GTASAtool by phoonsz, MIT licence: the record layout, the encodings' GL numbers, the RLE scheme, the name hash),
written again here in Python. The rest written for this project.

Units: RenderWare's (metres, Z up, a ped facing +Y with its right at +X).
"""
import io
import os
import re
import struct
import zipfile

import numpy as np


class SAError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------ the archive
class Obb:
    """The game's files the player chose: its APK (base.apk and any split APKs, or an .apks / .xapk bundle of them:
    the game keeps its files under assets/), its .obb archives, a zip of its files, or the loose files themselves. A loose file is put where the game
    has it: an .img or .txt / .dat / .toc / .tmb under texdb/ (a database's files in texdb/<name>/), an .ifp under
    anim/ (anim.img too). Names are lower case; a later archive's file wins (the patch over the main .obb).
    files: paths, or (name, open binary file) pairs."""

    def __init__(self, files):
        self.zips, self.names = [], {}
        loose = []
        for f in files:
            name, handle = (f, None) if isinstance(f, (str, bytes, os.PathLike)) else f
            base = os.path.basename(str(name)).lower()
            try:
                z = zipfile.ZipFile(handle if handle is not None else name)
            except (zipfile.BadZipFile, OSError):
                loose.append((base, name, handle))
                continue
            inner = [i for i in z.infolist() if i.filename.lower().endswith('.apk')]
            if inner and not any(i.filename.lower().startswith('assets/') for i in z.infolist()):
                for i in inner:                      # (an .apks / .xapk bundle: the APKs inside it)
                    try:
                        self.zips.append((_rank(i.filename.lower()), i.filename.lower(), zipfile.ZipFile(z.open(i))))
                    except zipfile.BadZipFile:
                        continue
                continue
            self.zips.append((_rank(base), base, z))
        self.zips.sort(key=lambda t: t[:2])
        for _, _, z in self.zips:
            for i in z.infolist():
                if not i.is_dir():
                    self.names[i.filename.replace('\\', '/').lower()] = (z, i)
        for base, name, handle in loose:
            self.names[_place(base)] = (None, (name, handle))
        if not self.names:
            raise SAError('none of the files chosen is San Andreas\'s: choose its base.apk and split APKs (or its .obb)')

    def has(self, name):
        return name.lower() in self.names

    def find(self, base):
        """Every name whose last part is `base` (lower case)."""
        return [n for n in self.names if n.rsplit('/', 1)[-1] == base.lower()]

    def read(self, name):
        z, i = self.names[name.lower()]
        if z is not None:
            return z.read(i)
        path, handle = i
        if handle is not None:
            handle.seek(0)
            return handle.read()
        with open(path, 'rb') as f:
            return f.read()

    def reader(self, name):
        z, i = self.names[name.lower()]
        if z is not None:
            return Reader(z.open(i), i.file_size)
        path, handle = i
        f = handle if handle is not None else open(path, 'rb')
        f.seek(0, 2)
        return Reader(f, f.tell())


class Reader:
    """read(offset, n) of one file of Obb, without reading it whole (a zip member through its own seekable stream)."""

    def __init__(self, open_file, size):
        self._f, self.size = open_file, size

    def read(self, off, n):
        self._f.seek(off)
        return self._f.read(n)


def _rank(base):
    """Which archive's file wins: the main .obb or the base APK first, patches and splits over them."""
    return 0 if ('main' in base or base.startswith('base') or base.endswith('/base.apk')) else 1


def _place(base):
    """Where the game keeps a loose file of this name."""
    stem, ext = os.path.splitext(base)
    if ext == '.ifp' or base == 'anim.img':
        return 'anim/' + base
    if ext in ('.txt', '.dat', '.toc', '.tmb'):
        return 'texdb/%s/%s' % (stem.split('.')[0], base)
    return 'texdb/' + base


# ------------------------------------------------------------------------------------------------ IMG v2
class Img:
    """An IMG archive, version 2: 'VER2', u32 count, 32-byte entries (u32 offset in 2048-byte sectors, u16 streaming
    size, u16 size in the archive, char[24] name). data: its bytes, or a Reader."""

    def __init__(self, data):
        self.src = data if hasattr(data, 'read') else Reader(io.BytesIO(data), len(data))
        head = self.src.read(0, 8)
        if head[:4] != b'VER2':
            raise SAError('not an IMG archive of San Andreas (%r)' % head[:4])
        n = struct.unpack_from('<I', head, 4)[0]
        d = self.src.read(8, 32 * n)
        self.entries = {}
        for k in range(n):
            off, s1, s2 = struct.unpack_from('<IHH', d, 32 * k)
            name = d[8 + 32 * k:32 + 32 * k].split(b'\0')[0].decode('latin-1').lower()
            self.entries[name] = (off * 2048, (s1 or s2) * 2048)

    def __contains__(self, name):
        return name.lower() in self.entries

    def get(self, name):
        off, size = self.entries[name.lower()]
        return self.src.read(off, size)


# ------------------------------------------------------------------------------------------------ RenderWare
STRUCT, STRING, EXTENSION, TEXTURE, MATERIAL, MATLIST, FRAMELIST, GEOMETRY, CLUMP, ATOMIC, GEOMLIST = \
    0x01, 0x02, 0x03, 0x06, 0x07, 0x08, 0x0E, 0x0F, 0x10, 0x14, 0x1A
SKIN, HANIM, NODE_NAME = 0x116, 0x11E, 0x253F2FE


def chunks(data, off, end):
    while off + 12 <= end:
        t, s, v = struct.unpack_from('<III', data, off)
        b = min(off + 12 + s, end)
        yield t, off + 12, b, v
        off += 12 + s


def child(data, a, b, kind):
    for t, x, y, _ in chunks(data, a, b):
        if t == kind:
            return x, y
    return None


def _string(data, a, b):
    return data[a:b].split(b'\0')[0].decode('latin-1')


class Dff:
    """A RenderWare clump: frames (names, parents, local 4x4, HAnim ids), the HAnim hierarchy (node ids in order),
    geometries (each: pos, nrm, uv, tris (n, 3), mat (n,), materials [texture name], skin: bones (n, 4), weights
    (n, 4), inverse bind matrices (k, 4, 4) of the HAnim nodes in order)."""

    def __init__(self, data):
        t, s, v = struct.unpack_from('<III', data, 0)
        if t != CLUMP:
            raise SAError('not a RenderWare model (chunk 0x%x)' % t)
        self.version = v
        end = 12 + s
        self.frames, self.geometries, self.hanim, self.atomics = [], [], None, []
        for t, a, b, _ in chunks(data, 12, end):
            if t == FRAMELIST:
                self._frames(data, a, b)
            elif t == GEOMLIST:
                for t2, a2, b2, _ in chunks(data, a, b):
                    if t2 == GEOMETRY:
                        self.geometries.append(self._geometry(data, a2, b2))
            elif t == ATOMIC:
                st = child(data, a, b, STRUCT)
                if st:
                    frame, geom = struct.unpack_from('<II', data, st[0])
                    self.atomics.append((frame, geom))

    def _frames(self, data, a, b):
        st = child(data, a, b, STRUCT)
        n = struct.unpack_from('<I', data, st[0])[0]
        for k in range(n):
            vals = struct.unpack_from('<12fiI', data, st[0] + 4 + 56 * k)
            m = np.eye(4)
            m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = vals[0:3], vals[3:6], vals[6:9], vals[9:12]
            self.frames.append(dict(local=m, parent=vals[12], name='', node=None))
        k = 0
        for t, x, y, _ in chunks(data, st[1], b):
            if t != EXTENSION:
                continue
            if k >= n:
                break
            f = self.frames[k]
            for t2, x2, y2, _ in chunks(data, x, y):
                if t2 == NODE_NAME:
                    f['name'] = _string(data, x2, y2)
                elif t2 == HANIM and y2 - x2 >= 12:
                    _ver, node, count = struct.unpack_from('<IiI', data, x2)
                    f['node'] = node
                    if count:
                        nodes = []
                        for j in range(count):
                            nid, nix, nfl = struct.unpack_from('<iii', data, x2 + 20 + 12 * j)
                            nodes.append((nid, nix, nfl))
                        self.hanim = nodes
            k += 1

    def _geometry(self, data, a, b):
        st = child(data, a, b, STRUCT)
        p = st[0]
        flags, nuv, native, ntri, nvert, nmorph = struct.unpack_from('<HBBIII', data, p)
        p += 16
        if self.version < 0x34000:
            p += 12
        if native:
            raise SAError('a model stored in the phone\'s own layout (native geometry): not read yet')
        g = dict(flags=flags)
        if flags & 0x08:
            p += 4 * nvert
        nuv = nuv or (2 if flags & 0x80 else 1 if flags & 0x04 else 0)
        uv = np.zeros((nvert, 2), np.float32)
        if nuv:
            uv = np.frombuffer(data, '<f4', nvert * 2, p).reshape(nvert, 2).copy()
            p += 8 * nvert * nuv
        tri = np.frombuffer(data, '<u2', ntri * 4, p).reshape(ntri, 4)
        p += 8 * ntri
        g['tris'] = tri[:, [1, 0, 3]].astype(np.int64)
        g['mat'] = tri[:, 2].astype(np.int64)
        p += 16                                                   # bounding sphere
        has_v, has_n = struct.unpack_from('<II', data, p)
        p += 8
        g['pos'] = np.frombuffer(data, '<f4', nvert * 3, p).reshape(nvert, 3).astype(np.float64) if has_v else None
        p += 12 * nvert if has_v else 0
        g['nrm'] = np.frombuffer(data, '<f4', nvert * 3, p).reshape(nvert, 3).astype(np.float64) if has_n else None
        g['uv'] = uv.astype(np.float64)
        g['materials'], g['skin'] = [], None
        for t, x, y, _ in chunks(data, st[1], b):
            if t == MATLIST:
                g['materials'] = self._materials(data, x, y)
            elif t == EXTENSION:
                sk = child(data, x, y, SKIN)
                if sk:
                    g['skin'] = self._skin(data, sk[0], sk[1], nvert)
        return g

    def _materials(self, data, a, b):
        st = child(data, a, b, STRUCT)
        n = struct.unpack_from('<I', data, st[0])[0]
        refs = struct.unpack_from('<%di' % n, data, st[0] + 4)
        mats = []
        for t, x, y, _ in chunks(data, st[1], b):
            if t != MATERIAL:
                continue
            name = None
            tex = child(data, x, y, TEXTURE)
            if tex:
                strings = [(x2, y2) for t2, x2, y2, _ in chunks(data, tex[0], tex[1]) if t2 == STRING]
                if strings:
                    name = _string(data, *strings[0])
            mst = child(data, x, y, STRUCT)
            colour = tuple(data[mst[0] + 4:mst[0] + 8]) if mst else (255, 255, 255, 255)
            mats.append(dict(texture=name, colour=colour))
        out, new = [], iter(mats)
        for r in refs:                              # -1: the next material read; k: the same as material k
            out.append(next(new, dict(texture=None, colour=(255, 255, 255, 255))) if r < 0 else out[r])
        return out

    def _skin(self, data, a, b, nvert):
        nb, nused, _maxw, _ = struct.unpack_from('<4B', data, a)
        p = a + 4 + nused
        bones = np.frombuffer(data, 'u1', nvert * 4, p).reshape(nvert, 4).astype(np.int64)
        p += 4 * nvert
        weights = np.frombuffer(data, '<f4', nvert * 4, p).reshape(nvert, 4).astype(np.float64)
        p += 16 * nvert
        inv = []
        for _ in range(nb):
            if nused == 0:
                p += 4
            m = np.frombuffer(data, '<f4', 16, p).reshape(4, 4).astype(np.float64).T.copy()
            m[3] = (0, 0, 0, 1)
            inv.append(m)
            p += 64
        return dict(bones=bones, weights=weights, inverse=np.array(inv))

    def world(self, k):
        """Frame k's world 4x4 (its parents' locals times its own)."""
        m = self.frames[k]['local']
        p = self.frames[k]['parent']
        while p >= 0:
            m = self.frames[p]['local'] @ m
            p = self.frames[p]['parent']
        return m

    def skeleton(self):
        """The HAnim nodes in order: [(name, node id, parent index in this list or -1, bind world 4x4)], from the
        skin's inverse bind matrices where there are some, else the frames."""
        if not self.hanim:
            raise SAError('the model has no skeleton (no HAnim hierarchy)')
        by_node = {f['node']: k for k, f in enumerate(self.frames) if f['node'] is not None}
        inv = next((g['skin']['inverse'] for g in self.geometries if g['skin'] is not None), None)
        out = []
        for i, (nid, _nix, _flags) in enumerate(self.hanim):
            k = by_node.get(nid)
            name = self.frames[k]['name'] if k is not None else 'node%d' % nid
            if inv is not None and i < len(inv):
                W = np.linalg.inv(inv[i])
            else:
                W = self.world(k) if k is not None else np.eye(4)
            out.append((name, nid, -1, W))
        return self._parents(out)

    def _parents(self, nodes):
        """Parents from the frame hierarchy (more reliable than the HAnim flags)."""
        by_node = {f['node']: k for k, f in enumerate(self.frames) if f['node'] is not None}
        frame_to_i = {by_node[n[1]]: i for i, n in enumerate(nodes) if n[1] in by_node}
        out = []
        for i, (name, nid, _p, W) in enumerate(nodes):
            k = by_node.get(nid)
            parent = -1
            if k is not None:
                q = self.frames[k]['parent']
                while q >= 0 and q not in frame_to_i:
                    q = self.frames[q]['parent']
                parent = frame_to_i.get(q, -1) if q >= 0 else -1
            out.append((name, nid, parent, W))
        return out


# ------------------------------------------------------------------------------------------------ IFP (ANP3)
TICKS = 60.0


def ifp(data):
    """An ANP3 animation file -> {name lower: [(bone name, bone id, times (k,), quats (k, 4) x y z w, trans (k, 3) or
    None)]}."""
    if data[:4] != b'ANP3':
        raise SAError('not a San Andreas animation file (%r)' % data[:4])
    count = struct.unpack_from('<I', data, 32)[0]
    p, out = 36, {}
    for _ in range(count):
        name = data[p:p + 24].split(b'\0')[0].decode('latin-1')
        nobj, _size, compressed = struct.unpack_from('<III', data, p + 24)
        p += 36
        objs = []
        for _ in range(nobj):
            bname = data[p:p + 24].split(b'\0')[0].decode('latin-1')
            ftype, nfr, bid = struct.unpack_from('<IIi', data, p + 24)
            p += 36
            if ftype in (1, 2) and compressed:
                width = 5 if ftype == 1 else 8
                a = np.frombuffer(data, '<i2', nfr * width, p).reshape(nfr, width).astype(np.float64)
                p += 2 * width * nfr
                q, t = a[:, 0:4] / 4096.0, a[:, 4] / TICKS
                tr = a[:, 5:8] / 1024.0 if ftype == 2 else None
            elif ftype in (1, 2, 3, 4):
                width = 5 if ftype in (1, 3) else 8
                a = np.frombuffer(data, '<f4', nfr * width, p).reshape(nfr, width).astype(np.float64)
                p += 4 * width * nfr
                q, t = a[:, 0:4], a[:, 4]
                tr = a[:, 5:8] if width == 8 else None
            else:
                raise SAError('animation %s: frame type %d unknown' % (name, ftype))
            q = q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-9)
            objs.append((bname, bid, t, q, tr))
        out[name.lower()] = objs
    return out


# ------------------------------------------------------------------------------------------------ texture databases
RGBA8888, RGBA4444, RGB565, DXT1, DXT5, RGBA5551, ETC1, PVRTC2, PVRTC4, LA8 = \
    0x1401, 0x8033, 0x8363, 0x83F0, 0x83F3, 0x8034, 0x8D64, 0x8C01, 0x8C02, 0x190A
FORMAT_ORDER = ('etc', 'dxt', 'unc', 'pvr')        # which of a database's formats to read first


def hash16(name):
    h = 0
    for c in name:
        h = (h + (h << 5) + c) & 0xFFFFFFFF
    return (h + (h >> 5)) & 0xFFFF


def mip_size(enc, w, h):
    blocks = ((w + 3) // 4) * ((h + 3) // 4)
    return {RGBA8888: w * h * 4, RGB565: w * h * 2, RGBA4444: w * h * 2, RGBA5551: w * h * 2, LA8: w * h * 2,
            DXT1: blocks * 8, ETC1: blocks * 8, DXT5: blocks * 16}.get(enc, 0)


def rle_block(enc):
    return {DXT1: 8, ETC1: 8, DXT5: 16, RGB565: 2, RGBA4444: 2, RGBA5551: 2}.get(enc, 4)


def unrle(stored, expected, block):
    control = stored[0]
    block = max(block, 4)
    out, p = bytearray(), 4
    while p < len(stored) and len(out) < expected:
        if stored[p] != control:
            out += stored[p:p + block]
            p += block
        else:
            count = stored[p + 1]
            p += 2
            out += stored[p:p + block] * count
            p += block
    if len(out) < expected:
        raise SAError('a texture\'s packed data ended early')
    return bytes(out[:expected])


def _565(v):
    r = ((v >> 11) & 31) * 255 // 31
    g = ((v >> 5) & 63) * 255 // 63
    b = (v & 31) * 255 // 31
    return np.stack([r, g, b], -1)


def _blocks_to_image(px, w, h):
    """px (by, bx, 4, 4, 4) -> (h, w, 4)."""
    by, bx = px.shape[:2]
    img = px.transpose(0, 2, 1, 3, 4).reshape(by * 4, bx * 4, 4)
    return img[:h, :w]


def dxt(data, w, h, alpha):
    by, bx = (h + 3) // 4, (w + 3) // 4
    size = 16 if alpha else 8
    b = np.frombuffer(data, np.uint8, by * bx * size).reshape(by, bx, size)
    c = b[..., size - 8:]
    c0 = c[..., 0].astype(np.int64) | (c[..., 1].astype(np.int64) << 8)
    c1 = c[..., 2].astype(np.int64) | (c[..., 3].astype(np.int64) << 8)
    p0, p1 = _565(c0), _565(c1)
    four = (c0 > c1)[..., None] | alpha
    pal = np.stack([p0, p1, np.where(four, (2 * p0 + p1) // 3, (p0 + p1) // 2),
                    np.where(four, (p0 + 2 * p1) // 3, 0)], -2)                  # (by, bx, 4, 3)
    a = np.full(pal.shape[:-1], 255)
    if not alpha:
        a[..., 3] = np.where(four[..., 0], 255, 0)
    idx = c[..., 4].astype(np.int64) | (c[..., 5].astype(np.int64) << 8) | (c[..., 6].astype(np.int64) << 16) | \
        (c[..., 7].astype(np.int64) << 24)
    sel = (idx[..., None] >> (2 * np.arange(16))) & 3                           # (by, bx, 16) row-major
    rgb = np.take_along_axis(pal, sel[..., None], -2)
    al = np.take_along_axis(a, sel, -1)
    if alpha:
        a0, a1 = b[..., 0].astype(np.int64), b[..., 1].astype(np.int64)
        bits = np.zeros(b.shape[:2], np.int64)
        for k in range(6):
            bits |= b[..., 2 + k].astype(np.int64) << (8 * k)
        ai = (bits[..., None] >> (3 * np.arange(16))) & 7
        k = np.arange(8)
        eight = np.where(k == 0, a0[..., None], np.where(k == 1, a1[..., None], ((8 - k) * a0[..., None] + (k - 1) * a1[..., None]) // 7))
        six = np.where(k == 0, a0[..., None], np.where(k == 1, a1[..., None],
                       np.where(k < 6, ((6 - k) * a0[..., None] + (k - 1) * a1[..., None]) // 5, np.where(k == 6, 0, 255))))
        table = np.where((a0 > a1)[..., None], eight, six)
        al = np.take_along_axis(table, ai, -1)
    px = np.concatenate([rgb, al[..., None]], -1).reshape(by, bx, 4, 4, 4)
    return _blocks_to_image(px, w, h).astype(np.uint8)


ETC_TABLE = np.array([[2, 8, -2, -8], [5, 17, -5, -17], [9, 29, -9, -29], [13, 42, -13, -42], [18, 60, -18, -60],
                      [24, 80, -24, -80], [33, 106, -33, -106], [47, 183, -47, -183]])


def etc1(data, w, h):
    by, bx = (h + 3) // 4, (w + 3) // 4
    b = np.frombuffer(data, '>u4', by * bx * 2).reshape(by, bx, 2).astype(np.int64)
    hi, lo = b[..., 0], b[..., 1]
    diff = (hi >> 1) & 1
    flip = hi & 1
    t0, t1 = (hi >> 5) & 7, (hi >> 2) & 7

    def f(s, m):
        return (hi >> s) & m
    ind0 = np.stack([f(28, 15), f(20, 15), f(12, 15)], -1) * 17
    ind1 = np.stack([f(24, 15), f(16, 15), f(8, 15)], -1) * 17
    first = np.stack([f(27, 31), f(19, 31), f(11, 31)], -1)
    delta = np.stack([f(24, 7), f(16, 7), f(8, 7)], -1)
    delta = np.where(delta >= 4, delta - 8, delta)
    second = np.clip(first + delta, 0, 31)
    d0, d1 = (first << 3) | (first >> 2), (second << 3) | (second >> 2)
    base0 = np.where(diff[..., None] == 1, d0, ind0)
    base1 = np.where(diff[..., None] == 1, d1, ind1)
    out = np.zeros((by, bx, 4, 4, 4), np.int64)            # (.., y, x, rgba)
    for y in range(4):
        for x in range(4):
            sub = np.where(flip == 1, int(y >= 2), int(x >= 2))
            n = x * 4 + y
            idx = (((lo >> (16 + n)) & 1) << 1) | ((lo >> n) & 1)
            table = np.where(sub == 1, t1, t0)
            m = ETC_TABLE[table, idx]
            base = np.where(sub[..., None] == 1, base1, base0)
            out[:, :, y, x, :3] = np.clip(base + m[..., None], 0, 255)
            out[:, :, y, x, 3] = 255
    img = out.transpose(0, 2, 1, 3, 4).reshape(by * 4, bx * 4, 4)
    return img[:h, :w].astype(np.uint8)


def decode(enc, data, w, h):
    if enc == RGBA8888:
        return np.frombuffer(data, np.uint8, w * h * 4).reshape(h, w, 4).copy()
    if enc in (RGB565, RGBA4444, RGBA5551):
        v = np.frombuffer(data, '<u2', w * h).reshape(h, w).astype(np.int64)
        if enc == RGB565:
            return np.concatenate([_565(v), np.full((h, w, 1), 255)], -1).astype(np.uint8)
        if enc == RGBA4444:
            return np.stack([(v >> 12) & 15, (v >> 8) & 15, (v >> 4) & 15, v & 15], -1).astype(np.uint8) * 17
        return np.stack([((v >> 11) & 31) * 255 // 31, ((v >> 6) & 31) * 255 // 31, ((v >> 1) & 31) * 255 // 31,
                         (v & 1) * 255], -1).astype(np.uint8)
    if enc == LA8:
        v = np.frombuffer(data, np.uint8, w * h * 2).reshape(h, w, 2)
        return np.stack([v[..., 0], v[..., 0], v[..., 0], v[..., 1]], -1)
    if enc in (DXT1, DXT5):
        return dxt(data, w, h, enc == DXT5)
    if enc == ETC1:
        return etc1(data, w, h)
    raise SAError('a texture in a format not read yet (0x%04x)' % enc)


class TexDb:
    """One texture database of the archive: texdb/<db>/<db>.txt and its .<fmt>.dat / .toc."""

    def __init__(self, obb, txt):
        self.obb, self.txt = obb, txt
        folder, base = txt.rsplit('/', 1)
        stem = base[:-4]
        self.names, self.lines = [], []
        for line in obb.read(txt).decode('latin-1').splitlines():
            m = re.match(r'\s*"([^"]+)"(.*)', line)
            if m:
                self.names.append(m.group(1))
                self.lines.append(m.group(2))
        self.index = {n.lower(): k for k, n in enumerate(self.names)}
        self.dat = None
        for fmt in FORMAT_ORDER:
            dat, toc = '%s/%s.%s.dat' % (folder, stem, fmt), '%s/%s.%s.toc' % (folder, stem, fmt)
            if obb.has(dat):
                self.fmt, self.dat = fmt, obb.reader(dat)
                self.offsets = self._offsets(obb.read(toc) if obb.has(toc) else None)
                break

    def _offsets(self, toc):
        if toc is not None and len(toc) >= 4 + 4 * len(self.names):
            size = struct.unpack_from('<I', toc, 0)[0]
            if size == self.dat.size:
                return list(struct.unpack_from('<%di' % len(self.names), toc, 4))
        offs, p = [], 0
        for name, line in zip(self.names, self.lines):
            if 'affiliate=' in line:
                offs.append(-1)
                continue
            offs.append(p)
            p += 12 + struct.unpack_from('<I', self.dat.read(p + 8, 4))[0]
        return offs

    def __contains__(self, name):
        return self.dat is not None and name.lower() in self.index

    def image(self, name):
        """The texture's first level as an (h, w, 4) uint8 RGBA array."""
        k = self.index[name.lower()]
        line = self.lines[k]
        m = re.search(r'affiliate=("?)([^"\s]+)\1', line)
        if self.offsets[k] < 0 and m:
            return self.image(m.group(2))
        p = self.offsets[k]
        _hash, enc, w, hm, stored, rle = struct.unpack('<HHHHII', self.dat.read(p, 16))
        h = hm & 0x7FFF
        body = self.dat.read(p + 12, stored)
        need = mip_size(enc, w, h)
        if not need:
            raise SAError('texture %s: format 0x%04x not read yet' % (name, enc))
        raw = unrle(body, need, rle_block(enc)) if rle else body[4:4 + need]
        return decode(enc, raw, w, h)


class Textures:
    """Every texture database of the archive, looked up by texture name (the first database that has it)."""

    def __init__(self, obb, prefer=('player', 'gta3', 'gta_int', 'txd')):
        txts = [n for n in obb.names if ('/' + n).count('/texdb/') and n.endswith('.txt')]
        txts.sort(key=lambda n: next((k for k, p in enumerate(prefer) if '/' + p + '/' in n or n.endswith('/' + p + '.txt')),
                                     len(prefer)))
        self.dbs = []
        for t in txts:
            try:
                db = TexDb(obb, t)
            except (KeyError, struct.error, SAError):
                continue
            if db.dat is not None:
                self.dbs.append(db)

    def find(self, name):
        for db in self.dbs:
            if name in db:
                return db
        return None

    def image(self, name):
        db = self.find(name)
        if db is None:
            raise SAError('texture %s is in none of the archive\'s texture databases' % name)
        return db.image(name)
