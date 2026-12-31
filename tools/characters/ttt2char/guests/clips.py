"""(CATONIX) A guest's animations -> TTT2 body clips (convert/retarget.py, as tekken8/anim.py does it for Tekken 8).

The guest's game side gives its skeleton as a retarget.Skeleton in TTT2's space (millimetres, Y up, facing +Z),
its joints named as guests/body.py names them (a Root above the hips allowed), and a clip as its joints' local
rotations frame by frame (F, n, 3, 3) and the hips' local translation (F, 3); here they become TTT2's 23 body channels
on the fighter's own skeleton.

Helpers: sample() turns key frames into frames at TTT2's 60 a second; warp() stretches a clip in time so that its
blow lands on the frame a Tekken move's hit starts (impact() finds the blow: the frame a hand or foot reaches
farthest ahead of the hips).

Written for this project (no third-party code).
"""
import numpy as np

from ..convert import retarget
from ..ttt2 import animation

FPS = 60.0
LANDMARKS = {'hara': 'Spine1', 'chest': 'Spine2', 'neck': 'Neck', 'head': 'Head'}
DRIVERS = {'KOSHI_jnt': 'Hip', 'MUNE2_jnt': 'Spine2', 'KUBI_jnt': 'Neck', 'ATAMA_jnt': 'Head'}
for _s in 'RL':
    LANDMARKS.update({'clav_' + _s: '%s_Shoulder' % _s, 'shoulder_' + _s: '%s_Arm' % _s, 'elbow_' + _s: '%s_ForeArm' % _s,
                      'wrist_' + _s: '%s_Hand' % _s, 'hip_' + _s: '%s_UpLeg' % _s, 'knee_' + _s: '%s_Leg' % _s,
                      'ankle_' + _s: '%s_Foot' % _s, 'toe_' + _s: '%s_Toe' % _s})
    DRIVERS.update({'SAKOTSU_%s_jnt' % _s: '%s_Shoulder' % _s, 'KATA_%s_jnt' % _s: '%s_Arm' % _s,
                    'UDE_%s_jnt' % _s: '%s_ForeArm' % _s, 'TE_%s_jnt' % _s: '%s_Hand' % _s,
                    'MOMO_%s_jnt' % _s: '%s_UpLeg' % _s, 'HIZA_%s_jnt' % _s: '%s_Leg' % _s,
                    'ASHI_%s_jnt' % _s: '%s_Foot' % _s})
ENDS = ('R_Hand', 'L_Hand', 'R_Foot', 'L_Foot')


def quat_matrix(q):
    """(..., 4) x y z w -> (..., 3, 3) (column vectors)."""
    return animation.quaternion_to_matrix(np.asarray(q, np.float64))


def slerp(q0, q1, t):
    q0, q1 = np.asarray(q0, np.float64), np.asarray(q1, np.float64)
    d = np.sum(q0 * q1, -1, keepdims=True)
    q1 = np.where(d < 0, -q1, q1)
    d = np.abs(d)
    t = np.asarray(t, np.float64)[..., None]
    lin = d > 0.9995
    theta = np.arccos(np.clip(d, -1, 1))
    s = np.sin(theta)
    a = np.where(lin, 1 - t, np.sin((1 - t) * theta) / np.where(s == 0, 1, s))
    b = np.where(lin, t, np.sin(t * theta) / np.where(s == 0, 1, s))
    q = a * q0 + b * q1
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def sample(times, values, frames, quaternion=False):
    """Key values (k, ...) at `times` (seconds, rising) -> (frames, ...) at FPS (held past the last key)."""
    times = np.asarray(times, np.float64)
    values = np.asarray(values, np.float64)
    t = np.arange(frames) / FPS
    if len(times) == 1:
        return np.repeat(values[:1], frames, 0)
    k = np.clip(np.searchsorted(times, t, 'right') - 1, 0, len(times) - 2)
    span = np.maximum(times[k + 1] - times[k], 1e-9)
    u = np.clip((t - times[k]) / span, 0, 1)
    if quaternion:
        return slerp(values[k], values[k + 1], u)
    return values[k] + (values[k + 1] - values[k]) * u.reshape((-1,) + (1,) * (values.ndim - 1))


