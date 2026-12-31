"""(CATONIX) A guest's body on a TTT2 skeleton, whatever game it came from (the cat's way: own/body.py).

A guest model (Model) is given in TTT2's space (millimetres, Y up, facing +Z, his left at +X), bound in its own game's
pose, with its joints named as convert/skeleton.py names Tekken 7's (BASE, Hip, Spine1, Spine2, Neck, Head,
R_Shoulder, R_Arm, R_ForeArm, R_Hand, R_UpLeg, R_Leg, R_Foot, R_Toe and the left ones): any other joint of the game is
folded into the nearest of these. Here:

* fit(): the model turned into the donor's bind pose (convert/skeleton.repose), the donor's skeleton moved onto his
  joints (convert/skeleton.build, the donor shrunk to his size first as tekken3/skeleton3 does), his skin's joints
  on the skeleton's bones, and his things (a weapon in a hand, shown by his moves: convert/weapons.py) as still bones
  with their hit points;
* convert(): the .nud and .nut: every part in the donor's skin material with its own picture.

Written for this project (no third-party code).
"""
import numpy as np

from ..convert import model as cmodel, skeleton, strips, weapons
from ..tekken3 import body3, skeleton3
from ..ttt2 import bone, nud, nut

JOINTS = ['BASE', 'Hip', 'Spine1', 'Spine2', 'Neck', 'Head']
PARENTS = {'BASE': None, 'Hip': 'BASE', 'Spine1': 'Hip', 'Spine2': 'Spine1', 'Neck': 'Spine2', 'Head': 'Neck'}
for _s in 'RL':
    JOINTS += ['%s_%s' % (_s, j) for j in ('Shoulder', 'Arm', 'ForeArm', 'Hand', 'UpLeg', 'Leg', 'Foot', 'Toe')]
    PARENTS.update({'%s_Shoulder' % _s: 'Spine2', '%s_Arm' % _s: '%s_Shoulder' % _s, '%s_ForeArm' % _s: '%s_Arm' % _s,
                    '%s_Hand' % _s: '%s_ForeArm' % _s, '%s_UpLeg' % _s: 'Hip', '%s_Leg' % _s: '%s_UpLeg' % _s,
                    '%s_Foot' % _s: '%s_Leg' % _s, '%s_Toe' % _s: '%s_Foot' % _s})
# his skin's joints on the skeleton's bones (the toes ride on the feet: TTT2's toe bones do not turn in most clips)
BONE = {'BASE': 'KOSHI_jnt', 'Hip': 'KOSHI_jnt', 'Spine1': 'MUNE1_jnt', 'Spine2': 'MUNE2_jnt', 'Neck': 'KUBI_jnt',
        'Head': 'ATAMA_jnt'}
for _s in 'RL':
    BONE.update({'%s_Shoulder' % _s: 'SAKOTSU_%s_jnt' % _s, '%s_Arm' % _s: 'KATA_%s_jnt' % _s,
                 '%s_ForeArm' % _s: 'UDE_%s_jnt' % _s, '%s_Hand' % _s: 'TE_%s_jnt' % _s,
                 '%s_UpLeg' % _s: 'MOMO_%s_jnt' % _s, '%s_Leg' % _s: 'HIZA_%s_jnt' % _s,
                 '%s_Foot' % _s: 'ASHI_%s_jnt' % _s, '%s_Toe' % _s: 'TSUMASAKI_%s_jnt' % _s})
CULL_BACK = 0x405


class Model:
    """joints {name: 4 x 4 world (TTT2 space, mm)} (names of JOINTS; BASE may be left out: put at the hips);
    parts [dict(name, pos (n, 3), nrm (n, 3), uv (n, 2), tris (m, 3), joints (n, 4) names, weights (n, 4),
    image (h, w, 4) uint8 or None, colour (r, g, b, a))]; things [dict(name, joint, world 4 x 4, summon, points
    {slot: (x, y, z) mm in the thing's frame}, part: a part drawn on it or None)]."""

    def __init__(self, joints, parts, things=()):
        self.joints, self.parts, self.things = dict(joints), list(parts), list(things)
        if 'BASE' not in self.joints:
            base = np.eye(4)
            base[:3, 3] = self.joints['Hip'][:3, 3]
            self.joints['BASE'] = base
        missing = [j for j in JOINTS if j not in self.joints]
        if missing:
            raise ValueError('the model has no joint %s' % ', '.join(missing))


