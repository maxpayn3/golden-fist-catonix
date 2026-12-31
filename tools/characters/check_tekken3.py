#!/usr/bin/env python3
"""Reads the structure of the player's own Tekken 3 disc image for the shared converter (ttt2char/tekken3) and prints
sizes, counts and numbers only: no picture, sound, name or other content of the game, and nothing is written. Needs
Python 3 and numpy (Pillow too for the portrait's outline).

    python3 tools/characters/check_tekken3.py ["/path/to/Tekken 3.cue" or a folder] [--only 16 10] [--quick]

Without a path it looks through the phone's storage for the disc image itself.

For every fighter one line; for the fighters asked for in detail (Gun Jack and Julia; Gon beside them, whom the
converter already makes, as the control) everything the converter looks for, and a dry run of its Tekken 3 half on a
made-up skeleton: a part that fails prints where, and the rest goes on.

Written for this project (no third-party code).
"""
import argparse
import collections
import os
import sys
import time
import traceback
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

GON, WANTED = 0x13, (0x10, 0x0A)
FIDS = range(0x14)
OUTLINE_ROWS = 36
STORAGE, LOOK_AT = '/sdcard', 40              # the phone's shared storage; disc images tried there at most


def say(text=''):
    print(text, flush=True)


def counts(c, most=40):
    return ' '.join('%s:%d' % (k, n) for k, n in sorted(c.items())[:most]) or '-'


