"""Kratos, from the player's own God of War Collection (PS3) disc image, or the files of its game folder.

First step (this build): the image is opened and what holds Kratos is found and written to the log - the disc's
archives (.psarc), their WAD files, and in those the resources named after him (model, meshes, textures, animations),
with their sizes and the first bytes of each kind. Nothing is unlocked: an encrypted image is said to be one and left.
The reader of his model and moves is written from what that log shows, for the next build.

Formats learnt from the public descriptions of the PS3 God of War files (PSARC: Sony's archive; WAD: 0x20-byte tag
headers, u16 tag, u16 flags, u32 size, name[24], data aligned to 16). Written for this project (no third-party code).
"""
import os
import re
import struct
import time
import zlib

try:
    import lzma
except ImportError:  # (the phone's Python may lack it: zlib blocks are read all the same)
    lzma = None


class GowError(Exception):
    pass


def mb(n):
    return '%.1f MB' % (n / 1e6) if n < 1e9 else '%.2f GB' % (n / 1e9)


class _Handle:
    """read(off, n) on an open binary file."""

    def __init__(self, f):
        self.f = f
        f.seek(0, 2)
        self.size = f.tell()

    def read(self, off, n):
        self.f.seek(off)
        return self.f.read(n)


class _Extents:
    def __init__(self, src, parts, size):
        self.src, self.parts, self.size = src, parts, size

    def read(self, off, n):
        res = bytearray()
        for start, length in self.parts:
            if off >= length:
                off -= length
                continue
            take = min(n - len(res), length - off)
            res += self.src.read(start + off, take)
            off = 0
            if len(res) >= n:
                break
        return bytes(res)


