#!/usr/bin/env python3
"""(CATONIX) Draws the cat's pictures for the game's screens from his own body (make_catonix.py, ttt2char/own/): his
portrait, both costumes standing, his name.

    python3 tools/characters/make_catonix_pictures.py --font Anton.ttf

They are kept in ttt2char/own/ (portrait.png, costume1.png, costume2.png, name.png); the importer fits them to the
game's own frames on the player's machine. The body is posed on the made-up skeleton of the tests: nothing of any game
is read. numpy and Pillow only.
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'tests')]

from ttt2char.convert import retarget  # noqa: E402
from ttt2char.own import body, poses  # noqa: E402
from ttt2char.ttt2 import bone  # noqa: E402

LIGHT = np.array([.40, .62, .68])
SMOOTH = 3                                  # samples a pixel, each way


def turned(yaw, pitch):
    a, b = np.radians([yaw, pitch])
    return np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]]) @ \
        np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])


def posed(fit, key, show):
    """[(pos, nrm, uv, triangles, lit)] of him in a key pose (poses.py) with the things of `show`."""
    rig, sk = poses.Rig(fit), retarget.ttt2_skeleton(fit.skel)
    R, P = retarget.pose(sk, rig.values([(0, key)], 1))
    M = np.tile(np.eye(4), (R.shape[1], 1, 1))
    M[:, :3, :3], M[:, :3, 3] = R[0], P[0]
    D = M @ np.linalg.inv(bone.world_matrices(fit.skel))
    out = []
    for name, pos, nrm, uv, bones, weights, tris, ink in body.pieces(fit):
        if name.split('_')[0] in body.SHOWN and name.split('_')[0] not in show:
            continue
        m = np.einsum('vk,vkij->vij', weights, D[bones])
        out.append((np.einsum('vij,vj->vi', m[:, :3, :3], pos) + m[:, :3, 3], np.einsum('vij,vj->vi', m[:, :3, :3], nrm), uv, tris, not ink))
    return out


def draw(items, picture, view, centre, scale, w, h):
    """(h, w, 4) uint8: the items seen along `view`'s z, `centre` in the middle, `scale` pixels per mm, on nothing."""
    W, H, k = w * SMOOTH, h * SMOOTH, scale * SMOOTH
    img, depth = np.zeros((H, W, 4)), np.full((H, W), -np.inf)
    light, side = LIGHT / np.linalg.norm(LIGHT), picture.shape[0]
    for pos, nrm, uv, tris, lit in items:
        p, n = (pos - centre) @ view.T, nrm @ view.T
        sx, sy = p[:, 0] * k + W / 2, H / 2 - p[:, 1] * k
        a, b, c = tris.T
        area = (sx[b] - sx[a]) * (sy[c] - sy[a]) - (sx[c] - sx[a]) * (sy[b] - sy[a])
        for t in np.nonzero(area < -1e-9)[0]:                           # (its front to us)
            i = tris[t]
            x, y = sx[i], sy[i]
            x0, x1 = max(int(x.min()), 0), min(int(x.max()) + 1, W - 1)
            y0, y1 = max(int(y.min()), 0), min(int(y.max()) + 1, H - 1)
            if x0 > x1 or y0 > y1:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
            w1 = ((gx - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (gy - y[0])) / area[t]
            w2 = ((x[1] - x[0]) * (gy - y[0]) - (gx - x[0]) * (y[1] - y[0])) / area[t]
            w0 = 1 - w1 - w2
            z = w0 * p[i[0], 2] + w1 * p[i[1], 2] + w2 * p[i[2], 2]
            near = depth[y0:y1 + 1, x0:x1 + 1]
            m = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6) & (z > near)
            if not m.any():
                continue
            near[m] = z[m]
            ww = np.stack([w0[m], w1[m], w2[m]], 1)
            q = np.clip((ww @ uv[i] * side).astype(int), 0, side - 1)
            colour = picture[q[:, 1], q[:, 0], :3].astype(np.float64)
            if lit:
                nn = ww @ n[i]
                nn /= np.linalg.norm(nn, axis=1, keepdims=True) + 1e-9
                shade = np.clip(nn @ light * .75 + .42, 0, 1)[:, None]
                colour = colour * (np.array([.66, .68, .80]) + np.array([.34, .32, .20]) * shade)
            img[y0:y1 + 1, x0:x1 + 1][m] = np.concatenate([colour, np.full((len(colour), 1), 255.0)], 1)
    img[..., :3] *= img[..., 3:] / 255
    img = img.reshape(h, SMOOTH, w, SMOOTH, 4).mean((1, 3))
    img[..., :3] /= np.maximum(img[..., 3:], 1e-9) / 255
    return np.clip(img + .5, 0, 255).astype(np.uint8)


# the portrait: the fish on his shoulder, his other paw up
PORTRAIT = dict(poses.STANCE, hip=(0, .84, 0), hips=(-20, 0, 0), chest=(-16, 2, 0), head=(-4, -2, -5),
                arm_R=((-.95, -.25, .30), (-.62, .76, .22)), hand_R=70, arm_L=((.50, -.55, .55), (-.35, .55, .80)))
STANDING = dict(poses.STANCE, hips=(0, 2, 0), chest=(0, 3, 0), head=(0, 0, 4), arm_R=((-.55, -.80, .20), (-.30, -.75, .60)),
                arm_L=((.55, -.80, .20), (.30, -.75, .60)), foot_R=(-.31, .19, -.02), foot_L=(.31, .19, .06), step_R=(-14, 0), step_L=(14, 0),
                hip=(0, .86, 0))


def name_picture(font, text='CATONIX'):
    f = ImageFont.truetype(font, 200)
    x0, y0, x1, y1 = f.getbbox(text, stroke_width=10)
    im = Image.new('RGBA', (x1 - x0 + 40, y1 - y0 + 40), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((20 - x0, 20 - y0), text, font=f, fill=(255, 255, 255, 255), stroke_width=10, stroke_fill=(20, 16, 24, 255))
    return im


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--font', required=True, help='a bold font for his name (Anton, SIL Open Font License)')
    args = ap.parse_args()
    import test_tekken3_body as made_up
    out = os.path.join(HERE, 'ttt2char', 'own')
    fit = body.fit(made_up.donor_skeleton(), log=lambda s: None)

    def save(name, img):
        Image.fromarray(img).save(os.path.join(out, name), optimize=True)
    view = turned(-20, 4)
    # (ART in characters/catonix.py says where his eyes are in the portrait)
    save('portrait.png', draw(posed(fit, PORTRAIT, {'fish'}), body.picture(0), view, np.array([-60, 760.0, 0]), .66, 1000, 1060))
    eyes = np.array([0, 2.30 + .165, .66]) * fit.mm
    print('about his eyes: (%d, %d)' % tuple(np.array([500, 530]) + ((eyes - [-60, 760, 0]) @ view.T)[:2] * .66 * [1, -1]))
    for n in (0, 1):
        save('costume%d.png' % (n + 1), draw(posed(fit, STANDING, ()), body.picture(n), turned(-24, 4), np.array([0, 700.0, 0]), .5, 560, 760))
    name_picture(args.font).save(os.path.join(out, 'name.png'), optimize=True)


if __name__ == '__main__':
    main()