class Check:
    def __init__(self, t3):
        self.t3 = t3
        self.failed = 0

    def part(self, what, f):
        """Runs one part of the check: its lines, or where it failed (file and line, no value of the game)."""
        t = time.time()
        try:
            lines = f()
        except Exception as error:                                      # noqa: BLE001 (the rest must still run)
            self.failed += 1
            at = ['%s:%d' % (os.path.basename(x.filename), x.lineno) for x in traceback.extract_tb(error.__traceback__)]
            say('  %s: FAILED %s %s at %s' % (what, type(error).__name__, str(error)[:160], ' < '.join(at[::-1][:4])))
            return None
        out = lines if isinstance(lines, tuple) else (lines, None)
        for line in out[0] if isinstance(out[0], list) else [out[0]]:
            say('  %s: %s' % (what, line))
        if time.time() - t > 3:
            say('  (%s took %.0f s)' % (what, time.time() - t))
        return out[1]

    # ---------------------------------------------------------------------------------------- every fighter
    def fighter_line(self, fid):
        from ttt2char.tekken3 import bns, moves3, roster3
        t3 = self.t3
        cells = roster3.cells_of(t3, fid)
        data = t3.bns(bns.MOVESET_COPIES + fid)
        d = moves3.DFile(data)
        attacks = sum(1 for m in d.moves if m.first_active)
        voice = '-'
        if cells:
            f = roster3.fighter_moves(t3, fid, cells[0][0])
            fits = roster3.voice_fits(t3, f, cells[0][1][0])
            voice = ' '.join('%d(%d/%d/%d)' % (v.record, v.missing, v.past, v.unused) for v in fits[:3])
        return 'file says %d, %d KB, %d moves (%d attacks), cells %s, voice records %s' % (
            d.fid, len(data) // 1024, len(d.moves), attacks,
            '; '.join('%d: %s' % (c, ' '.join(map(str, s))) for c, s in cells) or 'none', voice)

    # ---------------------------------------------------------------------------------------- one in detail
    def spec(self, fid, nth=0):
        from ttt2char.characters import definition
        from ttt2char.tekken3 import roster3
        if fid == GON:
            return definition('gon')
        d = types.SimpleNamespace(NAME='fighter %d' % fid, CODE='t%02d' % fid, TEKKEN3={'fid': fid, 'nth': nth},
                                  OUTFITS=('a', 'b'), MOVESET={'fid': fid}, DONOR='-', DONOR_ROW=0)
        return roster3.resolved(d, self.t3, log=lambda s: None)

    def detail(self, fid):
        d = self.part('found', lambda: self._found(fid))
        if d is None:
            return
        fighter = self.part('files', lambda: self._files(d))
        self.part('portrait', lambda: self._portrait(d))
        f = self.part('moves', lambda: self._moves(d, fighter))
        if f is None:
            return
        self.part('command list', lambda: self._commands(d, f))
        if fighter is None:
            return
        self.part('stance', lambda: self._stance(f, fighter))
        self.part('hit points', lambda: self._points(d, fighter))
        made = self.part('skeleton', lambda: self._skeleton(fighter))
        if made is not None:
            self.part('face', lambda: self._face(fighter, made))
            self.part('clips', lambda: self._clips(f, fighter, made))
            self.part('body', lambda: self._body(fighter, made))

    def _found(self, fid):
        d = self.spec(fid)
        s = d.TEKKEN3
        return 'cell %d, slots %s, voice record %d' % (s['cell'], s['slots'], s['voice_record']), d

    def _files(self, d):
        from ttt2char.tekken3 import importer3, skeleton3
        fighter = importer3.Fighter(self.t3, d)
        out = []
        for k, m in enumerate(fighter.models):
            shapes = {p.record: p.shapes() for p in m.parts if p.present and p.shapes() > 1}
            on = {r: s for _, r, s in m.draw_order()}
            out.append('costume %d: scale %d%%, %d records (%d with a mesh), slots %s; more than one shape: %s' % (
                k + 1, m.scale_percent, len(m.parts), sum(1 for p in m.parts if p.present),
                ' '.join('%d' % s for s in m.slots()),
                ' '.join('%d(slot %s):%d' % (r, on.get(r), n) for r, n in sorted(shapes.items())) or '-'))
            out.append('costume %d: moved by the game itself: %s; tail %s' % (
                k + 1, ' '.join('%d on %s' % (s, m.joints[s].parent) for s in skeleton3.procedural_slots(m)) or '-',
                skeleton3.tail_slots(m) or 'none'))
            out.append('costume %d: joint offsets (mm) %s' % (k + 1, '; '.join(
                '%d %s' % (s, ' '.join('%.0f' % v for v in m.joints[s].offset)) for s in m.slots())))
        a = fighter.animations
        out.append('%d animations of its own, %d shared' % (len(a.own), len(a.common)))
        return out, fighter

    def _portrait(self, d):
        import numpy as np
        from ttt2char.tekken3 import pictures3
        img = pictures3.Pictures(self.t3, d.TEKKEN3['cell'], d.TEKKEN3['slots'][0]).picture('portrait')
        h, w = img.shape[:2]
        rows = []
        for k in range(OUTLINE_ROWS):
            y = min(h - 1, (2 * k + 1) * h // (2 * OUTLINE_ROWS))
            xs = np.nonzero(img[y, :, 3] > 127)[0]
            rows.append('%d:%s' % (y, '%d-%d' % (xs[0], xs[-1]) if len(xs) else '-'))
        return ['%d x %d; the outline (row: first-last)' % (w, h)] + [
            ' '.join(rows[k:k + 9]) for k in range(0, len(rows), 9)]

    def _moves(self, d, fighter):
        from ttt2char.tekken3 import exe as X, moveset3, roster3
        f = roster3.fighter_moves(self.t3, d.TEKKEN3['fid'], d.TEKKEN3['cell'],
                                  fighter.animations if fighter else None)
        c = {k: collections.Counter() for k in ('kind', 'req', 'prop', 'sound', 'sequence', 'hurt', 'end', 'anim')}
        for ref in f.refs():
            m = f.move(ref)
            c['kind'][m.hit_type] += 1
            c['hurt'][m.hurt_mode] += 1
            for row in f.rows(ref):
                r = row.record
                if r.req not in moveset3.REQUIREMENT_RULES:
                    c['req'][r.req] += 1
                if X.END < r.cmd < X.GROUP_CALL and r.cmd not in (X.DASH, X.BACK_DASH) and \
                        moveset3.sequence(f, r.cmd) is None:
                    c['sequence']['0x%X' % r.cmd] += 1
                if f.target(r.move) is None:
                    c['end']['rows to no move'] += 1
            for _, kind, _ in f.props(ref):
                c['prop'][kind] += 1
            for v in f.sounds(ref):
                c['sound'][v >> 12] += 1
            if fighter is not None:
                try:
                    f.anim_ref(ref)
                except ValueError:
                    c['anim']['no animation'] += 1
        reached = moveset3.t3_commands(f)
        return ['hit types %s' % counts(c['kind']), 'requirements with no rule %s' % counts(c['req']),
                'property types %s' % counts(c['prop']), 'sound types %s' % counts(c['sound']),
                'push modes %s' % counts(c['hurt']), 'inputs not read %s; %s; %s' % (
                    counts(c['sequence']), counts(c['end']), counts(c['anim'])),
                'throw attempts %d, moves with an input %d, rows left out %s' % (
                    sum(1 for r in f.refs() if f.move(r).throw_attempt), len(reached), counts(f.counts))], f

    def _commands(self, d, f):
        from ttt2char.tekken3 import commands3, names3
        lines = []
        names = names3.read(self.t3, d.TEKKEN3['slots'][0], lines.append)
        found = commands3.commands(f, names, lines.append)
        states, why = collections.Counter(), []
        for e in names.entries:
            text = names.state(e)
            state = commands3.state_of(text)
            states[{None: 'stance', '': 'unknown'}.get(state, state)] += 1
            got = commands3.found(f, e, text)
            if isinstance(got, str):
                why.append('%d %s%s' % (e.index, {'a state before the inputs not known': 'state', 'inputs not read':
                                                  'inputs'}.get(got, 'move'),
                                        ' [%s]' % names3.notation(e.inputs[0]) if e.inputs and e.inputs[0] else ''))
        lines.append('states %s' % counts(states))
        lines.append('left out (entry, why, its input): %s' % ('; '.join(why) or 'none'))
        lines.append('shown: %s' % ' '.join('%d>%s%s' % (x[1], x[0], '*' if len(x) > 2 else '') for x in found))
        return lines

    def _stance(self, f, fighter):
        import numpy as np
        from ttt2char.tekken3 import moveset3
        ref = f.anim_ref(f.target(moveset3.STANCE))
        clip, model = fighter.animations[ref], fighter.models[0]
        pose = clip.local(0, fighter.ac)
        local = dict(pose.local)
        local.update(model.rest_rotations())
        sp = model.scale_percent / 100.0
        world = model.fk(local, root=(np.eye(3), np.asarray(pose.root, np.float64) * sp))
        corners = np.concatenate([np.asarray(p.pos) for p in model.build(world)])
        lo, hi = corners.min(0), corners.max(0)
        return ['clip %s, %d frames; the model %.0f x %.0f x %.0f mm in it, y from %.0f to %.0f, hips %.0f' % (
            ref, clip.frames, *(hi - lo), lo[1], hi[1], world[0][1][1])]

    def _points(self, d, fighter):
        from ttt2char.tekken3 import importer3
        lines = []
        importer3.own_points(self.t3, fighter, d, lines.append)
        return lines or ['none past the joints']

    def _skeleton(self, fighter):
        from ttt2char.tekken3 import skeleton3
        donor = made_up('donor_skeleton')
        skel, tp = skeleton3.build(fighter.models[0], donor)
        return '%d bones, scale %.4f on the made-up donor' % (len(skel['names']), skel['scale']), (skel, tp)

    def _face(self, fighter, made):
        from ttt2char.tekken3 import face3
        skel, tp = made
        m = fighter.models[0]
        heads = face3.head_parts(m)
        shapes = face3.head_shapes(m, tp)
        moved = sum(1 for v in shapes.values() if (abs(v - v[:1]) > 0.5).any())
        return 'head parts with shapes %s, %d corners, %d move between the shapes' % (heads, len(shapes), moved)

    def _clips(self, f, fighter, made):
        import numpy as np
        from ttt2char.tekken3 import motion3
        skel, tp = made
        conv = motion3.Converter(fighter.models[0], fighter.animations, fighter.ac, skel, tp)
        refs = [r for r in fighter.animations.refs() if not r.common]
        step = max(1, len(refs) // 40)
        bad = collections.Counter()
        frames = 0
        for r in refs[::step]:
            try:
                v = conv.values(r)
                frames += len(v)
                if not np.isfinite(v).all():
                    bad['not finite'] += 1
            except Exception as error:                                  # noqa: BLE001
                bad['%s %s' % (type(error).__name__, r)] += 1
        return '%d of %d converted (%d frames): %s' % (len(refs[::step]), len(refs), frames, counts(bad) if bad else 'all fine')

    def _body(self, fighter, made):
        from ttt2char.tekken3 import body3, face3
        skel, tp = made
        out = []
        for k, m in enumerate(fighter.models):
            polys = body3.bind_polys(m, tp)
            by = collections.Counter(p.slot for p in polys)
            pages = {(p.tpage, p.clut) for p in polys}
            out.append('costume %d: %d polygons, %d texture pages; per slot %s' % (k + 1, len(polys), len(pages),
                                                                                  counts(by)))
        rig = face3.tekken3_rig(fighter.models, tp, skel, palettes=[face3.closed_eye_palette(v) for v in fighter.vrams],
                                log=lambda s: out.append('face rig: %s' % s.strip()))
        for k, (m, vram) in enumerate(zip(fighter.models, fighter.vrams)):
            _, _, info = body3.convert(m, vram, skel, tp, made_up('template'), code='chk', first=1,
                                              log=lambda s: out.append(s.strip()), face_weights=rig.weights[k],
                                              face_layer=getattr(rig, 'layers', [None] * (k + 1))[k])
            out.append('costume %d made: %s' % (k + 1, info))
        return out


def made_up(what):
    """The tests' made-up 'donor_skeleton' or 'template' (materials): no game needed."""
    sys.path.insert(0, os.path.join(HERE, 'tests'))
    import test_tekken3_body
    return getattr(test_tekken3_body, what)()


def images(folder):
    """The disc images under `folder`, the likeliest first: named as Tekken 3, a .cue before the .bin files it names."""
    found = []
    for at, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if not f.startswith('.') and f not in ('data', 'obb')]
        for name in files:
            kind = os.path.splitext(name)[1].lower()
            if kind not in ('.cue', '.bin', '.iso', '.img'):
                continue
            path = os.path.join(at, name)
            try:
                if kind != '.cue' and os.path.getsize(path) < 200 << 20:
                    continue
            except OSError:
                continue
            low = name.lower()
            found.append((not ('tek' in low and '3' in low), kind != '.cue', path))
    return [path for _, _, path in sorted(found)][:LOOK_AT]


def opened(chosen):
    """(the copy opened from the disc image `chosen` or the first one found in that folder, its path), or (None,
    None) once why has been said."""
    from ttt2char import InputError
    from ttt2char.tekken3 import disc
    paths = [chosen]
    if os.path.isdir(chosen):
        paths = images(chosen)
        say('Looking for Tekken 3 in %s: %d disc images' % (chosen, len(paths)))
    why = 'no .cue, .bin or .iso there'
    for at, path in enumerate(paths, 1):
        try:
            return disc.open_copy(path), path
        except InputError as error:
            why = str(error)
            if len(paths) > 1:
                say('  image %d is not it' % at)
    say('Could not read it: %s' % why)
    return None, None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('disc', nargs='?', default=STORAGE,
                   help='the .cue (or .bin, .iso) of your own Tekken 3 (Europe) disc image, or a folder to look in')
    p.add_argument('--only', type=int, nargs='+', help='fighter ids to show in detail (16 and 10 when none is given)')
    p.add_argument('--quick', action='store_true', help='leave out the line of every fighter')
    args = p.parse_args(argv)
    start = time.time()
    t3, _ = opened(args.disc)
    if t3 is None:
        return 1
    try:
        say('TEKKEN 3 CHECK 1: %s' % t3.title())
        c = Check(t3)
        if not args.quick:
            for fid in FIDS:
                c.part('%d' % fid, lambda: c.fighter_line(fid))
        for fid in tuple(args.only or WANTED) + (GON,):
            say('--- %d in detail%s' % (fid, ' (Gon, the control)' if fid == GON else ''))
            c.detail(fid)
        say('CHECK DONE: %d parts failed, %.0f s' % (c.failed, time.time() - start))
    finally:
        t3.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