class Converter:
    """sk: the guest's retarget.Skeleton (TTT2 space, mm); target: bone.read() of the skeleton his clips play on."""

    def __init__(self, sk, target, kind=animation.COMPRESSED):
        self.sk, self.kind = sk, kind
        dst = retarget.ttt2_skeleton(target)
        self.cal = retarget.Calibration(sk, LANDMARKS, DRIVERS, dst)
        self.leg = retarget.leg_length(target)
        _, P = sk.bind_world()
        self.own_leg = float(np.mean([np.linalg.norm(P[sk.index['%s_Leg' % s]] - P[sk.index['%s_UpLeg' % s]]) +
                                      np.linalg.norm(P[sk.index['%s_Foot' % s]] - P[sk.index['%s_Leg' % s]]) for s in 'RL']))
        self.hip = sk.index['Hip']

    def pose(self, local_R, hip_t=None):
        """World rotations and positions (F, n, ...) of local rotations (F, n, 3, 3) and the hips' local translation
        (F, 3) (None: the bind's)."""
        F = len(local_R)
        Lt = np.repeat(self.sk.t[None], F, 0)
        if hip_t is not None:
            Lt[:, self.hip] = hip_t
        return self.sk.fk(local_R, Lt)

    def channels(self, local_R, hip_t=None):
        """TTT2 body channel values (F, 23, 3)."""
        WR, Wp = self.pose(local_R, hip_t)
        world = {j: WR[:, self.sk.index[j]] for j in set(DRIVERS.values())}
        hips = Wp[:, self.hip]
        D = hips - hips[:1]
        D[:, 1] = 0
        root = hips - D
        return retarget.body_channels(self.cal, world, root, D, None, self.leg / self.own_leg, self.kind)

    def clip(self, local_R, hip_t=None, endian='>'):
        return retarget.encode(self.channels(local_R, hip_t), self.kind, endian)

    def impact(self, local_R, hip_t=None):
        """(frame, end joint) where a hand or a foot reaches farthest ahead of the hips (+Z, the facing)."""
        _, Wp = self.pose(local_R, hip_t)
        hips = Wp[:, self.hip]
        best = (-1e18, 0, ENDS[0])
        for e in ENDS:
            reach = Wp[:, self.sk.index[e], 2] - hips[:, 2] + 0.3 * (Wp[:, self.sk.index[e], 1] - hips[:, 1]) * 0
            f = int(np.argmax(reach))
            gain = float(reach[f] - reach[0])
            if gain > best[0]:
                best = (gain, f, e)
        return best[1], best[2]


def warp(local_R, hip_t, hit, frames, first_active):
    """The clip re-timed to `frames` frames with its frame `hit` on `first_active` (both 1-based as a move's first
    active frame is): piecewise linear in time, rotations slerped (through quaternions), translations lerped."""
    F = len(local_R)
    hit = min(max(hit, 0), F - 1)
    first_active = min(max(first_active - 1, 0), frames - 1)
    out_t = np.arange(frames, dtype=np.float64)
    src = np.where(out_t <= first_active,
                   out_t * (hit / max(first_active, 1)),
                   hit + (out_t - first_active) * ((F - 1 - hit) / max(frames - 1 - first_active, 1)))
    src = np.clip(src, 0, F - 1)
    k = np.minimum(np.floor(src).astype(np.int64), F - 2) if F > 1 else np.zeros(frames, np.int64)
    u = src - k if F > 1 else np.zeros(frames)
    q = matrix_quat(local_R)
    k1 = np.minimum(k + 1, F - 1)
    R = quat_matrix(slerp(q[k], q[k1], u[:, None] * np.ones(q.shape[1])[None]))
    t = None
    if hip_t is not None:
        t = hip_t[k] + (hip_t[k1] - hip_t[k]) * u[:, None]
    return R, t


def matrix_quat(R):
    """(..., 3, 3) -> (..., 4) x y z w."""
    R = np.asarray(R, np.float64)
    w = np.sqrt(np.maximum(0, 1 + R[..., 0, 0] + R[..., 1, 1] + R[..., 2, 2])) / 2
    x = np.sqrt(np.maximum(0, 1 + R[..., 0, 0] - R[..., 1, 1] - R[..., 2, 2])) / 2
    y = np.sqrt(np.maximum(0, 1 - R[..., 0, 0] + R[..., 1, 1] - R[..., 2, 2])) / 2
    z = np.sqrt(np.maximum(0, 1 - R[..., 0, 0] - R[..., 1, 1] + R[..., 2, 2])) / 2
    x = np.copysign(x, R[..., 2, 1] - R[..., 1, 2])
    y = np.copysign(y, R[..., 0, 2] - R[..., 2, 0])
    z = np.copysign(z, R[..., 1, 0] - R[..., 0, 1])
    q = np.stack([x, y, z, w], -1)
    return q / np.linalg.norm(q, axis=-1, keepdims=True)
