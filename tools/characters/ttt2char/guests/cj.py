"""(CATONIX) CJ, from the player's own Grand Theft Auto: San Andreas for Android (its .obb archive: guests/sa.py).

* model(): his body as the game dresses him at the start (the player.img clothes found first of each kind in
  PARTS), each piece with its texture from the archive's texture databases, his skin's joints folded into
  guests/body.py's; and his pistol (gta3.img's colt45) in his right hand, shown only while he shoots.
* skeleton(): his skeleton (the HAnim nodes, bound as the skin is) as a retarget.Skeleton in TTT2's space.
* clips(): his animations (anim/anim.img's fighting styles, anim/ped.ifp, the pistol's) as local rotations frame by
  frame, ready for guests/clips.py.

The axes: San Andreas's Z up, a ped facing +Y with its right at +X -> TTT2's Y up, facing +Z, his left at +X; metres
-> millimetres. Whether the facing came out right is checked on his feet (the toes ahead of the ankles) and turned
round if not. The game's animation quaternions are read both ways round; the one that puts his idle's spine and legs
nearer his bind pose is kept (the files do not say, and the game's own code is not read).

Nothing of the game is in this file: the names below are of the game's own objects, looked up in the player's files.
Written for this project (no third-party code).
"""
import numpy as np

from ..convert import retarget
from . import sa
from .body import JOINTS, Model

MM = 1000.0
BASIS = np.array([[-1.0, 0, 0], [0, 0, 1.0], [0, 1.0, 0]])         # San Andreas -> TTT2
TURN = np.diag([-1.0, 1.0, -1.0])                                    # half round about Y
# his joints by their names in the game (lower case, spaces and 'bip01' out), then by HAnim node id
BY_NAME = {'pelvis': 'Hip', 'spine': 'Spine1', 'spine1': 'Spine2', 'neck': 'Neck', 'head': 'Head'}
for _s in 'rl':
    _S = _s.upper()
    BY_NAME.update({_s + 'clavicle': _S + '_Shoulder', _s + 'upperarm': _S + '_Arm', _s + 'forearm': _S + '_ForeArm',
                    _s + 'hand': _S + '_Hand', _s + 'thigh': _S + '_UpLeg', _s + 'calf': _S + '_Leg',
                    _s + 'foot': _S + '_Foot', _s + 'toe0': _S + '_Toe'})
BY_ID = {1: 'Hip', 2: 'Spine1', 3: 'Spine2', 4: 'Neck', 5: 'Head', 21: 'R_Shoulder', 22: 'R_Arm', 23: 'R_ForeArm',
         24: 'R_Hand', 31: 'L_Shoulder', 32: 'L_Arm', 33: 'L_ForeArm', 34: 'L_Hand', 41: 'L_UpLeg', 42: 'L_Leg',
         43: 'L_Foot', 2000: 'L_Toe', 51: 'R_UpLeg', 52: 'R_Leg', 53: 'R_Foot', 54: 'R_Toe'}
# his clothes as the game starts him: (kind, player.img models to try in turn, the textures to try where a piece
# names none the databases hold)
PARTS = [('head', ('head', 'player_face', 'hair'), ('hair', 'head', 'player_face')),
         ('torso', ('vest', 'torso', 'player_torso'), ('vest', 'torso', 'player_torso')),
         ('legs', ('jeans', 'legsjeans', 'legs', 'player_legs'), ('jeansdenim', 'legs', 'player_legs')),
         ('feet', ('sneaker', 'feet', 'shoes', 'player_feet'), ('sneakerbincblk', 'feet', 'player_feet'))]
SKIN = (118, 78, 56, 255)
PISTOL = ('colt45.dff', ('colt45',))
GUN, GUN_SUMMON = 'gun', 1
GUN_REACH = 1300.0                     # mm ahead of the muzzle his shot hits at


def norm(name):
    return name.lower().replace('bip01', '').replace(' ', '').replace('_', '')


# What CJ needs, by file name; the folders inside the APK are not needed (each file is found by its name). The
# folders named are where the mobile game usually keeps them: a guess for the Play Store build, so the app looks by name.
NEEDED = ('Files CJ needs: player.img, gta3.img, anim.img and ped.ifp, plus the texture files of the player and gta3 '
          'texture folders (assets/texdb/player and assets/texdb/gta3: every file there, the .txt, .toc, .dat and .tmb), '
          'or simply the whole base.apk.')


