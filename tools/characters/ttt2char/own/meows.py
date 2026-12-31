"""(CATONIX) The cat's voice, made of numbers: meows, hisses and a purr, as the clips convert/voice.py puts into the
donor's sound banks (Clips). No recording is used.

A meow is a tone with its overtones whose pitch rises and falls, sung through a mouth that opens and closes (two peaks
of loudness over the overtones, moving). Written for this project (no third-party code).
"""
import numpy as np

RATE = 32000


def noise(n, seed):
    """n values of noise, mean 0 and spread 1, the same on every device: whole numbers only (splitmix64, twelve even
    values added up). Not numpy.random's: the app's numpy is built without it (tools/android/python.sh)."""
    x = (np.arange(1, 12 * n + 1, dtype=np.uint64) + np.uint64(seed << 32)) * np.uint64(0x9E3779B97F4A7C15)
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    x = (x ^ (x >> np.uint64(31))) >> np.uint64(40)
    return x.astype(np.int64).reshape(n, 12).sum(1) / float(1 << 24) - 6


def curve(points, n):
    """n values through points [(place 0..1, value)], eased between them."""
    t = np.linspace(0, 1, n)
    x, y = np.array([p[0] for p in points], float), np.array([p[1] for p in points], float)
    k = np.clip(np.searchsorted(x, t, 'right') - 1, 0, len(x) - 2)
    u = np.clip((t - x[k]) / (x[k + 1] - x[k]), 0, 1)
    return y[k] + (y[k + 1] - y[k]) * u * u * (3 - 2 * u)


def meow(seconds, pitch, mouth, loud=None, breath=.02, rough=0.0, seed=1):
    """pitch: [(place, Hz)]; mouth: [(place, 0 shut .. 1 open)]; loud: [(place, 0..1)]; breath: noise; rough: growl."""
    n = int(seconds * RATE)
    knots = np.arange(0, n + 800, 800)
    random = noise(len(knots) + n, seed)
    wobble = np.interp(np.arange(n), knots, .006 * random[:len(knots)])
    f0 = curve(pitch, n) * (1 + wobble)
    phase = 2 * np.pi * np.cumsum(f0) / RATE
    opened = curve(mouth, n)
    f1, f2 = 380 + 720 * opened, 1100 + 900 * opened
    out, k = np.zeros(n), 1
    while k * f0.min() < RATE / 2 - 500 and k < 40:
        f = k * f0
        a = (np.exp(-((f - f1) / 260) ** 2) + .55 * np.exp(-((f - f2) / 380) ** 2) + .10 / k) * (f < RATE / 2 - 500)
        out += a * np.sin(k * phase + k * k * .3)
        k += 1
    air = random[len(knots):]
    air = air - np.convolve(air, np.ones(6) / 6, 'same')
    out += breath * air * (.4 + opened)
    if rough:
        out *= 1 - rough * (.5 + .5 * np.sin(2 * np.pi * 62 * np.arange(n) / RATE))
    return finished(out * curve(loud or [(0, 0), (.12, 1), (.6, .85), (1, 0)], n))


def hiss(seconds, seed=2):
    n = int(seconds * RATE)
    x = noise(n, seed)
    x = x - np.convolve(x, np.ones(5) / 5, 'same')
    return finished(x * curve([(0, 0), (.08, 1), (.5, .7), (1, 0)], n), .5)


def purr(seconds, seed=3):
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    beat = 24 + 3 * np.sign(np.sin(2 * np.pi * t / 1.5))              # (breathing in and out)
    p = 2 * np.pi * np.cumsum(beat) / RATE
    x = noise(n, seed)
    x = np.convolve(x, np.ones(24) / 24, 'same')
    pulses = np.maximum(np.sin(p), 0) ** 3
    body = np.sin(3 * p) + .7 * np.sin(5 * p) + .5 * np.sin(8 * p) + .3 * np.sin(13 * p)
    breath = .55 + .45 * np.abs(np.sin(np.pi * t / 1.5))
    return finished((3 * x * pulses + .5 * body * pulses) * breath * curve([(0, 0), (.06, 1), (.9, 1), (1, 0)], n), .55)


def finished(x, level=.8):
    x = x / max(float(np.abs(x).max()), 1e-9) * level
    return np.round(x * 32767).astype(np.int16)[None]


def clips():
    """{(category, size): [(name, rate, int16 [1, samples])]}, as convert/voice.Clips.kinds."""
    up = lambda f, s, **kw: meow(s, [(0, f * .8), (.3, f * 1.25), (1, f * .8)], [(0, .1), (.35, 1), (1, .15)], **kw)
    kinds = {
        ('atk', 's'): [up(620, .20), up(700, .18, seed=4), up(560, .22, seed=5)],
        ('atk', 'm'): [up(600, .30, seed=6), up(680, .28, rough=.3, seed=7)],
        ('atk', 'l'): [meow(.62, [(0, 420), (.25, 760), (.7, 700), (1, 380)], [(0, .1), (.3, 1), (.75, .8), (1, .1)], rough=.35, seed=8),
                       meow(.55, [(0, 500), (.3, 880), (1, 460)], [(0, .2), (.3, 1), (1, .1)], rough=.25, seed=9)],
        ('org', None): [hiss(.45)],
        ('dmg', 's'): [up(780, .16, seed=10), up(840, .15, seed=11)],
        ('dmg', 'm'): [meow(.30, [(0, 900), (.4, 760), (1, 480)], [(0, .8), (.4, 1), (1, .2)], rough=.3, seed=12)],
        ('dmg', 'l'): [meow(.45, [(0, 980), (.3, 860), (1, 430)], [(0, .9), (.4, 1), (1, .1)], rough=.4, seed=13)],
        ('ko', None): [meow(1.2, [(0, 700), (.2, 980), (.6, 620), (1, 260)], [(0, .3), (.2, 1), (.6, .7), (1, .05)],
                            loud=[(0, 0), (.06, 1), (.5, .8), (1, 0)], rough=.2, seed=14)],
        ('intro', None): [meow(.85, [(0, 420), (.3, 640), (.65, 600), (1, 400)], [(0, 0), (.4, 1), (.7, .7), (1, .05)], seed=15)],
        ('win', None): [purr(3.0)],
        ('name', None): [meow(1.0, [(0, 440), (.35, 720), (.7, 640), (1, 420)], [(0, 0), (.35, 1), (.75, .6), (1, .05)], seed=16)],
    }
    return {k: [('cat_%s%s%02d' % (k[0], k[1] or '', i), RATE, a) for i, a in enumerate(v)] for k, v in kinds.items()}


class Clips:
    """What convert/voice.build asks a fighter's clips for."""
    STORED_ONCE = True              # (a meow on several tones is kept once: his purr is long)
    ONLY_OWN = True                 # (nothing of the donor is heard in him, whatever its tones are named)

    def __init__(self):
        self.kinds = clips()

    def kiai(self):
        return [c for size in 'sml' for c in self.kinds.get(('atk', size), [])] + self.kinds.get(('org', None), [])

    def damage(self, sizes):
        return [c for size in sizes for c in self.kinds.get(('dmg', size), [])]

    def pick(self, kind, counter):
        from ..convert import voice
        return voice.Clips.pick(self, kind, counter)