class Iso:
    """ISO 9660 (PS2 and PS3 discs), multi-extent files joined."""

    def __init__(self, src):
        self.src = src
        pvd = src.read(16 * 2048, 2048)
        if pvd[1:6] != b'CD001':
            raise GowError('not a disc image (no ISO 9660 volume)')
        self.block = struct.unpack_from('<H', pvd, 128)[0] or 2048
        self.volume = pvd[40:72].decode('ascii', 'replace').strip()
        self.root = self._record(pvd[156:190])

    def _record(self, r):
        n = r[32]
        name = r[33:33 + n]
        name = '.' if name in (b'\0', b'\1') else name.decode('ascii', 'replace').split(';')[0]
        return {'lba': struct.unpack_from('<I', r, 2)[0], 'size': struct.unpack_from('<I', r, 10)[0],
                'flags': r[25], 'name': name}

    def listdir(self, rec):
        data = self.src.read(rec['lba'] * self.block, rec['size'])
        out, pos = [], 0
        while pos < len(data):
            ln = data[pos]
            if ln == 0:
                pos = (pos // self.block + 1) * self.block
                continue
            e = self._record(data[pos:pos + ln])
            pos += ln
            if e['name'] == '.':
                continue
            part = (e['lba'] * self.block, e['size'])
            if out and out[-1]['name'] == e['name'] and out[-1]['flags'] & 0x80:
                out[-1]['parts'].append(part)
                out[-1]['total'] += e['size']
                out[-1]['flags'] = e['flags']
                continue
            e['parts'], e['total'] = [part], e['size']
            out.append(e)
        return out

    def walk(self, rec=None, prefix=''):
        for e in self.listdir(rec or self.root):
            p = prefix + '/' + e['name']
            if e['flags'] & 2:
                yield from self.walk(e, p)
            else:
                yield p, e

    def open(self, e):
        return _Extents(self.src, e['parts'], e['total'])


class Psarc:
    """Sony's PSARC archive (big-endian table of contents, zlib or lzma blocks)."""

    def __init__(self, src):
        self.src = src
        h = src.read(0, 32)
        if h[:4] != b'PSAR':
            raise GowError('no PSARC header')
        (self.version, self.method, self.toc_len, self.entry_size, self.count, self.block,
         self.flags) = struct.unpack('>I4sIIIII', h[4:32])
        toc = src.read(32, self.toc_len - 32)
        self.entries = []
        for i in range(self.count):
            e = toc[i * self.entry_size:(i + 1) * self.entry_size]
            self.entries.append([struct.unpack_from('>I', e, 16)[0], int.from_bytes(e[20:25], 'big'),
                                 int.from_bytes(e[25:30], 'big'), None])
        width = 2 if self.block <= 0x10000 else (3 if self.block <= 0x1000000 else 4)
        rest = toc[self.count * self.entry_size:]
        self.sizes = [int.from_bytes(rest[i:i + width], 'big') for i in range(0, len(rest) - width + 1, width)]
        self._starts_of, self._cache = {}, {}
        names = [n for n in self.read(self.entries[0], 0, self.entries[0][1]).decode('utf-8', 'replace')
                 .replace('\r', '').split('\n') if n]
        for e, n in zip(self.entries[1:], names):
            e[3] = n
        self.files = self.entries[1:]

    def _starts(self, e):
        if e[0] not in self._starts_of:
            starts, off = [], e[2]
            for j in range((e[1] + self.block - 1) // self.block):
                starts.append(off)
                off += self.sizes[e[0] + j] or self.block
            self._starts_of[e[0]] = starts
        return self._starts_of[e[0]]

    def _block(self, e, k):
        key = (e[0], k)
        if key not in self._cache:
            stored = self.sizes[e[0] + k]
            expect = min(self.block, e[1] - k * self.block)
            raw = self.src.read(self._starts(e)[k], stored or self.block)
            if stored and stored < expect:
                if raw[:1] == b'\x78':
                    data = zlib.decompress(raw)
                elif lzma is not None:
                    data = lzma.LZMADecompressor(lzma.FORMAT_ALONE).decompress(raw)
                else:
                    raise GowError('an archive block is packed with lzma, which this phone\'s Python lacks')
            else:
                data = raw[:expect]
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = data
        return self._cache[key]

    def read(self, e, off, n):
        res = bytearray()
        while n > 0 and off < e[1]:
            k = off // self.block
            b = self._block(e, k)
            inner = off - k * self.block
            take = min(n, len(b) - inner)
            if take <= 0:
                break
            res += b[inner:inner + take]
            off += take
            n -= take
        return bytes(res)


KIND = {0x0002000f: 'model', 0x0001000f: 'mesh', 0x0003000f: 'mesh', 0x474d444c: 'mesh', 0x00000007: 'texture',
        0x00070007: 'texture', 0x00000008: 'material', 0x00000003: 'animations', 0x00040001: 'object',
        0x00000011: 'collision', 0x00000018: 'sound', 0x00040018: 'sound', 0x00000015: 'sound',
        0x00010004: 'script', 0x00020001: 'instance', 0x80000001: 'chunk'}
KRATOS = re.compile(rb'krat|hero', re.I)


def wad_scan(read, size, game, deadline):
    """The tags of a WAD (headers only): (tags, {kind: count}, [(name, kind, size, first 32 bytes)], note)."""
    server = 30 if game == 1 else 1
    pos, tags, kinds, kratos, seen = 0, 0, {}, [], set()
    while pos + 0x20 <= size:
        if time.time() > deadline:
            return tags, kinds, kratos, 'stopped at %s of %s (time)' % (mb(pos), mb(size))
        h = read(pos, 0x20)
        if len(h) < 0x20:
            break
        tag, _flags, ln = struct.unpack_from('<HHI', h)
        name = h[8:32].split(b'\0')[0]
        tags += 1
        if ln > size:
            return tags, kinds, kratos, 'a tag says %d bytes, more than the file: not this layout' % ln
        if tag == server and ln >= 4:
            head = read(pos + 0x20, 32)
            k = KIND.get(struct.unpack_from('<I', head)[0], 'other')
            kinds[k] = kinds.get(k, 0) + 1
            if KRATOS.search(name) and name not in seen:
                seen.add(name)
                kratos.append((name.decode('ascii', 'replace'), k, ln, head))
        pos = (pos + 0x20 + ln + 15) // 16 * 16
    return tags, kinds, kratos, None


class Kratos:
    """The first step: finds Kratos in the image and writes what it found to the log, then says he is not finished."""

    BUDGET = 240  # seconds for looking into the WADs

    def __init__(self, files, log=print):
        self.log = log
        found = self._look(files)
        raise GowError(found + ' Kratos himself (his model and moves) comes in the next build, read the way this '
                               'log shows: send the log.')

    # (what was picked: a disc image, a game folder's files, loose archives)
    def _look(self, files):
        log = self.log
        isos = [(n, f) for n, f in files if n.lower().endswith('.iso')]
        psarcs = [(n, f) for n, f in files if n.lower().endswith('.psarc')]
        wads = [(n, f) for n, f in files if n.lower().endswith(('.wad_ps3', '.wad'))]
        if not (isos or psarcs or wads):
            raise GowError('no God of War file was picked: put your God of War Collection disc image (.iso) in the '
                           'folder, or its game folder\'s files (PS3_GAME/USRDIR).')
        holding = []
        for n, f in isos:
            src = _Handle(f)
            try:
                iso = Iso(src)
            except GowError:
                log('  %s: not a disc image' % n)
                continue
            names = [(p, e) for p, e in iso.walk()]
            upper = {p.upper() for p, _ in names}
            log('  disc image %s: %s, volume "%s", %d files' % (n, mb(src.size), iso.volume, len(names)))
            if '/GODOFWAR.TOC' in upper:
                log('  a PS2 God of War disc: ' + ', '.join('%s %s' % (p, mb(e['total'])) for p, e in names
                                                             if re.search(r'\.TOC|PART\d\.PAK', p, re.I)))
                holding.append('PS2')
                continue
            if not any(p.startswith('/PS3_GAME/') for p in upper):
                log('  not a PS3 or PS2 God of War disc')
                continue
            sfo = [e for p, e in names if p.upper().endswith('PS3_GAME/PARAM.SFO')]
            if sfo:
                ids = re.findall(rb'(?:BCES|BCUS|BLES|BLUS|BCJS|BCAS|NPEB|NPUB)\d{5}', iso.open(sfo[0]).read(0, 4096))
                log('  PARAM.SFO: %s' % (ids[0].decode() if ids else 'id not seen (may be locked)'))
            for p, e in names:
                if p.lower().endswith('.psarc'):
                    psarcs.append((p, iso.open(e)))
                elif p.lower().endswith(('.wad_ps3', '.wad')):
                    wads.append((p, iso.open(e)))
            usr = sorted([(p, e['total']) for p, e in names if '/USRDIR/' in p.upper()], key=lambda x: -x[1])
            log('  USRDIR: %d files, %s; the biggest: %s' % (len(usr), mb(sum(s for _, s in usr)),
                                                           ', '.join('%s %s' % (p.split('USRDIR')[-1], mb(s))
                                                                     for p, s in usr[:8])))
        locked = 0
        deadline = time.time() + self.BUDGET
        for n, f in psarcs:
            src = f if hasattr(f, 'size') and not hasattr(f, 'seek') else _Handle(f)
            if src.read(0, 4) != b'PSAR':
                locked += 1
                log('  %s: locked (first bytes %s)' % (n, src.read(0, 8).hex()))
                continue
            try:
                holding += self._psarc(n, Psarc(src), deadline)
            except GowError as e:
                log('  %s: %s' % (n, e))
        for n, f in wads:
            src = f if hasattr(f, 'size') and not hasattr(f, 'seek') else _Handle(f)
            game = 2 if re.search(r'gow ?2|god_of_war_2', n, re.I) else 1
            holding += self._wad(n, src.read, src.size, game, deadline)
        if locked and not [h for h in holding if h != 'PS2']:
            raise GowError('the God of War archives in this image are encrypted (%d locked). This app never unlocks '
                           'files, so Kratos cannot be read from it.' % locked)
        if not holding:
            return 'No resource named after Kratos was found in what was picked.'
        if holding == ['PS2']:
            return 'A PS2 God of War disc was found.'
        return 'Kratos was found in your image (%d WAD files hold him).' % len([h for h in holding if h != 'PS2'])

    def _psarc(self, label, pa, deadline):
        log = self.log
        kinds = {}
        for e in pa.files:
            ext = os.path.splitext(e[3] or '')[1].lower() or '(none)'
            kinds[ext] = kinds.get(ext, 0) + 1
        log('  archive %s: %s, %d files, block %d KB; kinds: %s' % (
            label, pa.method.decode('ascii', 'replace'), len(pa.files), pa.block // 1024,
            ', '.join('%s %d' % kv for kv in sorted(kinds.items(), key=lambda kv: -kv[1])[:10])))
        wads = [e for e in pa.files if e[3] and e[3].lower().endswith(('.wad_ps3', '.wad'))]
        game = 2 if re.search(r'gow ?2|god_of_war_2|gow2', label + ' ' + ' '.join(e[3] for e in wads[:30]), re.I) else 1
        first = [e for e in wads if re.search(r'perm|hero|krat|shell', e[3], re.I)]
        order = first + sorted([e for e in wads if e not in first], key=lambda e: e[1])
        out = []
        for e in order:
            if time.time() > deadline:
                log('  (time: WADs left unopened)')
                break
            out += self._wad(e[3], lambda o, n, e=e: pa.read(e, o, n), e[1], game, deadline)
        return out

    def _wad(self, label, read, size, game, deadline):
        tags, kinds, kratos, note = wad_scan(read, size, game, deadline)
        if not kratos:
            return []
        log = self.log
        log('  %s: %s, %d tags; %s%s' % (os.path.basename(label), mb(size), tags,
                                         ', '.join('%s %d' % kv for kv in sorted(kinds.items())),
                                         '; ' + note if note else ''))
        shown = set()
        for name, k, ln, head in kratos[:60]:
            log('     %-24s %-10s %9d bytes%s' % (name, k, ln, '  ' + head.hex() if k not in shown else ''))
            shown.add(k)
        if len(kratos) > 60:
            log('     ... %d more' % (len(kratos) - 60))
        return [label]
