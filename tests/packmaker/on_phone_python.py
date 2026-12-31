"""The importer's own tests, run by the pack maker's Python (tests/packmaker/run.sh puts this module in the test zip in
place of tools/android/ttt2_phone.py), on made-up data only.

main([FOLDER, PATTERN...]): runs the tests of FOLDER whose files match a PATTERN, and prints one digest of every number
and byte string the importer's functions returned on the way. The same digest from two processors (or two runs) means
that every intermediate result was the same bit for bit.
"""
import fnmatch
import hashlib
import io
import math
import os
import re
import struct
import sys
import threading
import types
import unittest


class Trace:
    """A digest of what the functions of ttt2char return (arrays, bytes, numbers; not objects or text). In their order;
    but those of the picture encoder's threads (convert/art.py; whoever asks waits for each picture in turn), which run
    beside the rest in no fixed order, are added up."""

    def __init__(self):
        import numpy
        self.array, self.digest, self.count = numpy.ndarray, hashlib.sha256(), 0
        self.lock, self.main, self.beside = threading.Lock(), threading.get_ident(), 0
        self.numbers = (int, float, numpy.generic)

    def add(self, value, depth=0):
        if isinstance(value, self.array):
            if value.dtype != object:
                self.digest.update(repr((value.dtype.str, value.shape)).encode() + value.tobytes())
                self.count += 1
        elif isinstance(value, (bytes, bytearray)):
            self.digest.update(b'b' + bytes(value))
            self.count += 1
        elif isinstance(value, self.numbers) and not isinstance(value, bool):
            self.digest.update(repr(value).encode() if isinstance(value, int) else struct.pack('<d', float(value))
                               if not isinstance(value, complex) and getattr(value, 'dtype', None) is None
                               else value.tobytes())
            self.count += 1
        elif depth < 4 and isinstance(value, (tuple, list)):
            for v in value:
                self.add(v, depth + 1)
        elif depth < 4 and isinstance(value, dict):
            for k, v in value.items():              # (in its order: an order that changes is a difference too)
                # (a key this large is an object's id(), its address: a table to look it up by, another in each run)
                known = isinstance(k, (str, tuple)) or isinstance(k, int) and abs(k) < 2 ** 32
                self.digest.update(repr(k).encode() if known else b'k')
                self.add(v, depth + 1)

    def start(self):
        m = sys.monitoring
        m.use_tool_id(m.PROFILER_ID, 'the results')

        def returned(code, offset, value):
            if 'ttt2char/' not in code.co_filename:
                return m.DISABLE            # (never asked about this function again)
            if value is not None and type(value) is not int and type(value) is not bool:
                with self.lock:
                    if threading.get_ident() == self.main:
                        self.add(value)
                    else:
                        ordered, self.digest = self.digest, hashlib.sha256()
                        self.add(value)
                        ordered, self.digest = self.digest, ordered
                        self.beside = (self.beside + int.from_bytes(ordered.digest())) % 2 ** 256
        m.register_callback(m.PROFILER_ID, m.events.PY_RETURN, returned)
        m.set_events(m.PROFILER_ID, m.events.PY_RETURN)

    def stop(self):
        sys.monitoring.set_events(sys.monitoring.PROFILER_ID, 0)
        self.digest.update(b'%064x' % self.beside)


