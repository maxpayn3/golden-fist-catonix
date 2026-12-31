"""Unit tests of ttt2char.own (CATONIX the cat as an added fighter) on made-up data: the made-up donor skeleton of
test_tekken3_body, a made-up donor moveset with a handful of moves and its motion pack. No game files.

    python3 -m unittest tools/characters/tests/test_catonix.py
"""
import contextlib
import io
import os
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
sys.path[:0] = [os.path.join(HERE, '..', '..', *p) for p in (('android',), ('..', 'launcher', 'i18n'))]

from ttt2char.convert import idmaps as M, movelist, retarget, tagsystem, weapons  # noqa: E402
from ttt2char.movesets import TABLE_ORDER, TTT2  # noqa: E402
from ttt2char import importer as importers, pack, shared, source  # noqa: E402
from ttt2char.characters import definition, game_of  # noqa: E402
from ttt2char.own import body, importer, meows, moves, poses  # noqa: E402
from ttt2char.tekken3 import skeleton3  # noqa: E402
from ttt2char.ttt2 import animation, bone, motbin, motion, nud, nus3bank, nut  # noqa: E402
import test_itemdb  # noqa: E402
import test_tekken3_body as made_up  # noqa: E402
from test_tekken8_import_moveset import nus3  # noqa: E402

END, NONE = M.END_REQ['ttt2'], 0xFFFF
NEUTRAL, PRESS = 0x20, 0x40000000
DONOR = made_up.donor_skeleton()
FIT = body.fit(DONOR, log=lambda s: None)
D = types.SimpleNamespace(CODE='cat', NAME='CATONIX', SHORT_NAME='CATONIX', MOVESET={'name': '[CATONIX]'})


def clip(frames, way=0.0, height=900.0):
    """A TTT2 body clip standing still that travels `way` mm along Z."""
    v = np.zeros((frames, 23, 3))
    v[:, 0, 2] = np.linspace(0, way, frames)
    v[:, 1, 1] = height
    v[:, 2, 0] = -np.pi / 2
    return retarget.encode(v)


NAMES = ['Al_start', 'Al_stand', 'Al_crouch', 'Al_jab', 'Al_smash', 'sDw_far', 'Al_sWALKF_00', 'Al_wnm_1', 'Al_wnm_2',
         'Al_step', 'Al_srm_1']
START, STAND, CROUCH, JAB, SMASH, FALL, WALK, WIN1, WIN2, STEP, INTRO = range(11)


