"""Made-up San Andreas files (no game data): a ped skeleton, clothes, an animation file, textures."""
import struct, io, zipfile, numpy as np, sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ttt2char.guests import sa
V = 0x1803ffff
def ch(t, body): return struct.pack('<III', t, len(body), V) + body
# (name, node id, parent index, world position (SA: Z up, facing +Y, right +X))
SK = [('Normal', None, -1, (0, 0, 0)), (' Pelvis', 1, 0, (0, 0, 1.0)), (' Spine', 2, 1, (0, 0, 1.1)),
      (' Spine1', 3, 2, (0, 0, 1.3)), (' Neck', 4, 3, (0, 0, 1.5)), (' Head', 5, 4, (0, 0, 1.6)),
      (' Jaw', 8, 5, (0, .05, 1.58)),
      (' R Clavicle', 21, 3, (.05, 0, 1.45)), (' R UpperArm', 22, 7, (.2, 0, 1.45)), (' R ForeArm', 23, 8, (.45, 0, 1.45)),
      (' R Hand', 24, 9, (.7, 0, 1.45)), (' R Finger', 25, 10, (.78, 0, 1.45)),
      (' L Clavicle', 31, 3, (-.05, 0, 1.45)), (' L UpperArm', 32, 12, (-.2, 0, 1.45)), (' L ForeArm', 33, 13, (-.45, 0, 1.45)),
      (' L Hand', 34, 14, (-.7, 0, 1.45)),
      (' L Thigh', 41, 1, (-.1, 0, .95)), (' L Calf', 42, 16, (-.1, 0, .5)), (' L Foot', 43, 17, (-.1, 0, .08)), (' L Toe0', 2000, 18, (-.1, .12, 0)),
      (' R Thigh', 51, 1, (.1, 0, .95)), (' R Calf', 52, 20, (.1, 0, .5)), (' R Foot', 53, 21, (.1, 0, .08)), (' R Toe0', 54, 22, (.1, .12, 0))]
def dff(parts_tex='vest', with_skin=True, verts_per_bone=8):
    n = len(SK)
    fl = struct.pack('<I', n)
    for name, nid, par, pos in SK:
        pp = np.array(SK[par][3]) if par >= 0 else np.zeros(3)
        loc = np.array(pos) - pp
        fl += struct.pack('<12fiI', 1, 0, 0, 0, 1, 0, 0, 0, 1, *loc, par, 0)
    nodes = [s for s in SK if s[1] is not None]
    exts = b''
    for k, (name, nid, par, pos) in enumerate(SK):
        body = ch(0x253F2FE, name.encode() + b'\0')
        if nid is not None:
            h = struct.pack('<IiI', 0x100, nid, len(nodes) if nid == 1 else 0)
            if nid == 1:
                h += struct.pack('<II', 0, 36) + b''.join(struct.pack('<iii', s[1], i, 0) for i, s in enumerate(nodes))
            body += ch(0x11E, h)
        exts += ch(3, body)
    frames = ch(0x0E, ch(1, fl) + exts)
    # mesh: a small cube round each node
    rng = np.random.default_rng(1)
    pos, bones, tris = [], [], []
    for i, s in enumerate(nodes):
        base = len(pos)
        c = np.array(s[3])
        for d in np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * .04:
            pos.append(c + d); bones.append(i)
        for a, b, cc in ((0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)):
            tris.append((base + a, base + b, base + cc))
    pos = np.array(pos); nv, nt = len(pos), len(tris)
    g = struct.pack('<HBBIII', 0x76, 1, 0, nt, nv, 1)
    g += (pos[:, :2] % 1).astype('<f4').tobytes()
    g += b''.join(struct.pack('<4H', b, a, 0, c) for a, b, c in tris)
    g += struct.pack('<4f', 0, 0, 0, 2) + struct.pack('<II', 1, 1)
    g += pos.astype('<f4').tobytes() + (pos - pos.mean(0)).astype('<f4').tobytes()
    mat = ch(7, ch(1, struct.pack('<I4BIIfff', 0, 255, 255, 255, 255, 0, 1, 1, 1, 1)) + ch(6, ch(1, b'\0' * 4) + ch(2, parts_tex.encode() + b'\0') + ch(2, b'\0' * 4)))
    ml = ch(8, ch(1, struct.pack('<Ii', 1, -1)) + mat)
    ext = b''
    if with_skin:
        nb = len(nodes)
        skin = struct.pack('<4B', nb, nb, 2, 0) + bytes(range(nb))
        skin += np.array([[b, 0, 0, 0] for b in bones], 'u1').tobytes() + np.array([[1, 0, 0, 0]] * nv, '<f4').tobytes()
        for s in nodes:
            m = np.eye(4); m[:3, 3] = s[3]
            skin += np.linalg.inv(m).T.astype('<f4').tobytes()
        ext = ch(0x116, skin)
    geom = ch(0x0F, ch(1, g) + ml + ch(3, ext))
    return ch(0x10, ch(1, struct.pack('<III', 1, 0, 0)) + frames + ch(0x1A, ch(1, struct.pack('<I', 1)) + geom))
