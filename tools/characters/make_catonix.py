#!/usr/bin/env python3
"""(CATONIX) Sculpts CATONIX, the channel's own cat, as a Tekken Tag Tournament 2 fighter's body: the mesh, its skin
weights, its two costumes' textures and his things (a fish, a milk bottle, his closed eyes), from the numbers below.

All of it is original work: nothing of any game is read or written here. What it writes is what the importer
(ttt2char/own/) puts on a TTT2 skeleton when he is added on the player's own machine:

    ttt2char/own/catonix.npz        mesh, weights, joints (units U: 1 U = MM millimetres; Y up, facing +Z, left +X)
    ttt2char/own/catonix_1.png ...  the costumes' textures (1024 x 1024)

    python3 tools/characters/make_catonix.py [--preview FILE.png]

The shape is a signed distance (smoothly joined ellipsoids and tubes, as the videos' cat is made), cut into triangles
by surface nets: numpy and Pillow only. The same numbers always give the same files.
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'ttt2char', 'own')
MM = 430.0                      # millimetres per unit: about 1.38 m to the tips of his ears
GRID = 0.066                    # the sampling grid (U)

# ------------------------------------------------------------------------------------------------ the joints (U)
# in a T-pose (arms straight out, legs straight down), by the names ttt2char.convert.skeleton anchors bones with
JOINTS = {
    'BASE': (0, .90, 0), 'Spine1': (0, .90, 0), 'Hip': (0, .90, 0), 'Spine2': (0, 1.28, 0),
    'Neck': (0, 1.68, .02), 'Head': (0, 1.80, .04),
}
for _s, _x in (('R', -1), ('L', 1)):
    JOINTS.update({
        '%s_Shoulder' % _s: (_x * .16, 1.52, 0), '%s_Arm' % _s: (_x * .40, 1.52, 0),
        '%s_ForeArm' % _s: (_x * .78, 1.52, 0), '%s_Hand' % _s: (_x * 1.10, 1.52, 0),
        '%s_UpLeg' % _s: (_x * .29, .80, 0), '%s_Leg' % _s: (_x * .29, .49, .02), '%s_Foot' % _s: (_x * .29, .19, 0),
        '%s_Toe' % _s: (_x * .29, .04, .30)})
# his tail: its four bones' joints from the hips out, then its tip
TAIL = [(0, .92, -.50), (0, .86, -.88), (0, 1.02, -1.20), (0, 1.36, -1.34), (0, 1.74, -1.24)]
HEAD = np.array([0, 2.30, .06])                 # the head's middle


def smin(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0) / k
    return np.minimum(a, b) - h * h * k * .25


def ellipsoid(p, c, r):
    q = (p - np.asarray(c)) / np.asarray(r)
    k0 = np.linalg.norm(q, axis=-1)
    k1 = np.linalg.norm(q / np.asarray(r), axis=-1)
    return np.where(k1 > 1e-9, k0 * (k0 - 1) / np.maximum(k1, 1e-9), -min(r))


def capsule(p, a, b, ra, rb):
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    t = np.clip((p - a) @ d / (d @ d), 0, 1)
    return np.linalg.norm(p - a - t[..., None] * d, axis=-1) - (ra + (rb - ra) * t)


def tube(p, points, radii):
    return np.min([capsule(p, points[i], points[i + 1], radii[i], radii[i + 1]) for i in range(len(points) - 1)], 0)


def curve(points, n=4):
    """A Catmull-Rom line through points, n pieces each."""
    q = [np.asarray(x, float) for x in points]
    q = [2 * q[0] - q[1]] + q + [2 * q[-1] - q[-2]]
    out = []
    for i in range(1, len(q) - 2):
        for t in np.arange(n) / n:
            a, b, c, d = q[i - 1:i + 3]
            out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return out + [q[-2]]


def head(p):
    q = p - HEAD
    d = ellipsoid(q, (0, 0, 0), (.90, .655, .66))
    m = np.stack([np.abs(q[..., 0]), q[..., 1], q[..., 2]], -1)
    d = smin(d, ellipsoid(m, (.40, -.13, .10), (.50, .46, .50)), .16)
    ear = m * np.array([1, 1, 1.30])
    return smin(d, capsule(ear, (.52, .33, 0), (.675, .84, 0), .285, .105) * .84, .09)


TAIL_LINE = curve(TAIL)
TAIL_RADII = np.linspace(.145, .105, len(TAIL_LINE))


def parts(p):
    """{part: distance} of the shape's parts."""
    m = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
    out = {'body': smin(ellipsoid(p, (0, 1.00, 0), (.60, .47, .53)), ellipsoid(p, (0, 1.36, 0), (.47, .50, .42)), .40),
           'head': head(p),
           'arm': smin(capsule(m, (.30, 1.52, 0), (1.02, 1.52, 0), .175, .155), ellipsoid(m, (1.13, 1.52, 0), (.225, .205, .215)),
                       .10),
           'leg': smin(capsule(m, (.29, .80, 0), (.29, .20, 0), .235, .185),
                       ellipsoid(m, (.30, .155, .10), (.235, .16, .33)), .12),
           'tail': tube(p, TAIL_LINE, TAIL_RADII)}
    return out


