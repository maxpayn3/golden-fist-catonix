"""(CATONIX) The cat's own clips, made of key poses: the fish slap, the milk, his nap.

A key pose says where his hips, feet and arms are (in U, the model's unit: make_catonix.py; angles in degrees), the
frames between are eased, and each frame is solved to his joints' world rotations in his T-pose's axes (the legs by
their two bones' reach). retarget.body_channels turns those into TTT2's 23 body channels on his skeleton. Every clip
starts from the first frame of the stance the player's own game gives him (from_stance) and leaves its end to the
game, which turns the last frames of a clip to the next one's first itself.

His left is +X, he faces +Z. Written for this project (no third-party code).
"""
import numpy as np

from ..convert import retarget
from ..ttt2 import animation

LANDMARKS = {'hara': 'BASE', 'chest': 'Spine2', 'neck': 'Neck', 'head': 'Head'}
DRIVERS = {'KOSHI_jnt': 'Hip', 'MUNE2_jnt': 'Spine2', 'KUBI_jnt': 'Neck', 'ATAMA_jnt': 'Head'}
for _s in 'RL':
    LANDMARKS.update({'clav_' + _s: _s + '_Shoulder', 'shoulder_' + _s: _s + '_Arm', 'elbow_' + _s: _s + '_ForeArm',
                      'wrist_' + _s: _s + '_Hand', 'hip_' + _s: _s + '_UpLeg', 'knee_' + _s: _s + '_Leg',
                      'ankle_' + _s: _s + '_Foot', 'toe_' + _s: _s + '_Toe'})
    DRIVERS.update({'SAKOTSU_%s_jnt' % _s: _s + '_Shoulder', 'KATA_%s_jnt' % _s: _s + '_Arm', 'UDE_%s_jnt' % _s: _s + '_ForeArm',
                    'TE_%s_jnt' % _s: _s + '_Hand', 'MOMO_%s_jnt' % _s: _s + '_UpLeg', 'HIZA_%s_jnt' % _s: _s + '_Leg',
                    'ASHI_%s_jnt' % _s: _s + '_Foot'})
SIDE = {'R': -1.0, 'L': 1.0}
START = 6                            # frames a clip takes from his stance to its own first pose

# his own fighting stance (key poses name what differs from it). hip: his hips' joint from the ground; hips / chest /
# head: (turn to his left, forward, to his right side) in degrees; arm_R / arm_L: the upper arm's and the forearm's
# directions in his chest's axes; hand_R / hand_L: the hand's roll about the forearm; foot_R / foot_L: the ankle from the
# ground, step_R / step_L: the foot's (turn, toes down)
STANCE = dict(hip=(0, .82, 0), hips=(-25, 4, 0), chest=(-20, 8, 0), head=(0, 2, 0),
              arm_R=((-.45, -.75, .35), (.25, .55, .80)), arm_L=((.45, -.55, .60), (-.15, .70, .75)), hand_R=0, hand_L=0,
              foot_R=(-.36, .20, -.22), foot_L=(.30, .20, .26), step_R=(-35, 0), step_L=(0, 0))


def rot(axis, degrees):
    a = np.radians(degrees)
    return retarget._about(np.asarray(axis, np.float64), np.asarray(a, np.float64))


def turned(angles):
    y, p, r = angles
    return rot((0, 1, 0), y) @ rot((1, 0, 0), p) @ rot((0, 0, 1), -r)


def unit(v):
    v = np.asarray(v, np.float64)
    return v / max(np.linalg.norm(v), 1e-9)


def frame(x, y):
    """Columns: x, y made square to it, their cross product."""
    x = unit(x)
    y = unit(y - x * (x @ np.asarray(y, np.float64)))
    return np.stack([x, y, np.cross(x, y)], 1)


def limb(u, f, rest, hinge, last):
    """World rotations of a limb's two bones that point along u and f (in the T-pose both along `rest`, the joint
    between them bending about `hinge`); last: the hinge to keep when the limb is straight."""
    u, f = unit(u), unit(f)
    n = np.cross(u, f)
    n = unit(n) if np.linalg.norm(n) > .08 else unit(np.asarray(last) - u * (u @ np.asarray(last)))
    T = frame(rest, hinge)
    return frame(u, n) @ T.T, frame(f, n) @ T.T


