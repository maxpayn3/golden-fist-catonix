"""(CATONIX) A guest's pictures, made from his own model (no picture of his game is used): a portrait (head and
shoulders), a full-body costume picture, and his name in block letters.

render(): an orthographic look from the front, a little turned, his textures sampled nearest, lit from the front;
transparent around him. The portrait is framed so that his head sits where the definition's ART says (PORTRAIT_FACE),
so the title's layouts frame it as they frame every fighter's.

Written for this project (no third-party code).
"""
import numpy as np

from . import body

PORTRAIT = (1000, 1060)                  # (w, h)
PORTRAIT_FACE = (500, 345, 145)          # (x, y, eyes to chin) in pixels: the definitions' ART bust and body
COSTUME = (560, 760)
TURN = np.radians(12)


def _view(turn=TURN):
    c, s = np.cos(turn), np.sin(turn)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def render(f, size, centre, mm_per_px, turn=TURN, light=(0.3, 0.5, 1.0)):
    """f: body.Fit (its parts in the bind pose). size (w, h); centre: the model point (mm) drawn at the picture's
    middle... given as (model point (3,), picture point (x, y)). -> (h, w, 4) uint8."""
    w, h = size
    V = _view(turn)
    (point, at) = centre
    img = np.zeros((h, w, 4), np.float64)
    depth = np.full((h, w), -np.inf)
    L = np.asarray(light, np.float64)
    L = L / np.linalg.norm(L)
    for name, pos, nrm, uv, bones, weights, tris, image, colour in body.pieces(f):
        if not len(tris):
            continue
        P = (np.asarray(pos, np.float64) - point) @ V.T
        N = np.asarray(nrm, np.float64) @ V.T
        X = at[0] - P[:, 0] / mm_per_px                   # (his left, +X, on the picture's right as he faces us)
        Y = at[1] - P[:, 1] / mm_per_px
        Z = P[:, 2]
        tex = image if image is not None else np.tile(np.array(colour or (200, 200, 200, 255), np.uint8), (2, 2, 1))
        th, tw = tex.shape[:2]
        UV = np.asarray(uv, np.float64)
        for a, b, c in np.asarray(tris, np.int64):
            xs, ys = X[[a, b, c]], Y[[a, b, c]]
            x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), w - 1))
            y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), h - 1))
            if x1 < x0 or y1 < y0:
                continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
            l0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
            l1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            l2 = 1 - l0 - l1
            inside = (l0 >= 0) & (l1 >= 0) & (l2 >= 0)
            if not inside.any():
                continue
            z = l0 * Z[a] + l1 * Z[b] + l2 * Z[c]
            region = depth[y0:y1 + 1, x0:x1 + 1]
            near = inside & (z > region)
            if not near.any():
                continue
            u = (l0 * UV[a, 0] + l1 * UV[b, 0] + l2 * UV[c, 0]) % 1.0
            v = (l0 * UV[a, 1] + l1 * UV[b, 1] + l2 * UV[c, 1]) % 1.0
            texel = tex[np.minimum((v * th).astype(int), th - 1), np.minimum((u * tw).astype(int), tw - 1)].astype(np.float64)
            n = l0[..., None] * N[a] + l1[..., None] * N[b] + l2[..., None] * N[c]
            n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)
            shade = .35 + .65 * np.clip(n @ L, 0, 1)
            colour_here = np.concatenate([texel[..., :3] * shade[..., None], np.full(shade.shape + (1,), 255.0)], -1)
            out = img[y0:y1 + 1, x0:x1 + 1]
            out[near] = colour_here[near]
            region[near] = z[near]
    return np.clip(img, 0, 255).astype(np.uint8)


def portrait(f):
    """His head and shoulders: his head at PORTRAIT_FACE (its eyes to its chin the head joint's height over the
    neck's, about)."""
    head, neck = f.frames['Head'][:3, 3], f.frames['Neck'][:3, 3]
    chin_to_eyes = max(np.linalg.norm(head - neck) * 1.3, 60.0)
    mm = chin_to_eyes / PORTRAIT_FACE[2]
    face = head + np.array([0, chin_to_eyes * .35, 0])
    return render(f, PORTRAIT, (face, PORTRAIT_FACE[:2]), mm)


def costume(f):
    """All of him, feet to head, in the costume chooser's picture."""
    tall = max(float(p['pos'][:, 1].max()) for p in f.parts if not p.get('thing'))
    mm = tall / (COSTUME[1] * .9)
    return render(f, COSTUME, (np.array([0, tall / 2, 0]), (COSTUME[0] / 2, COSTUME[1] / 2)), mm)


# block letters, 5 x 7 (1: filled)
GLYPHS = {
    'A': '01110 10001 10001 11111 10001 10001 10001', 'B': '11110 10001 10001 11110 10001 10001 11110',
    'C': '01111 10000 10000 10000 10000 10000 01111', 'D': '11110 10001 10001 10001 10001 10001 11110',
    'E': '11111 10000 10000 11110 10000 10000 11111', 'F': '11111 10000 10000 11110 10000 10000 10000',
    'G': '01111 10000 10000 10111 10001 10001 01111', 'H': '10001 10001 10001 11111 10001 10001 10001',
    'I': '11111 00100 00100 00100 00100 00100 11111', 'J': '00111 00010 00010 00010 00010 10010 01100',
    'K': '10001 10010 10100 11000 10100 10010 10001', 'L': '10000 10000 10000 10000 10000 10000 11111',
    'M': '10001 11011 10101 10101 10001 10001 10001', 'N': '10001 11001 10101 10011 10001 10001 10001',
    'O': '01110 10001 10001 10001 10001 10001 01110', 'P': '11110 10001 10001 11110 10000 10000 10000',
    'Q': '01110 10001 10001 10001 10101 10010 01101', 'R': '11110 10001 10001 11110 10100 10010 10001',
    'S': '01111 10000 10000 01110 00001 00001 11110', 'T': '11111 00100 00100 00100 00100 00100 00100',
    'U': '10001 10001 10001 10001 10001 10001 01110', 'V': '10001 10001 10001 10001 10001 01010 00100',
    'W': '10001 10001 10001 10101 10101 10101 01010', 'X': '10001 10001 01010 00100 01010 10001 10001',
    'Y': '10001 10001 01010 00100 00100 00100 00100', 'Z': '11111 00001 00010 00100 01000 10000 11111',
    ' ': '00000 00000 00000 00000 00000 00000 00000', '.': '00000 00000 00000 00000 00000 01100 01100',
}


def name_picture(text, size=(667, 234), colour=(255, 255, 255)):
    """His name in block letters with a dark edge, as wide as fits."""
    text = text.upper()
    cols = 6 * len(text) - 1
    cell = max(2, min((size[0] - 40) // cols, (size[1] - 40) // 7))
    w, h = size
    alpha = np.zeros((h, w))
    x = (w - cols * cell) // 2
    y = (h - 7 * cell) // 2
    for ch in text:
        rows = GLYPHS.get(ch, GLYPHS[' ']).split()
        for r, row in enumerate(rows):
            for c, bit in enumerate(row):
                if bit == '1':
                    alpha[y + r * cell:y + (r + 1) * cell, x + c * cell:x + (c + 1) * cell] = 1
        x += 6 * cell
    edge = np.zeros_like(alpha)
    k = max(2, cell // 4)
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            edge = np.maximum(edge, np.roll(np.roll(alpha, dy, 0), dx, 1))
    img = np.zeros((h, w, 4), np.uint8)
    img[..., 3] = (edge * 255).astype(np.uint8)
    img[alpha > 0, :3] = colour
    return img