def stand_ins():
    """What the tests alone need and the app's Python is built without: numpy.random (compiled) and numpy.testing, by
    Python's own random; asyncio (unittest.mock asks it one question)."""
    import random
    import numpy as np

    os.urandom = random.Random(1).randbytes     # (test_tekken3_disc.py's fillers: the same in each run)

    class Generator:
        def __init__(self, seed=0):
            self._r = random.Random(seed)

        def _fill(self, size, one):
            if size is None:
                return one()
            shape = (size,) if isinstance(size, int) else tuple(size)
            return np.array([one() for _ in range(int(np.prod(shape)))]).reshape(shape)

        def random(self, size=None, dtype=float):
            return np.asarray(self._fill(size, self._r.random)).astype(dtype)

        rand = random

        def uniform(self, low=0.0, high=1.0, size=None):
            return self._fill(size, lambda: self._r.uniform(low, high))

        def normal(self, loc=0.0, scale=1.0, size=None):
            return self._fill(size, lambda: self._r.gauss(loc, scale))

        def standard_normal(self, size=None):
            return self.normal(size=size)

        def integers(self, low, high=None, size=None, dtype=np.int64):
            low, high = (0, low) if high is None else (low, high)
            return np.asarray(self._fill(size, lambda: self._r.randrange(int(low), int(high)))).astype(dtype)[()]

        randint = integers

        def choice(self, values, size=None, replace=True):
            values = np.arange(values) if isinstance(values, int) else np.asarray(values)
            if not replace:
                return values[self._r.sample(range(len(values)), size)]
            return values[self._fill(size, lambda: self._r.randrange(len(values)))]

        def permutation(self, values):
            values = np.arange(values) if isinstance(values, int) else np.asarray(values)
            return values[self._r.sample(range(len(values)), len(values))]

        def dirichlet(self, alpha, size=None):
            rows = [[self._r.gammavariate(a, 1) for a in alpha] for _ in range(size or 1)]
            out = np.array([[v / sum(row) for v in row] for row in rows])
            return out if size else out[0]

    class RandomState(Generator):
        """numpy's older one, number for number (some tests' limits are set for its numbers): the Mersenne Twister
        Python has too, seeded numpy's way."""
        def __init__(self, seed=0):
            super().__init__()
            state = [seed & 0xFFFFFFFF]
            for n in range(1, 624):
                state.append((1812433253 * (state[-1] ^ state[-1] >> 30) + n) & 0xFFFFFFFF)
            self._r.setstate((3, tuple(state) + (624,), None))
            self._next = None

        def uniform(self, low=0.0, high=1.0, size=None):
            return self._fill(size, lambda: low + (high - low) * self._r.random())

        def normal(self, loc=0.0, scale=1.0, size=None):
            def one():
                if self._next is not None:
                    value, self._next = self._next, None
                    return loc + scale * value
                while True:
                    a, b = 2 * self._r.random() - 1, 2 * self._r.random() - 1
                    r = a * a + b * b
                    if 0 < r < 1:
                        break
                f = math.sqrt(-2 * math.log(r) / r)
                self._next = f * a
                return loc + scale * f * b
            return self._fill(size, one)

    def assert_allclose(actual, desired, rtol=1e-7, atol=0, err_msg='', verbose=True):
        if not np.allclose(actual, desired, rtol, atol, equal_nan=True):
            raise AssertionError('%s\n%r\n%r' % (err_msg, actual, desired))

    def assert_array_equal(actual, desired, err_msg='', verbose=True):
        if not np.array_equal(np.broadcast_arrays(actual, desired)[0], np.broadcast_arrays(actual, desired)[1]):
            raise AssertionError('%s\n%r\n%r' % (err_msg, actual, desired))

    def tests_only(made):
        """(For the tests' own fillers. The importer asking for it fails here as it does on a phone.)"""
        def one(*args, **kwargs):
            if 'ttt2char/' in sys._getframe(1).f_code.co_filename:
                raise ModuleNotFoundError("No module named 'numpy.random._generator' (the app's numpy has no numpy.random)")
            return made(*args, **kwargs)
        return one

    for name, names in (('numpy.random', {'default_rng': tests_only(Generator), 'RandomState': tests_only(RandomState)}),
                        ('numpy.testing', {'assert_allclose': assert_allclose,
                                           'assert_array_equal': assert_array_equal}),
                        ('asyncio', {'iscoroutinefunction': lambda f: False})):
        module = types.ModuleType(name)
        vars(module).update(names)
        sys.modules[name] = module
        if name.startswith('numpy.'):
            setattr(np, name[6:], module)


# What asks for a part of numpy the app has not, in functions no fighter made on a phone gets to: Tekken 7's and 8's
# effects, and the C part that thins out their models (ttt2_phone.stand_ins)
OTHER_GAMES = {('ttt2char.convert.particles', 'np.random.default_rng'),
               ('ttt2char.convert.decimate', 'np.ctypeslib.ndpointer')}