class Rig:
    """His joints of the fitted body (body.Fit) for the poses."""

    def __init__(self, fit):
        self.mm, self.scale = fit.mm, fit.scale
        names = [n for n in fit.frames if not n.startswith('Tail')]
        P = {n: fit.frames[n][:3, 3] for n in names}
        # (each joint as a root of its own in the T-pose's axes: only their places and rotations are asked for)
        self.src = retarget.Skeleton(names, [-1] * len(names), [P[n] for n in names], np.tile(np.eye(3), (len(names), 1, 1)))
        self.cal = retarget.Calibration(self.src, LANDMARKS, DRIVERS, retarget.ttt2_skeleton(fit.skel))
        self.P = {n: p / self.mm for n, p in P.items()}
        self.leg = {s: (np.linalg.norm(self.P[s + '_Leg'] - self.P[s + '_UpLeg']),
                        np.linalg.norm(self.P[s + '_Foot'] - self.P[s + '_Leg'])) for s in 'RL'}

    def solve(self, k):
        """{joint: world rotation} of a key pose's values."""
        hips, chest, head = turned(k['hips']), turned(k['chest']), turned(k['head'])
        out = {'Hip': hips, 'Spine2': chest, 'Head': head, 'Neck': turned((np.asarray(k['chest']) + np.asarray(k['head'])) / 2)}
        for s, x in SIDE.items():
            u, f = (chest @ unit(v) for v in k['arm_' + s])
            hinge = np.array([0, -x, 0])                         # (the T-pose's: the forearm bends to the front)
            a, b = limb(u, f, (x, 0, 0), hinge, chest @ hinge)
            out[s + '_Shoulder'] = chest
            out[s + '_Arm'], out[s + '_ForeArm'] = a, b
            out[s + '_Hand'] = rot(unit(f), k['hand_' + s]) @ b
            # the leg: from his hip's joint to the ankle, the knee ahead of the line
            hip = np.asarray(k['hip'], np.float64) + hips @ (self.P[s + '_UpLeg'] - self.P['BASE'])
            d = np.asarray(k['foot_' + s], np.float64) - hip
            l1, l2 = self.leg[s]
            n = float(np.clip(np.linalg.norm(d), abs(l1 - l2) + .02, l1 + l2 - .004))
            d = unit(d)
            yaw, pitch = k['step_' + s]
            ahead = hips @ np.array([x * .25, 0, 1.0]) + rot((0, 1, 0), yaw) @ np.array([0, .35, 1.0])
            ahead = unit(ahead - d * (d @ ahead))
            c = (l1 * l1 + n * n - l2 * l2) / (2 * l1 * n)
            knee = d * l1 * c + ahead * l1 * np.sqrt(max(1 - c * c, 0))
            side = np.cross(ahead, d)
            a, b = limb(knee, d * n - knee, (0, -1, 0), (1, 0, 0), -side)
            out[s + '_UpLeg'], out[s + '_Leg'] = a, b
            out[s + '_Foot'] = rot((0, 1, 0), yaw) @ rot((1, 0, 0), pitch)
        return out

    def values(self, keys, frames):
        """Body channel values (frames, 23, 3) of key poses [(frame, {what differs from STANCE}[, 'line'])] ('line': an even
        way to it instead of an eased one); the hips' way over the ground is his travel."""
        poses = track(keys, frames)
        world = {j: np.zeros((frames, 3, 3)) for j in DRIVERS.values()}
        root = np.zeros((frames, 3))
        for f, k in enumerate(poses):
            for j, r in self.solve(k).items():
                if j in world:
                    world[j][f] = r
            root[f] = np.asarray(k['hip'], np.float64) * self.mm
        move = root - root[:1]
        move[:, 1] = 0
        hip = np.stack([np.full(frames, root[0, 0]), root[:, 1], np.full(frames, root[0, 2])], 1)
        return retarget.body_channels(self.cal, world, hip, displacement=move, root_scale=1.0 / self.scale)


def flat(k):
    return {n: np.asarray(v, np.float64) for n, v in k.items()}


