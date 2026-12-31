"""The phone's read-only check of a Tekken 3 copy (check_tekken3.py) and the model half of the shared converter for a
man-sized fighter, run whole on a made-up copy (tekken3_disc.py).

    python3 -m unittest tools/characters/tests/test_tekken3_check.py
"""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

import check_tekken3  # noqa: E402
import tekken3_disc as made  # noqa: E402
from ttt2char.tekken3 import disc, importer3, roster3  # noqa: E402


def ran(*args):
    out = io.StringIO()
    with made.made_up() as t3, mock.patch.object(disc, 'open_copy', return_value=t3), contextlib.redirect_stdout(out):
        code = check_tekken3.main(['made-up.cue'] + list(args))
    return code, out.getvalue(), t3


class TheCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.text, cls.t3 = ran('--only', str(made.FID))
        at = cls.text.index('--- %d in detail' % made.FID)
        cls.one = cls.text[at:cls.text.index('--- 19 in detail')]

    def test_every_part_runs(self):
        self.assertEqual(self.code, 0)
        self.assertNotIn('FAILED', self.one)
        for part in ('found', 'files', 'portrait', 'moves', 'command list', 'stance', 'hit points', 'skeleton', 'face',
                     'clips', 'body'):
            self.assertIn('\n  %s: ' % part, self.one)
        self.assertTrue(self.t3.closed)

    def test_a_failed_part_does_not_stop_it(self):
        self.assertIn('FAILED', self.text)                      # (the made-up copy has no other fighter)
        self.assertIn('CHECK DONE', self.text)

    def test_nothing_of_the_game_is_printed(self):
        for name in ('One', 'Step in', 'Up', 'Odd'):                         # (his moves' names)
            self.assertNotIn(name, self.text)
        self.assertNotIn('hile rising', self.text)

    def test_what_it_finds(self):
        self.assertIn('cell %d, slots %s, voice record %d' % (made.CELL, made.SLOTS, made.CELL), self.one)
        self.assertIn('4 of his list\'s 5 entries found', self.one)
        self.assertIn('TTT2 hit location 70', self.one)


class Looking(unittest.TestCase):
    def test_a_folder(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'a', '.hidden'))
            for name, size in (('other.cue', 1), ('a/Tekken 3.cue', 1), ('a/small.bin', 10), ('a/.hidden/x.cue', 1),
                               ('a/readme.txt', 1)):
                with open(os.path.join(d, name), 'wb') as f:
                    f.write(bytes(size))
            self.assertEqual(check_tekken3.images(d), [os.path.join(d, 'a', 'Tekken 3.cue'),
                                                       os.path.join(d, 'other.cue')])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):                               # (none of them is Tekken 3)
                self.assertEqual(check_tekken3.main([d]), 1)
            self.assertIn('Could not read it', out.getvalue())


class TheModelHalf(unittest.TestCase):
    def test_renders_in_his_stance(self):
        with made.made_up() as t3:
            d = types.SimpleNamespace(NAME='x', CODE='xyz', TEKKEN3={'fid': made.FID}, OUTFITS=('a', 'b'),
                                      MOVESET={'fid': made.FID}, DONOR_ROW=1)
            d = roster3.resolved(d, t3)
            fighter = importer3.Fighter(t3, d)
            key = importer3.render_animation(t3, d, fighter.animations)
            self.assertEqual(key, 'o000')
            lines = []
            out = importer3.costume_renders(fighter, log=lines.append, animation=key)
            self.assertEqual(sorted(out), ['costume1', 'costume2'])
            self.assertEqual(lines, [])
            self.assertTrue(all((img[..., 3] > 0).any() for img in out.values()))


if __name__ == '__main__':
    unittest.main()