def donor():
    """(motbin bytes, motion pack bytes, the shared motions' bytes) of a made-up donor."""
    T = {t: [] for t in TABLE_ORDER}
    names, offs = bytearray(b'[ALEX]\0'), []

    def row(table, **kw):
        base = {n: (bytes(int(f[:-1])) if 's' in f else 0) for n, _, f, _ in TTT2[table][1]}
        for n, _, _, link in TTT2[table][1]:
            if link in ('hit_conditions', 'voiceclips', 'extra_move_properties', 'move_begin_props', 'move_end_props'):
                base[n] = None
        T[table].append(dict(base, **kw))
        return len(T[table]) - 1

    def req(*rows):
        at = len(T['requirements'])
        for c, p in rows + ((END, 0),):
            row('requirements', condition=c, param=p)
        return at
    for n in NAMES:
        offs.append(len(names))
        names += n.encode() + b'\0'
    row('cancel_extras', value=128)
    far = row('pushbacks', duration=20, displacement=50, loops=2, extradata=0)
    near = row('pushbacks', duration=5, displacement=10, loops=0, extradata=0)
    for v in (30, 0x10000 - 10):
        row('pushback_extras', value=v)
    knock = row('reactions', pb_front=far, default=FALL, standing=FALL)
    flinch = row('reactions', pb_front=near, default=0x8001, standing=0x8001)
    hits = {JAB: row('hit_conditions', req=req((0, 0)), damage=10, reactions=flinch)}
    row('hit_conditions', req=req(), damage=0, reactions=flinch)
    hits[STEP] = hits[JAB]
    hits[SMASH] = row('hit_conditions', req=req((tagsystem.AIR, 0)), damage=20, reactions=flinch)
    row('hit_conditions', req=req(), damage=25, reactions=knock)

    def cancels(rows, end, to=0x8001):
        at = len(T['cancels'])
        for d, b, t in rows:
            row('cancels', direction=d, button=b, req=req((0, 0)), extradata=0, win_start=1, win_end=0x7FFF, start_frame=1,
                move_id=t)
        row('cancels', direction=M.LIST_END, req=req((0, 0)), extradata=0, win_start=end, win_end=end, start_frame=end, move_id=to)
        return at
    lists = {START: ([(0, 0, INTRO), (0, 0, WIN1)], 1), JAB: ([], 30), SMASH: ([], 50), FALL: ([], 40), WALK: ([(NEUTRAL, PRESS | 3, SMASH)], 0),
             STAND: ([(NEUTRAL, PRESS | 1, JAB), (NEUTRAL, PRESS | 3, SMASH), (0x40, 0, WALK), (0x10, PRESS | 1, STEP)], 0),
             CROUCH: ([], 0), WIN1: ([(0, 0, WIN2)], 60, WIN2), WIN2: ([], 40), STEP: ([], 20), INTRO: ([], 30)}
    anims = {START: 0x4000, STAND: 0x4000, CROUCH: 0x4000, JAB: 0x4001, SMASH: 0x4002, FALL: 0x4003, WALK: 0x8000, WIN1: 0x4004, WIN2: 0x4005,
             STEP: 0x4003, INTRO: 0x4004}
    summon = row('extra_move_properties', frame=5, id=0x1234, value=7)
    row('extra_move_properties', frame=0, id=0, value=0)
    for i in range(len(NAMES)):
        attack = i in hits
        row('moves', name=offs[i], anim_name=offs[i], anim=anims[i], cancel=cancels(*lists[i]), transition=0x8001 if i != WIN1 else WIN2,
            hit_condition=hits.get(i, 1), first_active=10 if attack else 0, last_active=12 if attack else 0,
            hitlevel=0x7 if i == SMASH else 0x2 if attack else 0, hitbox=bytes([9, 8, 0, 0]) if i == JAB else bytes([16, 0, 0, 0]) if attack else bytes(4),
            extraprops=summon if i in (STAND, WIN1) else None)
    header = bytearray(motbin.BASE)
    header[4:8] = b'COM\0'
    aliases = [START, STAND, CROUCH] + [STAND] * 53
    struct.pack_into('>56H', header, 0x18, *aliases)
    struct.pack_into('>56H', header, 0x88, *aliases)
    empty = b'MOTA\0\1' + struct.pack('>HIII', 0, 0x14, 0, 0)
    clips = [clip(30), clip(30, 100.0), clip(50, 400.0), clip(40, -1500.0), clip(60), clip(40)]
    pack = motion.build_pack([motion.extend_mota(empty, clips)] + [bytes(16)] * 5)
    return motbin.build(header, bytes(names), T, empty, [0] + [None] * 12), pack, motion.extend_mota(empty, [clip(20, 300.0)])


class BodyTest(unittest.TestCase):
    def test_joints_where_his_are(self):
        W, ix = bone.world_matrices(FIT.skel), skeleton3.names(FIT.skel)
        for joint in ('R_Arm', 'R_ForeArm', 'R_Hand', 'L_Leg', 'L_Foot', 'Spine2', 'Hip'):
            np.testing.assert_allclose(W[ix[body.BONE[joint]]][:3, 3], FIT.frames[joint][:3, 3], atol=.05)
        self.assertAlmostEqual(float(FIT.pos[:, 1].min()), 0, places=3)
        self.assertLess(FIT.scale, .5)

    def test_skeleton_file(self):
        again = bone.read(bone.write(FIT.skel))
        self.assertEqual(again['names'], FIT.skel['names'])
        n = len(DONOR['names'])
        self.assertEqual(again['names'][:n], DONOR['names'])
        self.assertEqual(again['parent'][:n], DONOR['parent'])
        np.testing.assert_allclose(again['t'], FIT.skel['t'])

    def test_things(self):
        found = {summon: (k, points) for k, _, points, summon in weapons.of_skeleton(FIT.skel, body.definitions()) if summon}
        self.assertEqual(set(found), {body.FISH, body.MILK, body.LIDS})
        self.assertEqual([slot for _, slot in found[body.FISH][1]], [0])
        self.assertTrue(all(k >= 20 for k, _ in found.values()))                     # (no clip channel poses them)

    def test_weights(self):
        np.testing.assert_allclose(FIT.weights.sum(1), 1)
        self.assertLess(FIT.bones.max(), len(FIT.skel['names']))

    def test_model(self):
        slot = dict(fmt=0, mean=np.array([128, 128, 128, 255]), texture=None)
        templates = {'skin': made_up.template() if not hasattr(made_up.template(), 'keys') else made_up.template()['skin']}
        for costume in (0, 1):
            mesh, textures = body.convert(FIT, templates, costume, first=0x1000 * (costume + 1), log=lambda s: None)
            m, t = nud.read(mesh), nut.read(textures)
            polys = m['meshes'][0]['polys']
            self.assertEqual(len(polys), 7)
            self.assertTrue(all(p['materials'][0]['cull'] == body.CULL_BACK for p in polys))
            ids = {x['gidx'] for x in t['textures']}
            self.assertTrue(all(x['id'] in ids for p in polys for x in p['materials'][0]['textures']))
            # the black line: the same triangles, turned over, outside him
            a, b = (nud.strip_to_tris(p['indices']) for p in polys[:2])
            self.assertEqual(len(a), len(b))
            self.assertGreater(np.linalg.norm(polys[1]['verts']['pos'] - polys[0]['verts']['pos'], axis=1).min(), 10)
        del slot

    def test_floor_balls(self):
        """As he stands in the T-pose no ball is under the floor."""
        W = bone.world_matrices(FIT.skel)
        for i, p, r in body.floor_balls(FIT):
            self.assertGreater((W[i] @ np.append(p, 1))[1] - r, -20)


