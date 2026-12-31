"""Unit tests of ttt2char.guests (CJ from San Andreas for Android) on made-up data: made-up San Andreas files
(fake_sa.py) and the made-up donor of test_catonix. No game files.

    python3 -m unittest tools/characters/tests/test_guests.py
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
sys.path[:0] = [os.path.join(HERE, '..', '..', *p) for p in (('android',), ('..', 'launcher', 'i18n'))]

import fake_sa  # noqa: E402
import test_catonix  # noqa: E402
from ttt2char import importer as importers, pack  # noqa: E402
from ttt2char.characters import cj as cj_def, definition, game_of  # noqa: E402
from ttt2char.guests import body, cj, clips, importer as guest_importer, picture, sa  # noqa: E402
from ttt2char.ttt2 import motbin  # noqa: E402


def made_up_apk(folder):
    """base.apk with the made-up San Andreas files under assets/."""
    obb = os.path.join(folder, 'fake.obb')
    fake_sa.obb(obb)
    path = os.path.join(folder, 'base.apk')
    with zipfile.ZipFile(obb) as src, zipfile.ZipFile(path, 'w') as z:
        for i in src.infolist():
            z.writestr('assets/' + i.filename, src.read(i))
        z.writestr('classes.dex', b'dex')
    return path


@contextlib.contextmanager
def as_alex():
    """CJ on the made-up donor (Alex, row 51) as test_catonix makes it."""
    with mock.patch.object(cj_def, 'DONOR', 'alx'), mock.patch.object(cj_def, 'DONOR_ROW', 51), \
            test_catonix.made_up_game(), mock.patch.object(guest_importer.importer3, 'templates_of',
                                                          return_value={'skin': test_catonix.made_up.template()['skin']}), \
            mock.patch.object(guest_importer.body, 'springs', return_value=b'springs'), \
            mock.patch.object(guest_importer.art, 'pack_files', return_value={'art/portrait_l.nut': b'p'}):
        yield


class ReadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.apk = made_up_apk(cls.dir.name)
        cls.cj = cj.CJ(cj.Game([cls.apk], log=lambda s: None), log=lambda s: None)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_game_of(self):
        self.assertEqual(game_of(definition('cj')), 'guests')

    def test_model_on_the_donor(self):
        m = self.cj.model()
        self.assertEqual(len([p for p in m.parts if not p.get('thing')]), 4)
        self.assertGreater(m.joints['L_Hand'][0, 3], m.joints['R_Hand'][0, 3])       # (his left at +X)
        fit = body.fit(m, test_catonix.DONOR, log=lambda s: None)
        self.assertIn('gun', fit.things)
        nud, nut = body.convert(fit, {'skin': test_catonix.made_up.template()['skin']}, 'cjs', log=lambda s: None)
        self.assertGreater(len(nud), 1000)

    def test_clip_lands_on_the_hit(self):
        m = self.cj.model()
        fit = body.fit(m, test_catonix.DONOR, log=lambda s: None)
        sk = self.cj.skeleton()
        conv = clips.Converter(sk, fit.skel)
        objs, _ = self.cj.animation('fightb_1')
        LR, t = self.cj.locals(objs, sk, self.cj.convention(sk))
        hit, end = conv.impact(LR, t)
        self.assertEqual(end, 'R_Hand')
        R, t2 = clips.warp(LR, t, hit, 30, 10)
        self.assertEqual(conv.impact(R, t2)[0], 9)

    def test_pictures(self):
        fit = body.fit(self.cj.model(), test_catonix.DONOR, log=lambda s: None)
        p = picture.portrait(fit)
        self.assertEqual(p.shape, (picture.PORTRAIT[1], picture.PORTRAIT[0], 4))
        self.assertGreater(int((p[..., 3] > 0).sum()), 1000)
        self.assertEqual(picture.name_picture('CJ').shape, (234, 667, 4))


class PhoneTest(unittest.TestCase):
    def test_add_from_the_apk(self):
        import ttt2_phone
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as out, as_alex(), \
                mock.patch.object(ttt2_phone, '_open_game'), mock.patch('ttt2char.signals.stop_on_signals'), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            apk = made_up_apk(folder)
            code = ttt2_phone.main(['add', 'cj', '--disc', 'base.apk', apk, '--game', '/game', '--out', out])
            made = sorted(os.listdir(out))
        self.assertEqual(code, 0, said.getvalue())
        self.assertEqual(made, ['cjs'])
        self.assertNotIn('@error', said.getvalue())
        self.assertIn('Jab', said.getvalue())

    def test_no_files(self):
        import ttt2_phone
        with tempfile.TemporaryDirectory() as out, as_alex(), mock.patch.object(ttt2_phone, '_open_game'), \
                mock.patch('ttt2char.signals.stop_on_signals'), contextlib.redirect_stdout(io.StringIO()) as said:
            code = ttt2_phone.main(['add', 'cj', '--game', '/game', '--out', out])
        self.assertEqual(code, 1)
        self.assertIn('@error choose CJ', said.getvalue())


if __name__ == '__main__':
    unittest.main()