class Game:
    """His files in the player's archive (sa.Obb)."""

    def __init__(self, files, log=print):
        self.obb = sa.Obb(files)
        self.log = log
        self.player = self._img('player.img')
        self.gta3 = self._img('gta3.img')
        self.anim = self._img('anim.img', required=False)
        ped = self.obb.find('ped.ifp')
        self.ped = sa.ifp(self.obb.read(ped[0])) if ped else {}
        self.textures = sa.Textures(self.obb)
        if not self.textures.dbs:
            raise sa.SAError('no texture files were picked (a .txt with its .toc and .dat, from assets/texdb). ' + NEEDED)
        log('  San Andreas: %d files in the archive; player.img %d entries, gta3.img %d, anim.img %s; ped.ifp %d '
            'animations; %d texture databases (%s)' % (
                len(self.obb.names), len(self.player.entries), len(self.gta3.entries),
                len(self.anim.entries) if self.anim else 'none', len(self.ped), len(self.textures.dbs),
                ', '.join('%s:%s' % (db.txt.rsplit('/', 1)[-1][:-4], db.fmt) for db in self.textures.dbs)))

    def _img(self, base, required=True):
        found = self.obb.find(base)
        if not found:
            if required:
                raise sa.SAError('%s is missing: pick it too (in the APK it is under assets/, or pick the whole '
                                 'base.apk). %s' % (base, NEEDED))
            return None
        return sa.Img(self.obb.reader(found[0]))

    def ifp(self, name):
        """An animation file of anim.img (name.ifp), or {}."""
        if self.anim is None or name + '.ifp' not in self.anim:
            return {}
        return sa.ifp(self.anim.get(name + '.ifp'))

    def texture(self, names):
        for n in names:
            if n and self.textures.find(n) is not None:
                try:
                    return n, self.textures.image(n)
                except (sa.SAError, ValueError, IndexError) as e:
                    self.log('  texture %s could not be read (%s)' % (n, e))
        return None, None