class PoseTest(unittest.TestCase):
    def test_clips(self):
        made = poses.clips(FIT)
        sk = retarget.ttt2_skeleton(FIT.skel)
        for name, (_, frames) in poses.CLIPS.items():
            a = animation.decode(made[name])
            self.assertEqual((a['frames'], a['values'].shape[1]), (frames, 23))
            _, P = retarget.pose(sk, a['values'])
            self.assertGreater(P[:, sk.index['ATAMA_jnt'], 1].min(), 300)
            self.assertLess(np.abs(np.diff(P[:, :22], axis=0)).max(), 230, name)   # (no jump from a frame to the next)

    def test_planted_feet(self):
        """The slap's back foot and front foot stay where the key poses put them."""
        sk = retarget.ttt2_skeleton(FIT.skel)
        a = animation.decode(poses.clips(FIT)['milk'])
        _, P = retarget.pose(sk, a['values'])
        foot = P[40:78, sk.index['ASHI_L_jnt']]
        self.assertLess(np.ptp(foot, axis=0).max(), 8)

    def test_from_stance(self):
        rig = poses.Rig(FIT)
        v = rig.values(*poses.CLIPS['slap'])
        first = animation.decode_frame(clip(5), 0)
        out = poses.from_stance(v, first, animation.COMPRESSED)
        np.testing.assert_allclose(animation.local_rotation(out[0, 3:6]), animation.local_rotation(first[3:6]), atol=1e-5)
        np.testing.assert_allclose(out[0, 1], first[1], atol=1e-4)
        np.testing.assert_allclose(animation.local_rotation(out[10, 7:]), animation.local_rotation(v[10, 7:]), atol=1e-6)

    def test_nap_fits_any_length(self):
        for n in (20, 60, 150, 400):
            keys, eyes = poses.nap(n)
            at = [k[0] for k in keys]
            self.assertEqual(at, sorted(set(at)))
            self.assertLess(eyes, n)
            self.assertGreaterEqual(at[-1], n - 1)
        self.assertEqual(poses.nap(40, asleep=True)[1], 0)


class MovesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.donor, cls.pack, cls.common = donor()
        cls.cat = moves.Cat(cls.donor, cls.pack, cls.common, 65, D, FIT, .95, log=lambda s: None)
        cls.moves, cls.motions = cls.cat.build()
        cls.m = motbin.read(cls.moves)
        cls.T = cls.m.tables

    def body_clips(self):
        o, s = motion.pack_items(self.motions)[0]
        item = self.motions[o:o + s]
        return [item[a:] for a in motion.mota_offsets(item)[1]]

    def props(self, i):
        return [(p['frame'], p['id'], p['value']) for p in tagsystem.props(self.T, self.T['moves'][i]['extraprops'])]

    def test_header(self):
        self.assertEqual(self.m.name(self.m.name_offsets[0]), '[CATONIX]')
        self.assertEqual(struct.unpack_from('>H', self.moves, 0xF8 + 32 * 2 + 4)[0], 65)

    def test_slap(self):
        x = self.T['moves'][self.cat.own['slap']]
        self.assertEqual(self.m.move_name(self.cat.own['slap']), moves.SLAP)
        self.assertEqual((x['first_active'], x['last_active']), poses.SLAP_HIT)
        self.assertEqual(x['hitbox'], bytes([70, 9, 0, 0]))
        self.assertEqual(x['hitlevel'], 7)
        hits = tagsystem.hits(self.T, x['hit_condition'])
        self.assertEqual([h['damage'] for h in hits], [moves.SLAP_DAMAGE] * 2)
        react = self.T['reactions'][hits[-1]['reactions']]
        self.assertEqual(react['default'], FALL)
        self.assertEqual(moves.knock(self.T, react['pb_front']), 1.5 * (20 * 50 + 20))
        self.assertIn((moves.START, 0x822E, body.FISH), self.props(self.cat.own['slap']))
        end = tagsystem.cancels(self.T, x['cancel'])
        self.assertEqual([(r['direction'], r['win_start'], r['move_id']) for r in end], [(M.LIST_END, poses.SLAP_FRAMES, 0x8001)])
        self.assertEqual(animation.header(self.body_clips()[x['anim'] & 0x3FFF])['frames'], poses.SLAP_FRAMES)

    def test_milk_hits_nothing(self):
        x = self.T['moves'][self.cat.own['milk']]
        self.assertEqual((x['first_active'], x['last_active'], x['hitlevel'], x['hitbox']), (0, 0, 0, bytes(4)))

    def test_inputs(self):
        def first(i, button):
            return next(r['move_id'] for r in tagsystem.cancels(self.T, self.T['moves'][i]['cancel'])
                        if r['button'] == PRESS | button and r['direction'] in (0, NEUTRAL))
        for i in (STAND, WALK):
            self.assertEqual(first(i, 3), self.cat.own['slap'])
            self.assertEqual(first(i, 12), self.cat.own['milk'])
        self.assertEqual(first(STAND, 1), JAB)

    def test_naps(self):
        a, b = self.T['moves'][WIN1], self.T['moves'][WIN2]
        clips = self.body_clips()
        self.assertEqual([animation.header(clips[x['anim'] & 0x3FFF])['frames'] for x in (a, b)], [60, 40])
        lids = [(f, v) for f, i, v in self.props(WIN1) if i == 0x822E]
        self.assertEqual(lids[0][1], body.LIDS)
        self.assertTrue(0 < lids[0][0] < 60)
        self.assertIn((5, 0x1234, 7), self.props(WIN1))                              # (the donor's own rows stay)
        self.assertEqual([p for p in self.props(WIN2) if p[1] == 0x822E], [(moves.START, 0x822E, body.LIDS)])
        self.assertEqual(self.T['moves'][INTRO]['anim'], 0x4004)                      # (an intro is no win pose)

    def test_things_put_away(self):
        for i in (STAND, CROUCH):
            self.assertIn((moves.START, 0x822F, 16), self.props(i))
        self.assertIn((5, 0x1234, 7), self.props(STAND))

    def test_reach(self):
        self.assertEqual(self.T['moves'][JAB]['hitbox'], bytes([70, 8, 0, 0]))
        self.assertEqual(self.T['moves'][STEP]['hitbox'], bytes([72, 16, 0, 0]))

    def test_travel(self):
        clips, k = self.body_clips(), .95 / FIT.scale

        def way(aid):
            return animation.decode(clips[aid & 0x3FFF])['values'][-1, 0, 2]
        self.assertAlmostEqual(way(self.T['moves'][JAB]['anim']), 100 * k, delta=.5)
        self.assertAlmostEqual(way(self.T['moves'][WALK]['anim']), 300 * k, delta=.5)   # (a shared clip, copied)
        self.assertEqual(self.T['moves'][FALL]['anim'], 0x4003)                         # (an opponent's: as it was)
        self.assertAlmostEqual(way(0x4003), -1500, delta=.5)
        self.assertNotEqual(self.T['moves'][STEP]['anim'], 0x4003)                      # (the same clip, his: a copy)
        self.assertAlmostEqual(way(self.T['moves'][STEP]['anim']), -1500 * k, delta=2)

    def test_farther_raw(self):
        a = animation.decode(clip(4, 90.0))
        raw = animation.encode_raw(a['descriptors'], animation.to_raw(a['descriptors'], a['values']))
        self.assertTrue(moves.travels(raw))
        self.assertAlmostEqual(animation.decode(moves.farther(raw, 2.0))['values'][-1, 0, 2], 180, delta=.1)
        self.assertFalse(moves.travels(clip(4)))

    def test_command_list(self):
        donors = movelist.write([dict(strings=['x', 'Old smash', 'x', '', chr(0xE014 + 3)] + [''] * 7, demo=0xFFFF, count=0, kind=0, demo_kind=0,
                                      icons=(0, 0)),
                                 dict(strings=['x', 'Jab', 'x', '', chr(0xE014 + 1)] + [''] * 7, demo=0, count=1, kind=0, demo_kind=1,
                                      icons=(0, 0x200))], [([0] * 7, 2, 0)], [bytes([1, 2, 3, 4]), bytes([5, 6, 7, 8])])
        made = self.cat.command_list(self.moves, donors)
        entries, demos, inputs = moves.parts_of(made)
        names = [x['strings'][1] for x in entries]
        self.assertEqual(names[1:], ['Fish Slap', 'Milk Break', 'Jab'])
        self.assertEqual(entries[1]['strings'][4], chr(0xE014 + 3))
        self.assertEqual(entries[-1]['icons'], (0, 0x200))
        self.assertEqual(inputs[demos[entries[-1]['demo']][2]:], [bytes([1, 2, 3, 4]), bytes([5, 6, 7, 8])])