class Fit:
    @property
    def scale(self):
        return float(self.skel['scale'])


def fit(model, donor, log=print):
    """model: Model; donor: bone.read() of the donor's skeleton -> Fit: skel, parts (each with pos / nrm in the bind
    pose, bones (n, 4) skeleton indices, weights), frames {joint: 4 x 4}, things {name: (index, world)}, numbers."""
    order = list(JOINTS)
    at = {n: i for i, n in enumerate(order)}
    world = np.array([np.asarray(model.joints[n], np.float64) for n in order])
    skinned = [p for p in model.parts if not p.get('thing')]
    prims = []
    for p in skinned:
        w = np.asarray(p['weights'], np.float64)
        w = w / np.maximum(w.sum(1, keepdims=True), 1e-9)
        nrm = np.asarray(p['nrm'], np.float64)
        nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
        prims.append(dict(pos=np.asarray(p['pos'], np.float64), nrm=nrm, tan=np.zeros((len(nrm), 4)), weights=w,
                          joints=np.vectorize(at.get)(np.asarray(p['joints']))))
    posed = skeleton.repose(dict(bones=dict(names=order, parents=[at[PARENTS[n]] if PARENTS[n] else -1 for n in order],
                                            world=world), prims=prims), donor, log=log)
    world = np.array(posed['bones']['world'], np.float64)
    down = min(float(p['pos'][:, 1].min()) for p in posed['prims'])
    world = world.copy()
    world[:, 1, 3] -= down
    out = Fit()
    out.frames = {n: world[i] for i, n in enumerate(order)}
    out.parts = []
    for src, p in zip(skinned, posed['prims']):
        out.parts.append(dict(src, pos=p['pos'] - [0, down, 0], nrm=p['nrm'], weights=p['weights'], at=p['joints']))
    out.parts += [p for p in model.parts if p.get('thing')]
    scale = float(out.frames['BASE'][1, 3]) / skeleton3.BASE_HEIGHT
    r = scale / float(donor['scale'])
    shrunk = dict(donor, t=np.asarray(donor['t'], np.float64) * r)
    out.skel = skeleton.build({'names': order, 'parents': [-1] * len(order), 'world': world}, shrunk)
    ix = skeleton3.names(out.skel)
    onto = np.array([ix[BONE[n]] for n in order])
    for p in out.parts:
        if not p.get('thing'):
            p['bones'] = onto[p['at']]
    out.skel, out.numbers, out.things = _with_things(out, model.things)
    height = max(float(p['pos'][:, 1].max()) for p in out.parts if not p.get('thing'))
    log('  body: %.0f mm tall, skeleton scale %.4f (the donor\'s %.4f), %d parts, %d corners, %d triangles' % (
        height, out.scale, float(donor['scale']), len(out.parts), sum(len(p['uv']) for p in out.parts),
        sum(len(p['tris']) for p in out.parts)))
    return out


def _with_things(f, things):
    """Still bones for his things: each at its joint's bind frame times its own `relative` 4 x 4 (mm), its hit points
    {slot: (x, y, z) mm} in its own frame."""
    skel, numbers, out = f.skel, [], {}
    for t in things:
        world = f.frames[t['joint']] @ np.asarray(t['relative'], np.float64)
        at = [(weapons.POINT_LOCATION + s, s, world[:3, 3] + world[:3, :3] @ np.asarray(p, np.float64))
              for s, p in t.get('points', {}).items()]
        skel, index, number, used = weapons.append_tekken8(skel, dict(bone=t['name'], parent=BONE[t['joint']]), world, at)
        numbers += [number] + used
        out[t['name']] = (index, world)
    return skel, numbers, out


def definitions(things):
    """His things as convert/weapons.of_skeleton's definitions."""
    return [dict(bone=t['name'], summon=t['summon']) for t in things]


def springs(donor_mop, template_mop, donor, f, template):
    from ..convert import chains
    mop = skeleton3.springs(donor_mop, donor, f.skel)
    return chains.spring_file(mop, template_mop, f.numbers, template=template, links=False)


