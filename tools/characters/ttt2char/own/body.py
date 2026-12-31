"""(CATONIX) The cat's body on a TTT2 skeleton.

catonix.npz holds his mesh, skin weights and joints in units of MM millimetres, in a T-pose (make_catonix.py). Here:

* fit(): the mesh is turned into the donor's bind pose (convert/skeleton.repose) and the donor's skeleton gets his
  joints (convert/skeleton.build; the donor shrunk first, as tekken3/skeleton3.py does, so that the bones that keep the
  donor's offsets keep them at his size); the donor's four tail bones (skeleton3.TAIL_OPT) go along his tail.
* things(): still bones for what he shows only at times (the fish and the milk bottle in his right paw, his closed
  eyes: a summon each, shown and hidden by his moves: convert/weapons.py) and for the four points his paws and feet
  hit with (slots 0..3 = TTT2's hit locations 70..73): his hands and feet are balls round the end of the bone, so the
  joints themselves would hit a paw too short.
* convert(): the .nud and .nut. The body in the donor's skin material with the cat's picture, and round it the black
  line of his logo: the same mesh a little larger with its triangles turned over, so that the back-face culling
  leaves only its far side (an inverted hull).

Written for this project (no third-party code).
"""
import io
import pkgutil

import numpy as np

from ..convert import chains, model as cmodel, skeleton, strips, weapons
from ..tekken3 import body3, skeleton3
from ..ttt2 import bone, nud, nut

FILE, PICTURES = 'catonix.npz', ('catonix_1.png', 'catonix_2.png')
LINE = 13.0                          # mm: the black line round him
CULL_BACK = 0x405                    # a TTT2 material's culling of back faces
MESH_NAME = '%s_body'
# his joints' parents (make_catonix.py JOINTS, his tail's bones)
PARENTS = {'BASE': None, 'Spine1': 'BASE', 'Hip': 'BASE', 'Spine2': 'Spine1', 'Neck': 'Spine2', 'Head': 'Neck',
           'Tail1': 'Hip', 'Tail2': 'Tail1', 'Tail3': 'Tail2', 'Tail4': 'Tail3'}
for _s in 'RL':
    PARENTS.update({'%s_Shoulder' % _s: 'Spine2', '%s_Arm' % _s: '%s_Shoulder' % _s, '%s_ForeArm' % _s: '%s_Arm' % _s,
                    '%s_Hand' % _s: '%s_ForeArm' % _s, '%s_UpLeg' % _s: 'Hip', '%s_Leg' % _s: '%s_UpLeg' % _s,
                    '%s_Foot' % _s: '%s_Leg' % _s, '%s_Toe' % _s: '%s_Foot' % _s})
# his skin's bones on the skeleton's
BONE = {'Hip': 'KOSHI_jnt', 'Spine1': 'MUNE1_jnt', 'Spine2': 'MUNE2_jnt', 'Neck': 'KUBI_jnt', 'Head': 'ATAMA_jnt'}
for _s in 'RL':
    BONE.update({'%s_Shoulder' % _s: 'SAKOTSU_%s_jnt' % _s, '%s_Arm' % _s: 'KATA_%s_jnt' % _s,
                 '%s_ForeArm' % _s: 'UDE_%s_jnt' % _s, '%s_Hand' % _s: 'TE_%s_jnt' % _s,
                 '%s_UpLeg' % _s: 'MOMO_%s_jnt' % _s, '%s_Leg' % _s: 'HIZA_%s_jnt' % _s,
                 '%s_Foot' % _s: 'ASHI_%s_jnt' % _s})
# his things: (name, the joint it hangs on, its summon's number (None: always there), the frame of its own axes in the
# T-pose (columns), its place from the joint (U), {point slot: place in the thing's own frame (U)})
# (columns: the thing's x, y, z.) the milk stands out of his fist on the thumb's side; the fish goes on along his arm, its
# flat side to the front, for a long flat slap
GRIP = np.stack([np.array([0, -1.0, 0]), np.array([0, 0, 1.0]), np.array([-1.0, 0, 0])], 1)
_y, _z = np.array([-.88, 0, .475]), np.array([.475, 0, .88])
SLAP = np.stack([np.cross(_y, _z), _y, _z], 1)
FISH, MILK, LIDS = 1, 2, 3
THINGS = (('fish', 'R_Hand', FISH, SLAP, (-.08, 0, .02), {0: (0, 1.35, 0)}),
          ('milk', 'R_Hand', MILK, GRIP, (-.05, 0, .02), {}),
          ('lids', 'Head', LIDS, np.eye(3), (0, 0, 0), {}),
          ('pawr', 'R_Hand', None, np.eye(3), (0, 0, 0), {0: (-.17, 0, 0)}),
          ('pawl', 'L_Hand', None, np.eye(3), (0, 0, 0), {1: (.17, 0, 0)}),
          ('footr', 'R_Foot', None, np.eye(3), (0, 0, 0), {2: (0, -.05, .28)}),
          ('footl', 'L_Foot', None, np.eye(3), (0, 0, 0), {3: (0, -.05, .28)}))