class Archives:
    """The made-up donor's files, as the player's game would give them."""

    def __init__(self):
        moveset, motions, common = donor()
        self.files = {'alx.bon': bone.write(DONOR), 'alx.xml': test_itemdb.donor(), 'alx.mop': b'mop', importer.tiger.SPRING_TEMPLATE[0] + '.mop': b'mop'}
        for which, tones in (('se_Chr', [('alx_atck_s_01', b'A' * 16, None), ('alx_dmg_s_01', b'B' * 16, None), ('alx_growl', b'G' * 16, None)]),
                             ('se_Dwi', [('alx_win_01', b'W' * 16, None)]), ('rm_Dst', [('alx_s', b'S' * 16, None)]),
                             ('rm_Dwi', [('alx_w', b'W' * 16, None), ('alx_w2', b'X' * 16, None)])):
            self.files['%s_alx.nus3bank' % which] = nus3(tones)
        self.entries = {('data006', 51): moveset, ('data005', 51): motions, ('data004', 0): common}
        self.keys = {importer.key_of(n): n for n in self.files}

    def has(self, key):
        return key in self.keys

    def read_name(self, name):
        return self.files[name]

    def read(self, key):
        return self.files[self.keys[key]]

    def raw(self, key):
        return self.files[self.keys[key]]

    def entry(self, archive, index):
        return self.entries[archive, index]


@contextlib.contextmanager
def made_up_game():
    """The importer reading the made-up game; what takes the title's own programs and pictures made up too."""
    preview = body.convert(FIT, {'skin': made_up.template()['skin']}, log=lambda s: None)[1]
    with mock.patch.object(importers, '_archives', return_value=Archives()), mock.patch.object(importers, '_rpx', return_value=None), \
            mock.patch.object(importers, 'ttt2_folder', side_effect=lambda p: p), \
            mock.patch.object(importer.importer3, 'templates_of', return_value={'skin': made_up.template()['skin']}), \
            mock.patch.object(importer.body, 'springs', return_value=b'springs'), \
            mock.patch.object(importer.art, 'pack_files', return_value={'art/portrait_l.nut': b'p'}), \
            mock.patch.object(importer.importer3.art, 'costume_previews', return_value=preview), \
            mock.patch.object(importer.voice, 'voice_list', return_value=[(importer.voice.KIAI, 0), (importer.voice.DAMAGE, 1)]):
        yield


class PhoneTest(unittest.TestCase):
    """As the app and the trial in a terminal make him: without a disc image."""

    def test_app(self):
        import ttt2_phone
        self.assertFalse(ttt2_phone.needs_disc('catonix'))
        self.assertTrue(ttt2_phone.needs_disc('gon'))
        with tempfile.TemporaryDirectory() as out, made_up_game(), mock.patch.object(ttt2_phone, '_open_game'), \
                mock.patch('ttt2char.signals.stop_on_signals'), contextlib.redirect_stdout(io.StringIO()) as said:
            code = ttt2_phone.main(['add', 'catonix', '--game', '/game', '--out', out])
            self.assertEqual(sorted(os.listdir(out)), ['ctx'])
        self.assertEqual(code, 0, said.getvalue())
        self.assertIn('@step fighter catonix 1 1', said.getvalue())
        self.assertNotIn('@error', said.getvalue())
        self.assertRegex(said.getvalue(), 'fingerprint [0-9a-f]{8}')

    def test_trial(self):
        import try_fighters
        with tempfile.TemporaryDirectory() as home, contextlib.chdir(home), made_up_game(), \
                mock.patch.object(try_fighters, 'open_game', return_value='/game'), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(try_fighters.main(['catonix']), 0)
        self.assertIn('TRY DONE: 1 of 1 made', said.getvalue())
        self.assertNotIn('MISSING', said.getvalue())
        self.assertNotIn('LEFT OUT', said.getvalue())