def every_import():
    """Imports every module of the importer that making a fighter on the phone may reach, everything those import inside
    their functions, and asks for every np.<name> they use (numpy looks some of its parts up only then): what this
    Python was built without shows here, not on a phone. -> what failed."""
    import dis
    import importlib.util
    failed, seen, todo = [], set(), []
    archive = importlib.import_module('ttt2char').__spec__.loader
    for name in archive._get_files():
        if re.match(r'ttt2char/(tekken3/|own/|ttt2/|convert/|ctr/|characters/|\w+\.pyc$)', name) and name.endswith('.pyc'):
            module = name[:-4].replace('/', '.').removesuffix('.__init__')
            # (Tekken 7's and 8's own, and the PC's program of one's armour)
            if not re.search(r'8$|native_armor_king|python_packages', module):
                todo.append(module)

    def inside(code):
        for i in dis.get_instructions(code):
            if i.opname == 'IMPORT_NAME' and not i.argval.startswith('ttt2char'):
                yield i.argval
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                yield from inside(const)

    def of_numpy(code):
        """The np.a.b.c names a module's code uses."""
        said = list(dis.get_instructions(code))
        for i, first in enumerate(said):
            if first.opname in ('LOAD_GLOBAL', 'LOAD_NAME') and first.argval == 'np':
                names = []
                for more in said[i + 1:]:
                    if more.opname not in ('LOAD_ATTR', 'LOAD_METHOD'):
                        break
                    names.append(more.argval)
                yield tuple(names)
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                yield from of_numpy(const)

    import numpy
    asked = 0
    own = {part for name in archive._get_files() if name.startswith('ttt2char/') for part in name.removesuffix('.pyc').split('/')}
    for module in sorted(todo):
        try:
            importlib.import_module(module)
            code = importlib.util.find_spec(module).loader.get_code(module)
            wanted = set(inside(code))
        except Exception as error:
            failed.append('%s: %s: %s' % (module, type(error).__name__, error))
            continue
        for names in sorted(set(of_numpy(code))):
            value, asked = numpy, asked + 1
            try:
                for part in names:
                    value = getattr(value, part)
            except (ImportError, AttributeError) as error:
                if (module, '.'.join(('np',) + names)) not in OTHER_GAMES:
                    failed.append('%s: np.%s: %s' % (module, '.'.join(names), error))
        for name in sorted(w for w in wanted if w and w not in seen and w.split('.')[0] not in own):
            seen.add(name)
            try:
                importlib.import_module(name)
            except ImportError as error:
                failed.append('%s: imports %s: %s' % (module, name, error))
    print('%d modules, %d of the standard library and the packages, %d uses of numpy, %d failed'
          % (len(todo), len(seen), asked, len(failed)))
    return failed


def each(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from each(t)
        else:
            yield t


def same_game(phone, folder, wua):
    """The importer's readers on an installed folder and on a .wua of the same files: the same answers."""
    from ttt2char import importer
    a, x = importer._archives(folder), importer._rpx(folder)
    fd = os.open(wua, os.O_RDONLY)      # (as the app hands it over)
    phone._open_game('/proc/self/fd/%d' % fd)
    b, y = importer._archives(wua), importer._rpx(wua)
    assert a.where == b.where and a.indices == b.indices and len(a.where) >= 5
    for key in a.where:
        assert a.read(key) == b.read(key) and a.raw(key) == b.raw(key), '%08x' % key
    assert x.sections == y.sections and x.sections
    print('%d archive entries, %d sections' % (len(a.where), len(x.sections)))
    return 0


def main(args):
    import ttt2_phone_app           # (tools/android/ttt2_phone.py itself, under this name in the test zip)
    ttt2_phone_app.stand_ins()
    if args[1] == 'imports':
        failed = every_import()
        print('\n'.join(failed))
        return 1 if failed else 0
    if args[1] == 'pinned':
        # (what the app runs, with the made-up disc's files in place of the real one's: run.py)
        import json
        from ttt2char.tekken3 import disc
        with open(args[2]) as f:
            disc.PINNED = {path: tuple(pin) for path, pin in json.load(f).items()}
        rest = args[3:]
        return ttt2_phone_app.main(rest if rest[0] == 'add' else ['check'] + rest)
    if args[1] == 'wua':
        return same_game(ttt2_phone_app, *args[2:])
    folder, patterns = args[1], [a for a in args[2:] if a[0] != '-']
    left_out = [a[1:] for a in args[2:] if a[0] == '-']
    # (a path of the repository's own, for the tests that find its files by it; the modules come from the zip)
    sys.path.append(folder)
    sys.path.append(os.path.dirname(folder))
    import numpy
    import PIL.Image
    print('Python %s, numpy %s, Pillow %s, %s' % (sys.version.split()[0], numpy.__version__, PIL.__version__,
                                                  os.uname().machine))
    import ttt2char
    assert '.zip' in ttt2char.__file__ or 'packmaker' in ttt2char.__file__, ttt2char.__file__
    stand_ins()
    sys.modules['ttt2_phone'] = ttt2_phone_app      # (the app's own, for the tests that make a fighter as it does)
    loader, suite = unittest.TestLoader(), unittest.TestSuite()
    for name in sorted(os.listdir(folder)):
        if any(fnmatch.fnmatch(name, p) for p in patterns):
            suite.addTests(t for t in each(loader.loadTestsFromName(name[:-3])) if t.id().split('.')[-1] not in left_out)
    trace, out = Trace(), io.StringIO()
    trace.start()
    result = unittest.TextTestRunner(stream=out if os.environ.get('SHOW') != '1' else sys.stderr, verbosity=2).run(suite)
    trace.stop()
    if not result.wasSuccessful():
        print(out.getvalue()[-6000:])
    print('%d tests, %d failed, %d skipped; %d results, digest %s' % (
        result.testsRun, len(result.failures) + len(result.errors), len(result.skipped), trace.count,
        trace.digest.hexdigest()))
    return 0 if result.wasSuccessful() else 1