class CJ:
    def __init__(self, game, log=print):
        self.g, self.log = game, log
        self.pieces = []
        for kind, models, textures in PARTS:
            name = next((m for m in models if m + '.dff' in game.player), None)
            if name is None:
                log('  WARNING: no %s piece found (tried %s)' % (kind, ', '.join(models)))
                continue
            self.pieces.append((kind, sa.Dff(game.player.get(name + '.dff')), textures, name))
        if not self.pieces:
            raise sa.SAError('none of his clothes were found in player.img')
        log('  his pieces: ' + ', '.join('%s %s' % (k, n) for k, _, _, n in self.pieces))
        self.nodes = self.pieces[0][1].skeleton()
        self.basis = BASIS
        self._joint_of()
        self._facing()

    # ------------------------------------------------------------------------------------------- his skeleton
    def _joint_of(self):
        """His HAnim nodes -> guests/body.py joints (a node not named so folds into its nearest named ancestor)."""
        named = []
        for name, nid, parent, W in self.nodes:
            j = BY_NAME.get(norm(name)) or BY_ID.get(nid)
            named.append(j)
        self.joint = []
        for i, (name, nid, parent, W) in enumerate(self.nodes):
            k = i
            while k >= 0 and named[k] is None:
                k = self.nodes[k][2]
            self.joint.append(named[k] if k >= 0 else 'Hip')
        self.named = named
        missing = [j for j in JOINTS if j != 'BASE' and j not in named]
        if missing:
            raise sa.SAError('his skeleton has no joint for %s (nodes: %s)' % (
                ', '.join(missing), ', '.join(n for n, _, _, _ in self.nodes)))

    def to_ttt2(self, W):
        """A 4 x 4 of his game's space -> TTT2's (mm)."""
        out = np.eye(4)
        out[:3, :3] = self.basis @ W[:3, :3] @ self.basis.T
        out[:3, 3] = self.basis @ W[:3, 3] * MM
        return out

    def _facing(self):
        P = {self.named[i]: self.to_ttt2(W)[:3, 3] for i, (_, _, _, W) in enumerate(self.nodes) if self.named[i]}
        ahead = np.mean([P['%s_Toe' % s][2] - P['%s_Foot' % s][2] for s in 'RL'])
        if ahead < 0:
            self.basis = TURN @ BASIS
            self.log('  his toes pointed back: turned round')
        P = {self.named[i]: self.to_ttt2(W)[:3, 3] for i, (_, _, _, W) in enumerate(self.nodes) if self.named[i]}
        if P['L_UpLeg'][0] < P['R_UpLeg'][0]:
            self.log('  WARNING: his left hip is on TTT2\'s right side: his left and right may be swapped')

    def joints(self):
        """{body.py joint: 4 x 4 world (TTT2, mm)} of the bind pose."""
        return {self.named[i]: self.to_ttt2(W) for i, (_, _, _, W) in enumerate(self.nodes) if self.named[i]}

    def skeleton(self):
        """retarget.Skeleton of his named joints (TTT2 space, mm), with a Root above the hips: the frame his
        animations' hips move in."""
        names = ['Root'] + [n for n in self.named if n]
        index = {n: i for i, n in enumerate(names)}
        world = {n: W for n, W in self.joints().items()}
        world['Root'] = self.to_ttt2(self.root_frame())
        node_of = {self.named[i]: i for i in range(len(self.nodes)) if self.named[i]}
        parents, t, R = [], [], []
        for n in names:
            if n == 'Root':
                p = -1
            else:
                k = self.nodes[node_of[n]][2]
                while k >= 0 and self.named[k] is None:
                    k = self.nodes[k][2]
                p = index[self.named[k]] if k >= 0 else index['Root']
            parents.append(p)
            Wp = world[names[p]] if p >= 0 else np.eye(4)
            L = np.linalg.inv(Wp) @ world[n]
            t.append(L[:3, 3])
            R.append(L[:3, :3])
        return retarget.Skeleton(names, parents, np.array(t), np.array(R))

    def root_frame(self):
        """The frame his hips' animations are given in (the hips' bind world times the inverse of their frame's own
        local matrix), in his game's space."""
        dff = self.pieces[0][1]
        hip_node = next(i for i, j in enumerate(self.named) if j == 'Hip')
        nid = self.nodes[hip_node][1]
        k = next((k for k, f in enumerate(dff.frames) if f['node'] == nid), None)
        W = self.nodes[hip_node][3]
        if k is None:
            return np.eye(4)
        return W @ np.linalg.inv(dff.frames[k]['local'])

    # ------------------------------------------------------------------------------------------- his model
    def model(self):
        parts = []
        for kind, dff, textures, name in self.pieces:
            for g in dff.geometries:
                if g['pos'] is None or g['skin'] is None:
                    continue
                pos = (g['pos'] @ self.basis.T) * MM
                nrm = g['nrm'] @ self.basis.T if g['nrm'] is not None else _normals(pos, g['tris'])
                joints = np.array(self.joint, dtype=object)[g['skin']['bones']]
                w = g['skin']['weights']
                for m in np.unique(g['mat']):
                    tris = g['tris'][g['mat'] == m]
                    mat = g['materials'][m] if m < len(g['materials']) else dict(texture=None, colour=SKIN)
                    tex, image = self.g.texture([mat['texture']] + list(textures))
                    parts.append(dict(name='%s_%d' % (name, m), pos=pos, nrm=nrm, uv=g['uv'], tris=tris, joints=joints,
                                      weights=w, image=image, colour=mat.get('colour') or SKIN))
                    self.log('  %s: %d triangles, texture %s%s' % (name, len(tris), tex or '-',
                                                                  '' if tex == mat['texture'] else ' (its own: %s)' % mat['texture']))
        things = []
        gun = self.pistol()
        if gun:
            parts.append(gun[0])
            things.append(gun[1])
        return Model(self.joints(), parts, things)

    def pistol(self):
        """(his pistol's part, its thing) or None: gta3.img's model in his right hand as the game holds it there."""
        if PISTOL[0] not in self.g.gta3:
            self.log('  no pistol model (%s): he shoots with an empty hand' % PISTOL[0])
            return None
        dff = sa.Dff(self.g.gta3.get(PISTOL[0]))
        geos = [g for g in dff.geometries if g['pos'] is not None]
        if not geos:
            return None
        g = geos[0]
        pos = (g['pos'] @ self.basis.T) * MM
        nrm = g['nrm'] @ self.basis.T if g['nrm'] is not None else _normals(pos, g['tris'])
        tex, image = self.g.texture([m['texture'] for m in g['materials']] + list(PISTOL[1]))
        far = pos[np.argmax(np.linalg.norm(pos, axis=1))]
        aim = far / max(np.linalg.norm(far), 1e-9)
        part = dict(name='gun', thing=GUN, local_pos=pos, local_nrm=nrm, uv=g['uv'], tris=g['tris'], image=image,
                    colour=(40, 40, 40, 255))
        thing = dict(name=GUN, joint='R_Hand', relative=np.eye(4), summon=GUN_SUMMON,
                     points={0: tuple(far + aim * GUN_REACH)})
        self.log('  pistol: %d triangles, texture %s, muzzle %.0f mm from his grip' % (len(g['tris']), tex or '-',
                                                                                     np.linalg.norm(far)))
        return part, thing

    # ------------------------------------------------------------------------------------------- his animations
    def animation(self, name):
        """(ifp objects, the file it came from) of an animation name (lower case), from the fighting styles first."""
        for f in ('fight_b', 'fight_c', 'fight_d', 'fight_e', 'colt45', 'python', 'silenced', 'baseball'):
            a = self.g.ifp(f)
            if name in a:
                return a[name], f
        if name in self.g.ped:
            return self.g.ped[name], 'ped'
        return None, None

    def locals(self, objs, sk, conjugate):
        """(local rotations (F, n, 3, 3) on skeleton sk, the hips' local translations (F, 3)) of an animation."""
        end = max(float(o[2][-1]) for o in objs if len(o[2]))
        F = max(2, int(round(end * 60)) + 1)
        LR = np.repeat(sk.R[None], F, 0)
        hip_t = None
        node_joint = {nid: self.named[i] for i, (_, nid, _, _) in enumerate(self.nodes)}
        name_joint = {norm(self.nodes[i][0]): self.named[i] for i in range(len(self.nodes))}
        B = self.basis
        for bname, bid, times, q, tr in objs:
            j = node_joint.get(bid) or name_joint.get(norm(bname)) or BY_NAME.get(norm(bname))
            if j is None or j not in sk.index:
                continue
            qq = q * np.array([-1.0, -1.0, -1.0, 1.0]) if conjugate else q
            Rk = B @ sa_quat(qq) @ B.T
            R = _sample_rot(times, Rk, F)
            LR[:, sk.index[j]] = R
            if j == 'Hip' and tr is not None:
                t = (tr @ B.T) * MM
                hip_t = _sample_lin(times, t, F)
        return LR, hip_t

    def convention(self, sk):
        """Whether his animations' quaternions are to be read conjugated: the idle's first frame nearer his bind
        pose that way (the spine, the neck and the legs)."""
        objs = None
        for n in ('fightb_idle', 'fighta_m', 'idle_stance', 'fightb_m'):
            objs, _ = self.animation(n)
            if objs:
                break
        if not objs:
            return False
        test = [sk.index[j] for j in ('Spine1', 'Spine2', 'Neck', 'L_UpLeg', 'R_UpLeg', 'L_Leg', 'R_Leg') if j in sk.index]
        score = []
        for c in (False, True):
            LR, _ = self.locals(objs, sk, c)
            d = [np.arccos(np.clip((np.trace(sk.R[i].T @ LR[0, i]) - 1) / 2, -1, 1)) for i in test]
            score.append(float(np.mean(d)))
        conj = score[1] < score[0]
        self.log('  animation rotations: %s (idle off the bind pose by %.0f / %.0f degrees)' % (
            'conjugated' if conj else 'as stored', np.degrees(score[0]), np.degrees(score[1])))
        return conj


def sa_quat(q):
    from .clips import quat_matrix
    return quat_matrix(q)


def _sample_rot(times, R, F):
    from .clips import matrix_quat, quat_matrix, sample
    return quat_matrix(sample(times, matrix_quat(R), F, quaternion=True))


def _sample_lin(times, v, F):
    from .clips import sample
    return sample(times, v, F)


def _normals(pos, tris):
    n = np.zeros_like(pos)
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    f = np.cross(b - a, c - a)
    for k in range(3):
        np.add.at(n, tris[:, k], f)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