SHOWN = ('fish', 'milk', 'lids')
# the donor's hit locations (TTT2's: a joint's number) that hit with his paws' and feet's points instead
REACH = {0x09: 0, 0x0D: 1, 0x10: 2, 0x13: 3}
# balls round his joints (joint, place from it in U, radius in U) that must not sink into the floor: the runtime lifts
# the drawn cat by the deepest (character.ini `floor`): the donor's clips are made for longer legs and a flat belly
BALLS = (('Hip', (0, .10, 0), .46), ('Spine2', (0, .08, 0), .42), ('Head', (0, .46, .02), .62), ('Head', (.45, .37, .10), .40),
         ('Head', (-.45, .37, .10), .40), ('R_Hand', (-.05, 0, 0), .19), ('L_Hand', (.05, 0, 0), .19),
         ('R_Foot', (0, -.03, -.05), .155), ('L_Foot', (0, -.03, -.05), .155), ('R_Foot', (0, -.06, .22), .12),
         ('L_Foot', (0, -.06, .22), .12), ('R_Leg', (0, 0, 0), .19), ('L_Leg', (0, 0, 0), .19),
         ('R_ForeArm', (0, 0, 0), .16), ('L_ForeArm', (0, 0, 0), .16))


def data(name):
    return pkgutil.get_data(__package__, name)