def track(keys, frames):
    """The key poses' values at every frame, eased between the keys."""
    full = []
    for key in keys:
        at, k = key[0], dict(STANCE, **key[1])
        full.append((at, flat(k), 'line' if 'line' in key[2:] else 'ease'))
    out = []
    for f in range(frames):
        i = max([n for n, (at, _, _) in enumerate(full) if at <= f], default=0)
        if i + 1 >= len(full):
            out.append(full[-1][1])
            continue
        (a, ka, _), (b, kb, how) = full[i], full[i + 1]
        t = (f - a) / (b - a)
        t = t if how == 'line' else t * t * (3 - 2 * t)
        out.append({n: ka[n] * (1 - t) + kb[n] * t for n in ka})
    return out


def from_stance(values, first, kind, frames=START):
    """The clip's first frames led in from the values (23, 3) of another clip's frame 0 (its type `kind`): the rotations
    the short way, his root's height and place too."""
    out = np.array(values, np.float64)
    n = min(frames, len(out) - 1)
    chans = [c for c, b in enumerate(animation.BODY_BONES) if b >= 0]
    a = animation.local_rotation(np.asarray(first, np.float64)[chans], kind)
    b = animation.local_rotation(out[:n + 1, chans], animation.COMPRESSED)
    t = np.arange(n + 1) / float(n)
    t = t * t * (3 - 2 * t)
    lead = retarget.slerp(np.broadcast_to(a, b.shape), b, np.broadcast_to(t[:, None], b.shape[:2]))
    rest = animation.local_rotation(out[n + 1:, chans], animation.COMPRESSED)
    out[:, chans] = animation.axis_angles(np.concatenate([lead, rest]))
    out[:n + 1, 1] = np.asarray(first, np.float64)[1] * (1 - t)[:, None] + out[:n + 1, 1] * t[:, None]
    return out


# ------------------------------------------------------------------------------------------------ the clips
# the fish slap: he winds up with the fish behind him, steps in and slaps it round from his right to his left
SLAP_FRAMES, SLAP_HIT = 52, (15, 18)
SLAP = [
    (0, {}),
    (7, dict(hip=(0, .78, -.06), hips=(-60, 0, 4), chest=(-85, -4, 10), head=(-25, 0, 6), arm_R=((-.80, .45, -.20), (-.35, .85, -.45)),
             arm_L=((.30, -.30, .85), (-.45, .35, .80)), hand_R=20, foot_L=(.28, .30, .20), step_L=(5, -10))),
    (11, dict(hip=(0, .77, .12), hips=(-35, 6, 0), chest=(-60, 6, 4), head=(-10, 4, 0), arm_R=((-.90, .30, -.10), (-.75, .60, -.10)),
              arm_L=((.40, -.45, .75), (-.20, .30, .90)), hand_R=10, foot_L=(.28, .20, .62), foot_R=(-.32, .20, -.18))),
    (16, dict(hip=(0, .74, .30), hips=(5, 10, -4), chest=(5, 14, -6), head=(0, 4, 0), arm_R=((-.75, .05, .75), (-.35, -.05, 1.0)),
              arm_L=((.75, -.45, .30), (.60, -.30, .45)), foot_L=(.28, .20, .64), foot_R=(-.30, .22, -.10), step_R=(-20, 15)), 'line'),
    (19, dict(hip=(0, .74, .38), hips=(35, 10, -6), chest=(65, 14, -10), head=(20, 4, -4), arm_R=((-.25, -.05, 1.0), (.70, -.10, .75)),
              arm_L=((.75, -.55, -.10), (.75, -.50, -.10)), foot_L=(.28, .20, .64), foot_R=(-.26, .26, .02), step_R=(0, 30)), 'line'),
    (28, dict(hip=(0, .76, .40), hips=(40, 6, -4), chest=(80, 8, -8), head=(15, 2, -4), arm_R=((.20, -.10, 1.0), (.95, .10, .20)),
              arm_L=((.70, -.60, -.10), (.70, -.40, .10)), foot_L=(.28, .20, .64), foot_R=(-.26, .25, .06), step_R=(5, 25))),
    (46, dict(hip=(0, .82, .42), foot_L=(.30, .20, .68), foot_R=(-.36, .20, .20))),
    (51, dict(hip=(0, .82, .42), foot_L=(.30, .20, .68), foot_R=(-.36, .20, .20))),
]
# the milk: the bottle to his mouth, his head back, three gulps, a happy sway
MILK_FRAMES, MILK_DRINK = 110, (28, 82)
_DRINK = dict(hip=(0, .84, 0), hips=(-5, -2, 0), chest=(-5, -8, 0), head=(0, -26, 0), arm_R=((-.18, .79, .59), (-.12, .08, .99)),
              arm_L=((.80, -.55, .10), (-.65, -.15, .75)), hand_R=123, foot_R=(-.30, .19, -.05), foot_L=(.30, .19, .10), step_R=(-20, 0),
              step_L=(15, 0))