def gun():
    pos = np.array([[0, 0, 0], [0, .2, 0], [0, .2, .05], [0, 0, .05]], float)
    g = struct.pack('<HBBIII', 0x76, 1, 0, 2, 4, 1) + np.zeros((4, 2), '<f4').tobytes()
    g += struct.pack('<4H', 1, 0, 0, 2) + struct.pack('<4H', 2, 0, 0, 3)
    g += struct.pack('<4f', 0, 0, 0, 1) + struct.pack('<II', 1, 1) + pos.astype('<f4').tobytes() + np.tile([1, 0, 0], (4, 1)).astype('<f4').tobytes()
    mat = ch(7, ch(1, struct.pack('<I4BIIfff', 0, 255, 255, 255, 255, 0, 1, 1, 1, 1)) + ch(6, ch(1, b'\0' * 4) + ch(2, b'colt45\0') + ch(2, b'\0' * 4)))
    geom = ch(0x0F, ch(1, g) + ch(8, ch(1, struct.pack('<Ii', 1, -1)) + mat) + ch(3, b''))
    fl = ch(0x0E, ch(1, struct.pack('<I', 1) + struct.pack('<12fiI', 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, -1, 0)) + ch(3, b''))
    return ch(0x10, ch(1, struct.pack('<III', 1, 0, 0)) + fl + ch(0x1A, ch(1, struct.pack('<I', 1)) + geom))
def ifp(name, anims):
    b = b''
    for an, frames in anims.items():
        objs = b''
        for bid, bn, ft, rows in frames:
            w = 8 if ft == 2 else 5
            fr = np.array(rows, '<i2')
            objs += bn.encode().ljust(24, b'\0') + struct.pack('<IIi', ft, len(rows), bid) + fr.tobytes()
        b += an.encode().ljust(24, b'\0') + struct.pack('<III', len(frames), 0, 1) + objs
    return b'ANP3' + struct.pack('<I', 0) + name.encode().ljust(24, b'\0') + struct.pack('<I', len(anims)) + b
def img(entries):
    n = len(entries); hdr = b'VER2' + struct.pack('<I', n)
    off = (8 + 32 * n + 2047) // 2048; dirb = b''; body = b''
    for name, d in entries:
        secs = (len(d) + 2047) // 2048
        dirb += struct.pack('<IHH', off, secs, 0) + name.encode().ljust(24, b'\0')
        body += d + bytes(secs * 2048 - len(d)); off += secs
    head = hdr + dirb
    return head + bytes((-len(head)) % 2048) + body
def q(axis, deg):
    a = np.radians(deg) / 2; v = np.array(axis, float) * np.sin(a)
    return [int(round(x * 4096)) for x in (*v, np.cos(a))]
def anims():
    # idle: everything at bind (identity); punch: right arm turns forward (about Z: +X arm to +Y) then back
    idle = [(1, 'Pelvis', 2, [q((0, 0, 1), 0) + [0, 0, 0, 1024], q((0, 0, 1), 0) + [60, 0, 0, 1024]])]
    punch = [(1, 'Pelvis', 2, [q((0, 0, 1), 0) + [0, 0, 0, 1024], q((0, 0, 1), 0) + [30, 0, 0, 1024], q((0, 0, 1), 0) + [60, 0, 0, 1024]]),
             (22, 'R UpperArm', 1, [q((0, 0, 1), 0) + [0], q((0, 0, 1), 80) + [24], q((0, 0, 1), 0) + [60]])]
    return {'FightB_IDLE': idle, 'FightB_1': punch, 'FightB_2': punch, 'FightD_1': punch, 'FightC_1': punch}
def obb(path):
    red = struct.pack('<HHI', 0xF800, 0x001F, 0) * 16
    names = ['vest', 'jeansdenim', 'hair', 'sneakerbincblk', 'colt45']
    dat, offs = b'', []
    for n in names:
        offs.append(len(dat))
        dat += struct.pack('<HHHHII', sa.hash16(n.encode()), sa.DXT1, 16, 16 | 0x8000, 4 + len(red), 0) + red
    toc = struct.pack('<I', len(dat)) + struct.pack('<%di' % len(offs), *offs)
    z = zipfile.ZipFile(path, 'w')
    z.writestr('texdb/player.img', img([('vest.dff', dff('vest')), ('jeans.dff', dff('jeansdenim')), ('head.dff', dff('hair')), ('sneaker.dff', dff('sneakerbincblk'))]))
    z.writestr('texdb/gta3.img', img([('colt45.dff', gun())]))
    z.writestr('anim/anim.img', img([('fight_b.ifp', ifp('fight_b', {k: v for k, v in anims().items() if k.startswith('FightB')})),
                                     ('fight_d.ifp', ifp('fight_d', {'FightD_1': anims()['FightD_1']})),
                                     ('fight_c.ifp', ifp('fight_c', {'FightC_1': anims()['FightC_1']})),
                                     ('colt45.ifp', ifp('colt45', {'colt45_fire': anims()['FightB_1']}))]))
    z.writestr('anim/ped.ifp', ifp('ped', {'FIGHTA_1': anims()['FightB_1']}))
    z.writestr('texdb/player/player.txt', ''.join('"%s" width=16 height=16\n' % n for n in names))
    z.writestr('texdb/player/player.dxt.dat', dat); z.writestr('texdb/player/player.dxt.toc', toc)
    z.close()
if __name__ == '__main__':
    obb(sys.argv[1])