def load():
    """catonix.npz as {key: array}."""
    with np.load(io.BytesIO(data(FILE)), allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def picture(n):
    """Costume n's picture (0, 1) as an (h, w, 4) RGBA array."""
    from PIL import Image
    return np.array(Image.open(io.BytesIO(data(PICTURES[n]))).convert('RGBA'))


class Fit:
    """The cat on the donor's skeleton: skel (the bone dict, his things' bones after the donor's), pos / nrm (his mesh
    in the bind pose, mm), weights (n, 4) and bones (n, 4: skeleton indices), uv, tris, tail (its nodes, mm), frames
    {joint: 4 x 4 world of the bind pose (axes: his T-pose's)}, numbers (his still bones' and points', for the spring
    file), things {name: (skeleton index, 4 x 4 world)}, cat (load()'s)."""

    @property
    def scale(self):
        return float(self.skel['scale'])


def fit(donor, cat=None, log=print):
    """donor: bone.read() of the donor's skeleton -> Fit."""
    cat = load() if cat is None else cat
    mm = float(cat['mm'])
    places = {str(n): np.asarray(p, np.float64) * mm for n, p in zip(cat['joints'], cat['places'])}
    tail = np.asarray(cat['tail'], np.float64) * mm
    places.update({'Tail%d' % (k + 1): tail[k] for k in range(4)})
    order = [n for n in PARENTS if n in places]
    order.sort(key=lambda n: _depth(n))
    at = {n: i for i, n in enumerate(order)}
    world = np.tile(np.eye(4), (len(order), 1, 1))
    world[:, :3, 3] = [places[n] for n in order]
    W = np.asarray(cat['weights'], np.float64)
    top = np.argsort(-W, 1, kind='stable')[:, :4]
    wts = np.take_along_axis(W, top, 1)
    wts /= wts.sum(1, keepdims=True)
    joints = np.array([at[str(b)] for b in cat['bones']])[top]
    nrm = np.asarray(cat['nrm'], np.float64)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    prim = dict(pos=np.asarray(cat['pos'], np.float64) * mm, nrm=nrm, tan=np.zeros((len(nrm), 4)), weights=wts, joints=joints)
    # (his tail's tip and the lids go along: a corner each of their own bone)
    lid = np.asarray(cat['lids_pos'], np.float64) * mm
    lid_n = np.asarray(cat['lids_nrm'], np.float64)
    head = dict(pos=np.concatenate([lid, tail[4:]]), nrm=np.concatenate([lid_n, [[0, 1.0, 0]]]), tan=np.zeros((len(lid) + 1, 4)),
                weights=np.ones((len(lid) + 1, 1)), joints=np.array([[at['Head']]] * len(lid) + [[at['Tail4']]]))
    model = dict(bones=dict(names=order, parents=[at.get(PARENTS[n], -1) if PARENTS[n] else -1 for n in order], world=world),
                 prims=[prim, head])
    model = skeleton.repose(model, donor, log=log)
    world = model['bones']['world']
    # onto the floor: the turned legs' soles
    prim, head = model['prims']
    down = float(prim['pos'][:, 1].min())
    world = world.copy()
    world[:, 1, 3] -= down
    out = Fit()
    out.cat, out.mm = cat, mm
    out.pos, out.nrm = prim['pos'] - [0, down, 0], prim['nrm']
    out.weights, out.uv, out.tris = prim['weights'], np.asarray(cat['uv'], np.float64), np.asarray(cat['tris'], np.int64)
    out.lids = (head['pos'][:-1] - [0, down, 0], head['nrm'][:-1])
    out.frames = {n: world[i] for i, n in enumerate(order)}
    out.tail = [world[at['Tail%d' % (k + 1)]][:3, 3] for k in range(4)] + [head['pos'][-1] - [0, down, 0]]
    # the skeleton: the donor's, shrunk to his size, his joints
    scale = float(world[at['BASE']][1, 3]) / skeleton3.BASE_HEIGHT
    r = scale / float(donor['scale'])
    shrunk = dict(donor, t=np.asarray(donor['t'], np.float64) * r)
    body = [n for n in order if not n.startswith('Tail')]
    skel = skeleton.build({'names': body, 'parents': [-1] * len(body), 'world': np.array([out.frames[n] for n in body])}, shrunk)
    out.skel = _with_tail(skel, out.tail)
    ix = skeleton3.names(out.skel)
    onto = {at[k]: ix[v] for k, v in BONE.items()}
    onto.update({at['Tail%d' % (k + 1)]: skeleton3.opt_bone(out.skel, o) for k, o in enumerate(skeleton3.TAIL_OPT)})
    out.bones = np.vectorize(onto.get)(joints)
    out.skel, out.numbers, out.things = _with_things(out)
    log('  body: %.0f mm tall, skeleton scale %.4f (the donor\'s %.4f), %d corners, %d triangles' % (
        out.pos[:, 1].max(), out.scale, float(donor['scale']), len(out.pos), len(out.tris)))
    return out


def _depth(n):
    k = 0
    while PARENTS[n]:
        n, k = PARENTS[n], k + 1
    return k


def _with_tail(skel, nodes):
    """The skeleton with the donor's tail bones along nodes (their joints, then the tip): each one's +X at the next."""
    W = bone.world_matrices(skel)
    P, R = W[:, :3, 3].copy(), W[:, :3, :3].copy()
    tail = [skeleton3.opt_bone(skel, o) for o in skeleton3.TAIL_OPT]
    for k, i in enumerate(tail):
        P[i] = nodes[k]
        R[i] = skeleton3._frame_along(np.asarray(nodes[k + 1]) - nodes[k])
    out = dict(skel, t=np.asarray(skel['t'], np.float64).copy(), r=np.asarray(skel['r'], np.float64).copy())
    for i, p in enumerate(skel['parent']):
        if i in tail:
            out['r'][i] = bone.euler_xyz_from_matrix(R[p].T @ R[i])
        if i in tail or p in tail:
            out['t'][i] = R[p].T @ (P[i] - P[p])
    out['t'], out['r'] = out['t'].astype(np.float32), out['r'].astype(np.float32)
    return out


def _with_things(f):
    """-> (skeleton with his things' still bones and points, [their numbers], {name: (index, world)})."""
    skel, numbers, things = f.skel, [], {}
    for name, joint, _, axes, place, points in THINGS:
        world = f.frames[joint].copy()
        world[:3, 3] += world[:3, :3] @ (np.asarray(place, np.float64) * f.mm)
        world[:3, :3] = world[:3, :3] @ axes
        at = [(weapons.POINT_LOCATION + s, s, world[:3, 3] + world[:3, :3] @ (np.asarray(p, np.float64) * f.mm))
              for s, p in points.items()]
        skel, index, number, used = weapons.append_tekken8(skel, dict(bone=name, parent=BONE[joint]), world, at)
        numbers += [number] + used
        things[name] = (index, world)
    return skel, numbers, things


def definitions():
    """His things as convert/weapons.of_skeleton's definitions (their summons by their bones' names)."""
    return [dict(bone=name, summon=summon) for name, _, summon, _, _, _ in THINGS]


def floor_balls(f):
    """[(skeleton index, (x, y, z) in that bone's own axes, radius)] in mm of the pack (character.ini `floor`)."""
    W = bone.world_matrices(f.skel)
    ix = skeleton3.names(f.skel)
    out = []
    for joint, place, radius in BALLS:
        i = ix[BONE[joint]]
        frame = f.frames[joint]
        p = frame[:3, 3] + frame[:3, :3] @ (np.asarray(place, np.float64) * f.mm)
        out.append((i, W[i][:3, :3].T @ (p - W[i][:3, 3]), radius * f.mm))
    return out


def springs(donor_mop, template_mop, donor, f, template):
    """His .mop: the donor's springs at his size, re-tuned for his tail, with still entries for his things' bones."""
    mop = skeleton3.springs(donor_mop, donor, f.skel)
    return chains.spring_file(mop, template_mop, f.numbers, template=template, links=False)


# ------------------------------------------------------------------------------------------------ the model
def pieces(f):
    """[(name, pos, nrm, uv, bones, weights, tris, ink)] of all that is drawn of him, the black lines too (ink: their
    triangles turned over)."""
    cat, out = f.cat, []

    def add(name, pos, nrm, uv, bones, weights, tris, line):
        out.append((name, pos, nrm, uv, bones, weights, tris, False))
        if line:
            ink = np.tile(np.asarray(cat['ink'], np.float64), (len(pos), 1))
            out.append((name + '_line', pos + nrm * line, nrm, ink, bones, weights, tris[:, ::-1], True))
    add('body', f.pos, f.nrm, f.uv, f.bones, f.weights, f.tris, LINE)
    for name in SHOWN:
        index, world = f.things[name]
        if name == 'lids':
            pos, nrm = f.lids
        else:
            pos = world[:3, 3] + (np.asarray(cat[name + '_pos'], np.float64) * f.mm) @ world[:3, :3].T
            nrm = np.asarray(cat[name + '_nrm'], np.float64) @ world[:3, :3].T
        nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
        add(name, pos, nrm, np.asarray(cat[name + '_uv'], np.float64), np.full((len(pos), 4), index),
            np.tile([1.0, 0, 0, 0], (len(pos), 1)), np.asarray(cat[name + '_tris'], np.int64), 0 if name == 'lids' else LINE * .7)
    return out


def convert(f, templates, costume=0, code='cat', first=cmodel.GIDX_BASE, log=print):
    """(.nud bytes, .nut bytes) of him in costume 0 or 1; templates: convert/model.load_templates' ('skin'); first: his
    first texture id."""
    bank = cmodel.TextureBank(first)
    template = templates['skin']
    image = bank.add(('cat', costume), picture(costume), 0)
    vt = template[1] if (template[1] & 0xF0) == 0x10 else 0x13
    skin, _ = body3._material(template, image, bank)
    line, _ = body3._material(template, image, bank)
    for t, slot in list(zip(line['textures'], template[2]))[1:]:
        if not cmodel.normal_slot(slot):                 # (no shine on the black line)
            t['id'] = bank.constant((0, 0, 0, 255), slot['fmt'])
    skin['cull'] = line['cull'] = CULL_BACK
    polys, every = [], []
    for name, pos, nrm, uv, bones, weights, tris, ink in pieces(f):
        tan, bit = body3._tangents(pos, nrm, uv, tris)
        v = np.zeros(len(pos), nud.vertex_dtype(vt, 0x10))
        v['pos'] = pos
        if 'pw' in v.dtype.names:
            v['pw'] = 100.0
        v['nrm'][:, :3], v['nrm'][:, 3] = nrm, 1.0
        if 'tan' in v.dtype.names:
            v['tan'][:, :3], v['tan'][:, 3] = tan, 1.0
            v['bitan'][:, :3], v['bitan'][:, 3] = bit, 1.0
        v['bones'], v['w'] = bones, weights
        v['uv'][:, 0, :] = uv
        strip = strips.stripify(tris)
        if len(strip) >= 0x10000 or not strips.check(tris, strip):
            raise ValueError('could not make triangle strips of the cat\'s %s' % name)
        polys.append(dict(vtype=vt, uvtype=0x10, pflag=4, tail=bytes(12), indices=np.array(strip, np.uint16), verts=v,
                          materials=[line if ink else skin]))
        every.append(pos)
    sphere = nud.bounding_sphere(np.concatenate(every))
    mesh = dict(name=MESH_NAME % code, sphere=sphere, center=sphere[:3], sort_bias=0.0, zero=0, boneflag=0x2c,
                singlebind=skeleton3.names(f.skel)['KOSHI_jnt'], polys=polys)
    log('  model: %d triangles in %d parts, %d textures' % (sum(len(p[6]) for p in pieces(f)), len(polys), len(bank.textures)))
    return nud.write(dict(version=0x0201, sphere=sphere, bone_first=None, meshes=[mesh])), nut.write(bank.textures)