MILK = [
    (0, {}),
    (14, dict(_DRINK, chest=(-10, 4, 0), head=(0, 6, 0), arm_R=((-.50, -.55, .60), (.10, .45, .90)), hand_R=70)),
    (26, _DRINK),
    (36, dict(_DRINK, head=(0, -34, 0), hip=(0, .86, 0))), (44, _DRINK),
    (54, dict(_DRINK, head=(0, -36, 0), hip=(0, .86, 0))), (62, _DRINK),
    (72, dict(_DRINK, head=(0, -38, 0), hip=(0, .86, 0))), (80, _DRINK),
    (94, dict(_DRINK, chest=(-5, 2, 6), head=(0, 0, 10), arm_R=((-.55, -.70, .40), (-.05, .30, .95)), hand_R=80)),
    (109, {}),
]
# his nap: he yawns, sinks down where he stands, and sleeps sitting curled up, breathing
NAP_FRAMES, NAP_EYES = 300, 96
_UP = dict(hip=(0, .86, 0), hips=(0, 0, 0), chest=(0, -4, 0), head=(0, -4, 0), foot_R=(-.29, .19, 0), foot_L=(.29, .19, 0), step_R=(-12, 0),
           step_L=(12, 0), arm_R=((-.35, -.95, .05), (-.15, -.95, .25)), arm_L=((.35, -.95, .05), (.15, -.95, .25)))
_YAWN = dict(_UP, chest=(0, -12, 0), head=(0, -24, 0), arm_R=((-.92, .40, .15), (-.62, .78, .10)), arm_L=((.92, .40, .15), (.62, .78, .10)),
             hip=(0, .88, 0))
_SIT = dict(hip=(0, .46, -.10), hips=(0, -6, 0), chest=(0, 18, 0), head=(0, 20, 0), foot_R=(-.40, .17, .42), foot_L=(.40, .17, .42),
            step_R=(-25, -30), step_L=(25, -30), arm_R=((-.40, -.75, .55), (.50, -.60, .62)), arm_L=((.40, -.75, .55), (-.50, -.60, .62)))
_SLEEP = dict(_SIT, chest=(0, 26, 6), head=(0, 34, 16))
NAP = [(0, {}), (18, _UP), (40, _YAWN), (58, _YAWN), (76, dict(_UP, head=(0, 14, 0), hip=(0, .82, 0))), (100, _SIT),
       (112, dict(_SIT, head=(0, 34, 0))), (124, dict(_SIT, head=(0, 12, 0))), (150, _SLEEP)]
NAP_ASLEEP = 150                     # the frame he sleeps from; from there he breathes
BREATH = 50


def nap(frames, asleep=False):
    """(key poses, the frame his eyes close at: 0 as it starts) of a nap `frames` long: he falls asleep over it (sooner when
    it is short), or he sleeps on."""
    keys, at, k = [(0, _SLEEP)], 0, 0.0
    if not asleep:
        k = min(1.0, .8 * frames / NAP_ASLEEP)
        keys, at = [], 0
        for f, p in NAP:
            f = max(at + 1, int(round(f * k))) if keys else 0
            keys.append((f, p))
            at = f
    while at < frames:
        keys += [(at + BREATH // 2, dict(_SLEEP, chest=(0, 21, 6), head=(0, 30, 15), hip=(0, .475, -.10))), (at + BREATH, _SLEEP)]
        at += BREATH
    return keys, int(round(NAP_EYES * k))


CLIPS = {'slap': (SLAP, SLAP_FRAMES), 'milk': (MILK, MILK_FRAMES), 'nap': (nap(NAP_FRAMES)[0], NAP_FRAMES)}


def clips(fit, stance=None):
    """{name: clip bytes}; stance: (values (23, 3), type) of the first frame of his stance's animation (None: the clips
    start in their own first pose)."""
    rig, out = Rig(fit), {}
    for name, (keys, frames) in CLIPS.items():
        v = rig.values(keys, frames)
        if stance is not None:
            v = from_stance(v, *stance)
        out[name] = retarget.encode(v)
    return out