def shape(p):
    d = parts(p)
    out = smin(d['body'], d['head'], .10)
    out = smin(out, d['arm'], .10)
    out = smin(out, d['leg'], .12)
    out = smin(out, d['tail'], .10)
    return smin(out, p[..., 1] - 0.0 + 1e3, 1e-3)


# ------------------------------------------------------------------------------------------------ surface nets
def surface(f, lo, hi, g):
    """(positions, normals, triangles) of f = 0 (inside: below 0), counter-clockwise about the normals out."""
    axes = [np.arange(a, b + g, g) for a, b in zip(lo, hi)]
    G = np.stack(np.meshgrid(*axes, indexing='ij'), -1)
    v = f(G)
    inside = v < 0
    n = np.array(v.shape)
    corners = [(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    at = lambda a, c: a[c[0]:n[0] - 1 + c[0], c[1]:n[1] - 1 + c[1], c[2]:n[2] - 1 + c[2]]
    count = np.zeros(tuple(n - 1), int)
    total = np.zeros(tuple(n - 1) + (3,))
    for a in corners:
        for ax in range(3):
            if a[ax]:
                continue
            b = tuple(x + (i == ax) for i, x in enumerate(a))
            va, vb = at(v, a), at(v, b)
            cut = (va < 0) != (vb < 0)
            t = np.where(cut, va / np.where(cut, va - vb, 1), 0)
            off = np.stack([a[i] + (t if i == ax else 0 * t) for i in range(3)], -1)
            total += np.where(cut[..., None], off, 0)
            count += cut
    cells = np.argwhere(count > 0)
    ids = -np.ones(count.shape, int)
    ids[tuple(cells.T)] = np.arange(len(cells))
    pos = np.array(lo) + (cells + total[tuple(cells.T)] / count[tuple(cells.T)][:, None]) * g
    quads = []
    for ax in range(3):
        u, w = (ax + 1) % 3, (ax + 2) % 3
        a = inside.take(range(n[ax] - 1), ax)
        b = inside.take(range(1, n[ax]), ax)
        for e in np.argwhere(a != b):
            if e[u] == 0 or e[w] == 0 or e[u] >= n[u] - 1 or e[w] >= n[w] - 1:
                continue
            ring = []
            for du, dw in ((-1, -1), (0, -1), (0, 0), (-1, 0)):
                c = e.copy()
                c[u] += du
                c[w] += dw
                ring.append(ids[tuple(c)])
            quads.append(ring if inside[tuple(e)] else ring[::-1])
    quads = np.array(quads)
    for _ in range(3):                                      # onto the surface itself
        N = gradient(f, pos)
        pos = pos - np.clip(f(pos), -g / 2, g / 2)[:, None] * N
    N = gradient(f, pos)
    # the shorter diagonal
    a, b, c, d = quads.T
    first = np.linalg.norm(pos[a] - pos[c], axis=1) <= np.linalg.norm(pos[b] - pos[d], axis=1)
    tris = np.concatenate([np.where(first[:, None], np.stack([a, b, c], 1), np.stack([a, b, d], 1)),
                           np.where(first[:, None], np.stack([a, c, d], 1), np.stack([b, c, d], 1))])
    face = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
    flip = (face * N[tris[:, 0]]).sum(1) < 0
    tris[flip] = tris[flip][:, ::-1]
    return pos, N, tris


def gradient(f, p, e=2e-3):
    g = np.stack([f(p + e * np.eye(3)[i]) - f(p - e * np.eye(3)[i]) for i in range(3)], -1)
    return g / np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-12)


# ------------------------------------------------------------------------------------------------ the skin
BONES = ['Hip', 'Spine1', 'Spine2', 'Neck', 'Head', 'R_Shoulder', 'R_Arm', 'R_ForeArm', 'R_Hand', 'L_Shoulder', 'L_Arm',
         'L_ForeArm', 'L_Hand', 'R_UpLeg', 'R_Leg', 'R_Foot', 'L_UpLeg', 'L_Leg', 'L_Foot', 'Tail1', 'Tail2', 'Tail3', 'Tail4']


def ramp(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def skin(p):
    """Weights (n, bones): each part to its own bones, soft where two parts join."""
    d = parts(p)
    w = {k: np.exp(-np.maximum(v, 0) / .035) for k, v in d.items()}
    # (the head and the ears are rigid; the neck's crease blends over the join)
    total = sum(w.values())
    w = {k: v / total for k, v in w.items()}
    out = np.zeros((len(p), len(BONES)))
    ix = {b: i for i, b in enumerate(BONES)}

    def add(b, v):
        out[:, ix[b]] += v
    y = p[:, 1]
    low, mid = 1 - ramp(y, .88, 1.12), ramp(y, 1.12, 1.42)
    add('Hip', w['body'] * low)
    add('Spine1', w['body'] * (1 - low) * (1 - mid))
    add('Spine2', w['body'] * (1 - low) * mid)
    add('Head', w['head'])
    for s, sign in (('R', -1), ('L', 1)):
        x, side = p[:, 0] * sign, p[:, 0] * sign > 0
        arm = w['arm'] * side
        a, b, c = ramp(x, .30, .50), ramp(x, .68, .88), ramp(x, .96, 1.10)
        add('Spine2', arm * (1 - a))
        add('%s_Arm' % s, arm * a * (1 - b))
        add('%s_ForeArm' % s, arm * a * b * (1 - c))
        add('%s_Hand' % s, arm * a * b * c)
        leg = w['leg'] * side
        a, b, c = ramp(-y, -.92, -.70), ramp(-y, -.58, -.40), ramp(-y, -.28, -.14)
        add('Hip', leg * (1 - a))
        add('%s_UpLeg' % s, leg * a * (1 - b))
        add('%s_Leg' % s, leg * a * b * (1 - c))
        add('%s_Foot' % s, leg * a * b * c)
    # the tail: along its line
    line = np.array(TAIL)
    best, along = np.full(len(p), 1e9), np.zeros(len(p))
    for k in range(len(line) - 1):
        ab = line[k + 1] - line[k]
        t = np.clip((p - line[k]) @ ab / (ab @ ab), 0, 1)
        dist = np.linalg.norm(p - line[k] - t[:, None] * ab, axis=1)
        near = dist < best
        best[near], along[near] = dist[near], (k + t)[near]
    s = np.clip(along - .5, 0, 3)
    for k in range(4):
        add('Tail%d' % (k + 1), w['tail'] * np.maximum(0, 1 - np.abs(s - k)))
    # four at most
    order = np.argsort(-out, 1, kind='stable')
    keep = np.zeros_like(out, bool)
    np.put_along_axis(keep, order[:, :4], True, 1)
    out = np.where(keep & (out > .01), out, 0)
    return out / out.sum(1, keepdims=True)


# ------------------------------------------------------------------------------------------------ the textures
# one picture of 1024 x 1024: his head's front (its open eyes), the same with the closed eyes, his front, his back;
# below the two heads, plain colours (his fish, his bottle, the black line round him)
SIZE = 1024
HALF = 512
HEAD_SCALE = HALF / 2.10                                    # pixels per U of the head's pictures
HEAD_TOP = 1.06                                             # U over the head's middle at the picture's top
HEAD_ROWS = 440                                             # rows of a head picture; the plain colours below
BODY_SCALE = HALF / 3.50
SWATCH = 32
SWATCHES = {'ink': 0, 'fish': 1, 'belly': 2, 'fin': 3, 'white': 4, 'milk': 5, 'glass': 6, 'cap': 7, 'label': 8, 'red': 9, 'base': 10}


def head_uv(p, closed=False):
    x = (p[..., 0] - HEAD[0]) * HEAD_SCALE + HALF / 2 + (HALF if closed else 0)
    y = (HEAD_TOP - (p[..., 1] - HEAD[1])) * HEAD_SCALE
    return np.stack([x, y], -1) / SIZE


def body_uv(p, back=False):
    x = p[..., 0] * BODY_SCALE + HALF / 2 + (HALF if back else 0)
    y = HALF + (3.38 - p[..., 1]) * BODY_SCALE
    return np.stack([x, y], -1) / SIZE


def swatch_uv(name, n):
    k = SWATCHES[name]
    return np.tile(np.array([(k + .5) * SWATCH, HEAD_ROWS + 24 + SWATCH / 2]) / SIZE, (n, 1))


LOOKS = [
    dict(base=(252, 252, 252), second=(255, 255, 255), stripes=None, ear=(255, 168, 180), blush=(255, 120, 140)),
    dict(base=(250, 158, 66), second=(255, 238, 212), stripes=(196, 92, 26), ear=(255, 190, 180), blush=(255, 96, 90)),
]
INK = (16, 14, 18)


class Paint:
    """Draws in U on a picture, smoothed (4 times as large, then scaled down)."""
    K = 4

    def __init__(self, base):
        self.im = Image.new('RGB', (SIZE * self.K, SIZE * self.K), base)
        self.d = ImageDraw.Draw(self.im)

    def at(self, uv):
        return [tuple(np.asarray(q) * SIZE * self.K) for q in np.atleast_2d(uv)]

    def poly(self, uv, fill):
        self.d.polygon(self.at(uv), fill=fill)

    def line(self, uv, width, fill):
        pts, r = self.at(uv), width * self.K / 2
        for a, b in zip(pts, pts[1:]):
            n = max(2, int(np.hypot(b[0] - a[0], b[1] - a[1]) / 2))
            for t in np.linspace(0, 1, n):
                x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def done(self):
        return np.array(self.im.resize((SIZE, SIZE), Image.LANCZOS))


def quad(a, b, c, n=24):
    t = np.linspace(0, 1, n)[:, None]
    a, b, c = (np.asarray(v, float) for v in (a, b, c))
    return (1 - t) ** 2 * a + 2 * (1 - t) * t * b + t * t * c


def oval(c, r, n=48):
    a = np.linspace(0, 2 * np.pi, n)
    return np.stack([c[0] + r[0] * np.cos(a), c[1] + r[1] * np.sin(a)], 1)


def texture(look):
    P = Paint(look['base'])
    px = HEAD_SCALE

    def on(xy, closed):
        q = np.atleast_2d(np.asarray(xy, float))
        return head_uv(np.stack([q[:, 0] + HEAD[0], q[:, 1] + HEAD[1], 0 * q[:, 0]], 1), closed)
    for closed in (False, True):
        for s in (-1, 1):                                   # inside his ears
            P.poly(on([(s * .47, .47), (s * .665, .80), (s * .80, .30)], closed), look['ear'])
        if look['stripes']:
            for x, y, h in ((-.19, .44, .20), (0, .40, .26), (.19, .44, .20)):
                P.poly(on([(x - .045, y + h), (x + .045, y + h), (x * .8, y - .06)], closed), look['stripes'])
            for s in (-1, 1):
                for y in (-.02, -.18):
                    P.poly(on([(s * .98, y + .06), (s * .98, y - .04), (s * .72, y - .01)], closed), look['stripes'])
            P.poly(on(oval((0, -.24), (.46, .30)), closed), look['second'])
        for s in (-1, 1):                                   # his eyes: the logo's, or closed
            if closed:
                P.line(on(quad((s * .485 - .125, .175), (s * .485, .05), (s * .485 + .125, .175)), closed), .047 * px, INK)
            else:
                P.poly(on(oval((s * .485, .165), (.092, .118)), closed), INK)
                P.poly(on(oval((s * .485 + .030, .205), (.030, .034)), closed), (255, 255, 255))
        for s in (-1, 1):                                   # the smile
            P.line(on(quad((0, -.055), (s * .24, -.335), (s * .47, -.095)), closed), .046 * px, INK)
        P.poly(on([(-.075, .040), (.075, .040), (0, -.060)], closed), INK)
        P.line(on([(-.06, .032), (.06, .032)], closed), .022 * px, INK)
    # his front and his back
    for back in (False, True):
        def body(xy):
            q = np.atleast_2d(np.asarray(xy, float))
            return body_uv(np.stack([q[:, 0], q[:, 1], 0 * q[:, 0]], 1), back)
        if look['stripes']:
            if not back:
                P.poly(body(oval((0, 1.10), (.36, .42))), look['second'])
            for s in (-1, 1):
                for y in (1.44, 1.22, 1.00):
                    P.poly(body([(s * .80, y + .07), (s * .80, y - .05), (s * .30, y)]), look['stripes'])
                for x in (.62, .84):
                    P.poly(body([(s * x - .045, 1.75), (s * x + .045, 1.75), (s * x, 1.44)]), look['stripes'])
                P.poly(body(oval((s * .30, .06), (.30, .19))), look['second'])
                P.poly(body(oval((s * 1.22, 1.52), (.20, .30))), look['second'])
            if back:
                for y in (2.75, 2.50, 2.25):
                    P.poly(body([(-.42, y + .05), (.42, y + .05), (0, y - .05)]), look['stripes'])
        if not back:                                        # toes, and the paws' fingers
            for s in (-1, 1):
                for x in (-.075, .075):
                    P.line(body([(s * .30 + x, .07), (s * .30 + x, .19)]), .030 * BODY_SCALE, INK)
                for y in (-.065, .065):
                    P.line(body([(s * 1.23, 1.52 + y), (s * 1.33, 1.52 + y)]), .026 * BODY_SCALE, INK)
    im = P.done()
    colours = {'ink': INK, 'fish': (88, 148, 196), 'belly': (226, 236, 242), 'fin': (44, 92, 148), 'white': (255, 255, 255),
               'milk': (255, 253, 246), 'glass': (206, 228, 240), 'cap': (40, 110, 220), 'label': (150, 217, 0),
               'red': (222, 40, 48), 'base': look['base']}
    for name, k in SWATCHES.items():
        y = HEAD_ROWS + 24
        im[y:y + SWATCH, k * SWATCH:(k + 1) * SWATCH] = colours[name]
    return im


# ------------------------------------------------------------------------------------------------ his things
def fish(p):
    """A fish along +Y from its tail (held) at 0 to its nose at 1.45."""
    b = ellipsoid(p, (0, .88, 0), (.215, .56, .13))
    t = ellipsoid(p, (0, .16, 0), (.10, .26, .05))
    q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
    f = capsule(q, (.03, .12, 0), (.23, -.16, 0), .07, .035)
    return smin(smin(b, t, .16), f, .05)


def fish_fins(p):
    return np.minimum(ellipsoid(p, (.20, .92, 0), (.13, .25, .035)), ellipsoid(p, (-.19, .66, 0), (.09, .14, .03)))


def fish_eyes(p):
    q = np.stack([p[..., 0], p[..., 1], np.abs(p[..., 2])], -1)
    return ellipsoid(q, (.02, 1.20, .085), (.055, .055, .035))


def fish_pupils(p):
    q = np.stack([p[..., 0], p[..., 1], np.abs(p[..., 2])], -1)
    return ellipsoid(q, (.025, 1.21, .110), (.030, .030, .020))


def round_box(r, h, k):
    def f(p, y):
        d = np.stack([np.hypot(p[..., 0], p[..., 2]) - (r - k), np.abs(p[..., 1] - y) - (h - k)], -1)
        return np.linalg.norm(np.maximum(d, 0), axis=-1) + np.minimum(d.max(-1), 0) - k
    return f


def bottle(p):
    return smin(round_box(.19, .27, .06)(p, .10), round_box(.095, .17, .03)(p, .44), .14)


def bottle_cap(p):
    return round_box(.118, .055, .025)(p, .62)


def bottle_label(p):
    return round_box(.206, .10, .012)(p, .07)


THINGS = {'fish': [(fish, 'fish', .05), (fish_fins, 'fin', .034), (fish_eyes, 'white', .030), (fish_pupils, 'ink', .02)],
          'milk': [(bottle, 'milk', .05), (bottle_cap, 'cap', .036), (bottle_label, 'label', .04)]}
# where a thing sits in the T-pose: its own +Y along the fist's grip, through the palm
HOLD = {'fish': ('R_Hand', (0, 0, .02)), 'milk': ('R_Hand', (0, -.05, .02))}


def things():
    """{thing: (positions in its own frame, normals, triangles, uv)}"""
    out = {}
    for name, pieces in THINGS.items():
        P, N, T, U, n = [], [], [], [], 0
        for f, colour, g in pieces:
            p, nn, t = surface(f, (-.42, -.36, -.32), (.42, 1.56 if name == 'fish' else .8, .32), g)
            pale = p[t][:, :, 0].mean(1) < -.05 if colour == 'fish' else np.zeros(len(t), bool)
            for tone, which in ((colour, ~pale), ('belly', pale)):          # (its belly paler)
                used, inv = np.unique(t[which], return_inverse=True)
                P.append(p[used]), N.append(nn[used]), T.append(inv.reshape(-1, 3) + n), U.append(swatch_uv(tone, len(used)))
                n += len(used)
        out[name] = tuple(np.concatenate(a) for a in (P, N, T, U))
    return out


# ------------------------------------------------------------------------------------------------ all of it
def split(pos, nrm, tris, W):
    """The body's corners by the picture they take (his head's front, his front, his back, his tail) -> (pos, nrm, uv, W, tris)."""
    mean = nrm[tris].sum(1)
    mid = pos[tris].mean(1)
    is_head = W[tris][:, :, BONES.index('Head')].min(1) > .5
    kind = np.where(mean[:, 2] < 0, 2, np.where(is_head, 0, 1))
    tail = W[:, [BONES.index('Tail%d' % k) for k in (1, 2, 3, 4)]].sum(1)
    kind = np.where(tail[tris].mean(1) > .5, 3, kind)
    P, N, U, S, T, n = [], [], [], [], [], 0
    for k in range(4):
        t = tris[kind == k]
        used, inv = np.unique(t, return_inverse=True)
        p = pos[used]
        P.append(p), N.append(nrm[used]), S.append(W[used])
        U.append(head_uv(p) if k == 0 else swatch_uv('base', len(p)) if k == 3 else body_uv(p, back=k == 2))
        T.append(inv.reshape(-1, 3) + n)
        n += len(used)
    return tuple(np.concatenate(a) for a in (P, N, U, S, T))


def eyelids(pos, nrm, uv, W, tris):
    """A copy of the skin round his eyes, a hair outside it, showing them closed: hidden until he sleeps."""
    q = pos - HEAD
    near = (np.abs(np.abs(q[:, 0]) - .485) < .24) & (np.abs(q[:, 1] - .15) < .24) & (nrm[:, 2] > .15) & \
        (W[:, BONES.index('Head')] > .5) & (uv[:, 1] < HEAD_ROWS / SIZE) & (uv[:, 0] < .5)
    t = tris[near[tris].all(1)]
    used, inv = np.unique(t, return_inverse=True)
    return pos[used] + .012 * nrm[used], nrm[used], inv.reshape(-1, 3), head_uv(pos[used], closed=True)


def build():
    pos, nrm, tris = surface(shape, (-1.45, -.12, -1.55), (1.45, 3.32, .82), GRID)
    W = skin(pos)
    p, n, uv, w, t = split(pos, nrm, tris, W)
    out = dict(pos=p, nrm=n, uv=uv, weights=w, tris=t, bones=np.array(BONES), mm=np.array(MM),
               joints=np.array(list(JOINTS)), places=np.array([JOINTS[j] for j in JOINTS], float), tail=np.array(TAIL),
               ink=swatch_uv('ink', 1)[0])
    for name, (a, b, c, d) in dict(things(), lids=eyelids(p, n, uv, w, t)).items():
        out.update({name + '_pos': a, name + '_nrm': b, name + '_tris': c, name + '_uv': d})
    return out


def packed(d):
    """The numbers as they are kept: as small as they may be."""
    out = {}
    for k, v in d.items():
        if v.dtype.kind == 'f' and v.ndim and len(v) > 40:
            v = np.round(v, 5).astype(np.float32 if not k.endswith('nrm') else np.float16)
        elif k.endswith('tris'):
            v = v.astype(np.uint16)
        out[k] = v
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--out', default=OUT)
    args = ap.parse_args()
    d = build()
    os.makedirs(args.out, exist_ok=True)
    np.savez_compressed(os.path.join(args.out, 'catonix.npz'), **packed(d))
    for i, look in enumerate(LOOKS):
        Image.fromarray(texture(look)).save(os.path.join(args.out, 'catonix_%d.png' % (i + 1)), optimize=True)
    print('body: %d vertices, %d triangles; %s' % (len(d['pos']), len(d['tris']), ', '.join(
        '%s %d' % (k, len(d[k + '_tris'])) for k in ('fish', 'milk', 'lids'))))
    print('%.0f mm to the tips of his ears; files: %s' % (d['pos'][:, 1].max() * MM, ', '.join(
        '%s %d KB' % (f, os.path.getsize(os.path.join(args.out, f)) // 1024) for f in sorted(os.listdir(args.out))
        if f.startswith('catonix'))))


if __name__ == '__main__':
    sys.exit(main())
