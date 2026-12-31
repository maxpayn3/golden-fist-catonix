"""The phone's trial of the shared converter (try_fighters.py), as far as a made-up copy (tekken3_disc.py) takes it: the
game's half needs the game.

    python3 -m unittest tools/characters/tests/test_try_fighters.py
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

import tekken3_disc as made  # noqa: E402
import ttt2_made_up as ttt2  # noqa: E402
import try_fighters  # noqa: E402
from ttt2char import importer  # noqa: E402
from ttt2char.convert import voice  # noqa: E402
from ttt2char.tekken3 import disc, importer3, moveset3, names3  # noqa: E402
from ttt2char.ttt2.archive import key_of  # noqa: E402


class TheTrial(unittest.TestCase):
    # (Jack-6's body without springs or his intro's bank, Jaycee under a code of her own, Alex whole)
    archives = ttt2.Archives({n: n.encode() for n in ['jac.xml', 'jac.bon', 'se_Chr_jac.nus3bank', 'jul.xml']
                              + [p % c for _, p in try_fighters.FILES for c in ('alx', 'jun')]},
                             ttt2.moveset([[(4, 0x4001, [(23, 1536)], 1, 9, 5), (0, 0, [(0, 0)], 1, 2, 3)], []]))
    rpx = ttt2.rpx([('jac', 18), ('jul', 10), ('alx', 40)])

    def tried(self, game, run):
        out, names = io.StringIO(), []
        text = names3.MoveList.text

        def recorded(name, *args, **kw):
            names.append((name, kw))
            return run(name, *args, **kw)
        self.addCleanup(setattr, names3.MoveList, 'text', text)
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as d, made.made_up() as t3:
            os.chdir(d)
            with mock.patch.dict(moveset3.PAIRS, {made.FID: 10}, clear=True), \
                    mock.patch.object(disc, 'open_copy', return_value=t3), mock.patch.object(importer, 'run', recorded), \
                    mock.patch.object(importer, '_archives', lambda folder: self.archives), \
                    mock.patch.object(importer, '_rpx', lambda folder: self.rpx), \
                    mock.patch.object(try_fighters, 'open_game', return_value=game), contextlib.redirect_stdout(out):
                code = try_fighters.main(['--disc', 'made-up.cue', 'gun_jack', 'julia'])
            left = os.listdir('.')
            os.chdir(HERE)
        self.assertEqual(left, [])                                          # (nothing made stays)
        return code, out.getvalue(), names

    def test_without_the_game(self):
        code, text, names = self.tried(None, None)
        self.assertEqual((code, names), (1, []))
        self.assertIn('record 15: 0 | 1 | 2 | 3', text)
        self.assertIn('fighter %d cell %d: tones' % (made.FID, made.CELL), text)
        self.assertIn('fits 15(0/0/0)', text)
        self.assertNotIn('voices: FAILED', text)
        self.assertNotIn('moves 16: FAILED', text)
        self.assertNotIn('not played 16: FAILED', text)
        self.assertIn('entry 4: 9/8: 0 of 1 inputs', text)
        self.assertIn('list 16: command list: 4 of', text)
        for name in ('One', 'Step in', 'Up', 'Odd', 'hile rising'):            # (his moves' names)
            self.assertNotIn(name, text)

    def test_one_that_fails_does_not_stop_the_next(self):
        def run(name, *args, out=None, log=None, **kw):
            log('made up')
            if name == 'gun_jack':
                raise ValueError('no such thing')
            folder = os.path.join(out, 'x')
            os.makedirs(folder)
            with open(os.path.join(folder, 'a.bin'), 'wb') as f:
                f.write(bytes(3000))
            return folder
        code, text, names = self.tried('game', run)
        self.assertEqual(code, 0)
        self.assertEqual([n for n, _ in names], ['gun_jack', 'julia'])
        self.assertTrue(all(kw['tekken3'] == 'made-up.cue' and not kw['make_shared'] for _, kw in names))
        self.assertIn('FAILED ValueError no such thing', text)
        self.assertIn('MADE julia', text)
        self.assertIn('TRY DONE: 1 of 2 made', text)
        self.assertIn('files: jac 18 -mop -nud -nut -se_Dwi -rm_Dst -rm_Dwi; jul 10', text)
        self.assertIn('connects 18: m0 23(1536) win 1-9 > 0x5', text)
        for part in ('files', 'requirements', 'connects 10'):
            self.assertNotIn(part + ': FAILED', text)

    def test_what_is_missing_is_made_up_for(self):
        got = {}

        def run(name, *args, out=None, log=None, **kw):
            d, archives = importer3.definition(name), importer._archives(None)
            got[name] = (d.DONOR, archives.read_name('%s.bon' % d.DONOR), archives.raw(key_of('se_Chr_jac.nus3bank')),
                         voice.voice_list(self.rpx, d.DONOR), importer3.outfit_files(), archives.has(key_of('jac.mop')))
            os.makedirs(os.path.join(out, name))
            return os.path.join(out, name)

        def broken(*args):
            raise ValueError('no outfits')
        with mock.patch.object(voice, 'voice_list', lambda rpx, donor: donor), \
                mock.patch.object(importer3, 'outfit_files', broken):
            code, text, names = self.tried('game', run)
        self.assertEqual(got['gun_jack'], ('jac', b'jac.bon', b'se_Chr_alx.nus3bank', 'alx', {}, False))
        self.assertEqual(got['julia'][0], 'jul')
        self.assertIn('LEFT OUT outfit_files: ValueError no outfits', text)
        self.assertIn('BUT with files missing: se_Chr_jac.nus3bank; steps left out: outfit_files', text)
        self.assertIn('TRY DONE: 0 of 2 made', text)
        self.assertEqual(self.archives.read_name('se_Chr_jac.nus3bank'), b'se_Chr_jac.nus3bank')     # (put back)


class SeveralAtOnce(unittest.TestCase):
    def test_in_order_until_one_fails(self):
        import ttt2_phone
        asked = []

        def add(name, chosen, game, out, at=1, of=1):
            asked.append((name, chosen, game, out, at, of))
            return 3 if name == 'b' else 0
        with mock.patch.object(ttt2_phone, 'add', add):
            args = ['add', '--disc', 'd.cue', '/x/d.cue', '--game', 'g.wua', '--out', 'o']
            one = ttt2_phone.main(args[:1] + ['a'] + args[1:])
            several = ttt2_phone.main(args[:1] + ['a', 'b', 'c'] + args[1:])
        self.assertEqual((one, several), (0, 3))
        self.assertEqual([(a[0], a[4], a[5]) for a in asked], [('a', 1, 1), ('a', 1, 3), ('b', 2, 3)])
        self.assertTrue(all(a[2:4] == ('g.wua', 'o') for a in asked))


class Looking(unittest.TestCase):
    def test_the_games(self):
        with tempfile.TemporaryDirectory() as d:
            for path, size in (('a.wua', 1), ('Games/b.WUA', 5), ('Android/data/x/c.wua', 9), ('.t/d.wua', 9),
                               ('Tag/content/hdd/data000.ofs', 1)):
                os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
                with open(os.path.join(d, path), 'wb') as f:
                    f.write(bytes(size))
            self.assertEqual([os.path.relpath(p, d) for p in try_fighters.games(d)], ['Games/b.WUA', 'a.wua', 'Tag'])

    def test_not_the_game(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            with open(os.path.join(d, 'a.wua'), 'wb') as f:
                f.write(bytes(500))
            self.addCleanup(sys.modules.pop, '_ttt2game', None)
            self.assertIsNone(try_fighters.open_game(d))
        self.assertIn('not a .wua archive', out.getvalue())
        self.assertIn('No Tekken Tag Tournament 2 found', out.getvalue())


if __name__ == '__main__':
    unittest.main()