class ImportTest(unittest.TestCase):
    """The whole import, on the made-up game: no other game, no disc."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.d = definition('catonix')
        cls.said = []
        with made_up_game():
            cls.target = importers.run('catonix', None, None, '/game', out=cls.folder.name, make_shared=False, log=cls.said.append,
                                       progress=lambda *a: None)
        cls.ini = pack.read_ini(os.path.join(cls.target, 'character.ini'))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_no_other_game(self):
        self.assertEqual(game_of(self.d), 'catonix')
        self.assertEqual(source.Sources()(self.d).game, 'catonix')

    def test_files(self):
        have = {os.path.relpath(os.path.join(at, n), self.target) for at, _, names in os.walk(self.target) for n in names}
        for name in ('ctx.nud', 'ctx.nut', 'ctx.bon', 'ctx.mop', 'ctx.xml', 'ctx.moveset', 'ctx.motion', 'ctx.mvl', 'cxa.nud', 'cxb.nud',
                     'cxb.nut', 'se_Chr_ctx.nus3bank', 'rm_Dwi_ctx.nus3bank', 'source/portrait.png', 'art/costumes.nut'):
            self.assertIn(name, have)
        self.assertFalse([s for s in self.said if 'WARNING' in s])

    def test_character_ini(self):
        self.assertEqual((self.ini['code'], self.ini['donor'], self.ini['body'], self.ini['outfits']), ('ctx', 'alx', '0.8 0.6', 'cxa cxb'))
        self.assertEqual((self.ini['strength'], self.ini['armour']), ('3', '0.4'))
        move, first, last, health = self.ini['heal'].split(':')
        self.assertEqual((move, int(first), int(last), int(health)), (moves.MILK,) + poses.MILK_DRINK + (90,))
        with open(os.path.join(self.target, 'ctx.moveset'), 'rb') as f:
            self.assertIn(moves.MILK.encode() + b'\0', f.read())
        self.assertGreater(len(self.ini['floor'].split()), 3)
        summons = {int(w.split(':')[3]) for w in self.ini['weapons'].split() if w.count(':') > 2 and w.split(':')[3]}
        self.assertEqual(summons, {body.FISH, body.MILK, body.LIDS})

    def test_same_every_time(self):
        """Two phones that make him have the same files (online matches compare them)."""
        self.assertEqual([c[2].tobytes() for v in meows.clips().values() for c in v], [c[2].tobytes() for v in meows.clips().values() for c in v])

    def test_meows_in_the_banks(self):
        with open(os.path.join(self.target, 'se_Chr_ctx.nus3bank'), 'rb') as f:
            bank = nus3bank.Bank(f.read())
        self.assertGreater(len(bank.audio[0]), 4000)
        self.assertEqual(len(self.ini['voice_extra'].split()), len(meows.Clips().kiai()) - 1)

    def test_nothing_of_the_donor_is_heard(self):
        """A sound of the donor whose name tells no kind is silent; one clip on two tones is kept once."""
        def bank(which):
            with open(os.path.join(self.target, '%s_ctx.nus3bank' % which), 'rb') as f:
                return nus3bank.Bank(f.read())
        chr_bank = bank('se_Chr')
        names = [chr_bank.name(i) for i in range(len(chr_bank.tones))]
        growl = chr_bank.audio[names.index('alx_growl')]
        self.assertNotIn(b'G' * 16, growl)
        for which in ('se_Chr', 'rm_Dst', 'rm_Dwi'):
            for sound in bank(which).audio:
                self.assertFalse(sound and any(letter * 16 in sound for letter in (b'A', b'B', b'G', b'S', b'W', b'X')))
        wins = bank('rm_Dwi')
        self.assertEqual(wins.source[0], wins.source[1])
        self.assertTrue(any('1 of the donor\'s lines silent' in s for s in self.said), self.said)

    def test_pictures_kept_for_the_shared_files(self):
        kept = shared.PackSource(self.target, self.d)
        np.testing.assert_array_equal(kept.picture('portrait'), importer.Source().picture('portrait'))
        self.assertIn(('name', None), kept.clips(self.d).kinds)


if __name__ == '__main__':
    unittest.main()