def pieces(f):
    """[(name, pos, nrm, uv, bones, weights, tris, image, colour)] of everything drawn: the body's parts, then each
    thing's own part on its still bone."""
    out = []
    for p in f.parts:
        if p.get('thing'):
            index, world = f.things[p['thing']]
            pos = world[:3, 3] + np.asarray(p['local_pos'], np.float64) @ world[:3, :3].T
            nrm = np.asarray(p['local_nrm'], np.float64) @ world[:3, :3].T
            bones = np.full((len(pos), 4), index)
            weights = np.tile([1.0, 0, 0, 0], (len(pos), 1))
            out.append((p['name'], pos, nrm, p['uv'], bones, weights, p['tris'], p.get('image'), p.get('colour')))
        else:
            out.append((p['name'], p['pos'], p['nrm'], p['uv'], p['bones'], p['weights'], p['tris'], p.get('image'),
                        p.get('colour')))
    return out


def convert(f, templates, code, first=cmodel.GIDX_BASE, log=print):
    """(.nud bytes, .nut bytes) of him; templates: convert/model.load_templates' ('skin'); first: his first texture
    id."""
    bank = cmodel.TextureBank(first)
    template = templates['skin']
    vt = template[1] if (template[1] & 0xF0) == 0x10 else 0x13
    polys, every, materials = [], [], {}
    for name, pos, nrm, uv, bones, weights, tris, image, colour in pieces(f):
        if not len(tris):
            continue
        key = id(image) if image is not None else ('colour', tuple(colour or (200, 200, 200, 255)))
        if key not in materials:
            picture = image if image is not None else np.tile(np.array(colour or (200, 200, 200, 255), np.uint8), (4, 4, 1))
            ids = bank.add(('guest', len(materials)), np.ascontiguousarray(picture), 0)
            mat, _ = body3._material(template, ids, bank)
            mat['cull'] = CULL_BACK
            materials[key] = mat
        mat = materials[key]
        pos, nrm, uv = np.asarray(pos, np.float64), np.asarray(nrm, np.float64), np.asarray(uv, np.float64)
        tris = np.asarray(tris, np.int64)
        for chunk in _split(tris):
            used = np.unique(chunk)
            remap = np.full(len(pos), -1, np.int64)
            remap[used] = np.arange(len(used))
            t = remap[chunk]
            p, n, u = pos[used], nrm[used], uv[used]
            tan, bit = body3._tangents(p, n, u, t)
            v = np.zeros(len(p), nud.vertex_dtype(vt, 0x10))
            v['pos'] = p
            if 'pw' in v.dtype.names:
                v['pw'] = 100.0
            v['nrm'][:, :3], v['nrm'][:, 3] = n, 1.0
            if 'tan' in v.dtype.names:
                v['tan'][:, :3], v['tan'][:, 3] = tan, 1.0
                v['bitan'][:, :3], v['bitan'][:, 3] = bit, 1.0
            v['bones'], v['w'] = np.asarray(bones)[used], np.asarray(weights)[used]
            v['uv'][:, 0, :] = u
            strip = strips.stripify(t)
            if len(strip) >= 0x10000 or not strips.check(t, strip):
                raise ValueError('could not make triangle strips of the part %s' % name)
            polys.append(dict(vtype=vt, uvtype=0x10, pflag=4, tail=bytes(12), indices=np.array(strip, np.uint16), verts=v,
                              materials=[mat]))
            every.append(p)
    sphere = nud.bounding_sphere(np.concatenate(every))
    mesh = dict(name='%s_body' % code, sphere=sphere, center=sphere[:3], sort_bias=0.0, zero=0, boneflag=0x2c,
                singlebind=skeleton3.names(f.skel)['KOSHI_jnt'], polys=polys)
    log('  model: %d triangles in %d parts, %d textures' % (sum(len(p[6]) for p in pieces(f)), len(polys), len(bank.textures)))
    return nud.write(dict(version=0x0201, sphere=sphere, bone_first=None, meshes=[mesh])), nut.write(bank.textures)


def _split(tris, most=20000):
    """The triangles in groups small enough for one polygon's strip (its indices are 16-bit)."""
    for k in range(0, len(tris), most):
        yield tris[k:k + most]
