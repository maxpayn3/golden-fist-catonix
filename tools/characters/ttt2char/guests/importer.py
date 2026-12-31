"""(CATONIX) Makes a guest's pack from the player's own copy of his game (the files picked in the app) and the player's
own Tekken Tag Tournament 2: importer.run hands him over here (characters.game_of 'guests'). The steps are the cat's
(own/importer.py):

    reading   his game's files (the definition's GUEST: 'gtasa' -> guests/cj.py, 'gow' -> guests/gow.py)
    place     the pack's place (pack.choose_slot) -> select id, motion row, cell
    model     his body on the donor's skeleton (guests/body.py), his things (a pistol, blades) as still bones
    pictures  his portrait, his costume picture and his name card, made from his model (guests/picture.py)
    voice     none of his own yet: the donor's banks with no lines of his
    moves     the donor's moveset with his own blows on its buttons, on its timings (guests/moves.py)
    pack      pack.write

Only the files the player picked are read; nothing of his game is kept in this project.
Written for this project (no third-party code).
"""
import os
import struct

import numpy as np

from .. import InputError, pack, shared, source as sources
from ..characters import definition
from ..convert import art, effects as fx, itemdb, model as cmodel, tiger, voice, weapons
from ..own import importer as cat
from ..tekken3 import importer3
from ..ttt2 import animation, bone
from ..ttt2.archive import key_of
from . import body, clips, moves, picture

STEPS = [('reading', 'reading', 2), ('model', 'model', 4), ('pictures', 'pictures', 4), ('voice', 'voice', 3),
         ('moves', 'moves', 6), ('outfits', 'outfits', 1), ('writing', 'writing', 1)]


class Silent:
    """No lines of his own: convert/voice.build leaves the donor's tones without a line of his silent."""
    STORED_ONCE = True

    def __init__(self):
        self.kinds = {}

    def kiai(self):
        return []

    def damage(self, sizes):
        return []

    def pick(self, kind, counter):
        from ..convert import voice as v
        return v.Clips.pick(self, kind, counter)


class Source:
    """His pictures (made from his model) and his voice clips, as the importer asks a fighter's game for them."""

    def __init__(self, d, pictures):
        self.game, self.NAME = 'guests', d.NAME
        self._pictures = pictures
        self._clips = Silent()

    def picture(self, key):
        name, box = key if isinstance(key, tuple) else (key, None)
        img = self._pictures[name]
        return img if box is None else img[box[1]:box[3], box[0]:box[2]]

    def clips(self, d, log=None):
        return self._clips

    def of(self, d):
        return self


def open_guest(d, files, log):
    """(his game's reader, the made-up model of him) for definition d from the files picked."""
    if not files:
        raise InputError('choose %s\'s game files first (Fighters > From your other games)' % d.NAME)
    kind = d.GUEST
    if kind == 'gtasa':
        from . import cj, sa
        try:
            g = cj.Game(files, log=log)
            who = cj.CJ(g, log=log)
        except sa.SAError as e:
            raise InputError(str(e))
        return who
    if kind == 'gow':
        from . import gow
        try:
            return gow.Kratos(files, log=log)
        except gow.GowError as e:
            raise InputError(str(e))
    raise InputError('%s comes from a game this app does not read' % d.NAME)


def run(name, game, out=None, log=print, make_shared=True, tekken7=None, tekken8=None, tekken3=None, files=None,
        guest_files=None, progress=None):
    from .. import importer
    d = definition(name)
    game = importer.ttt2_folder(game)
    out = pack.output_folder(out)
    step = importer3._steps(log)
    phases = importer.Phases(progress, STEPS)

    def sub(s):
        log('         ' + s.strip())
    phases('reading')
    step('reading %s\'s game: %d file(s) picked' % (d.NAME, len(guest_files or [])))
    who = open_guest(d, guest_files, sub)
    step('reading Tekken Tag Tournament 2 (%s)' % game)
    archives, rpx = importer._archives(game), importer._rpx(game)
    if not archives.has(key_of(d.DONOR + '.xml')):
        raise InputError('%s has no %s files: is it the Wii U game\'s folder?' % (game, d.DONOR))
    slot = pack.choose_slot(out, d.CODE)
    if slot is None:
        raise InputError('the game has room for %d added fighters and %s holds them already: delete one\'s folder first'
                         % (pack.MAX_FIGHTERS, out))
    pack.target_of(out, d)
    place = pack.place(slot)

    phases('model')
    step('body: %s on %s\'s skeleton (place %d)' % (d.NAME, d.DONOR, slot))
    donor_bon = bone.read(archives.read_name(d.DONOR + '.bon'))
    model = who.model()
    fit = body.fit(model, donor_bon, log=sub)
    bon = bone.write(fit.skel)
    template = archives.read_name(tiger.SPRING_TEMPLATE[0] + '.mop')
    mop = body.springs(archives.read_name(d.DONOR + '.mop'), template, donor_bon, fit, tiger.SPRING_TEMPLATE[1])
    templates = importer3.templates_of(archives, d)
    first = cmodel.GIDX_BASE + cmodel.SLOT_GIDX * slot
    nud, nut = body.convert(fit, templates, d.CODE, first, log=sub)

    phases('pictures')
    step('pictures: his portrait, his costume picture and his name, from his model')
    pictures = {'portrait': picture.portrait(fit), 'costume1': picture.costume(fit), 'name': picture.name_picture(d.NAME)}
    source = Source(d, pictures)
    files_pictures = art.pack_files(source, archives, rpx, d, slot, log=sub)

    phases('voice')
    step('voice: %s\'s sound banks (no lines of his own yet)' % d.DONOR)
    try:
        vlist = voice.voice_list(rpx, d.DONOR)
        donor_banks = {w: archives.raw(key_of('%s_%s.nus3bank' % (w, d.DONOR))) for w in ('se_Chr', 'se_Dwi', 'rm_Dst', 'rm_Dwi')}
    except KeyError as error:
        raise InputError('%s has no %s voice files (%s): is it the Wii U game\'s folder?' % (game, d.DONOR, error))
    clips_ = source.clips(d)
    banks, lines, _, voice_extra, sound_extra, _ = voice.build(clips_, donor_banks, d.CODE, vlist, slot)
    merged, chr_tones = voice.merge(banks.pop('se_Chr_%s.nus3bank' % d.CODE), banks.pop('se_Dwi_%s.nus3bank' % d.CODE))
    banks['se_Chr_%s.nus3bank' % d.CODE] = merged

    phases('moves')
    step('moves: %s\'s, with %s\'s own blows on its buttons (motion row %d)' % (d.DONOR, d.NAME, place['row']))
    sk = who.skeleton()
    conv = clips.Converter(sk, fit.skel)
    guest = moves.Guest(archives.entry('data006', d.DONOR_ROW), archives.entry('data005', d.DONOR_ROW),
                        archives.entry('data004', 0), place['row'], d, fit, float(donor_bon['scale']), conv, log=sub)
    stance = guest.stance_values()
    conj = who.convention(sk)
    titles = []
    for spec in d.GUEST_MOVES:
        objs, where = _first(who, spec['clips'])
        if objs is None:
            sub('no animation for %s (tried %s): the donor\'s stays' % (spec['label'], ', '.join(spec['clips'])))
            continue
        LR, hip_t = who.locals(objs, sk, conj)
        if spec.get('special'):
            thing = spec.get('thing')
            summon = next((t['summon'] for t in model.things if t['name'] == thing), None) if thing else None
            if thing and summon is None:
                thing = None
            frames = spec.get('frames') or len(LR)
            guest.special(spec['special'], LR, hip_t, frames, stance, thing=thing, summon=summon,
                          buttons=spec['buttons'], damage=spec.get('damage'))
            titles.append((spec['special'], spec['label']))
            sub('%s: %s, %d frames' % (spec['label'], where, frames))
        else:
            n = guest.replace(tuple(spec['command']), LR, hip_t, spec['label'], stance)
            sub('%s: %s on %d of the donor\'s moves' % (spec['label'], where, n))
    moveset, motions = guest.build(stance)
    mvl = None
    try:
        mvl = guest.command_list(moveset, cat.donor_commands(archives, d), titles)
    except (ValueError, KeyError, IndexError, struct.error) as error:
        sub('WARNING: the command list could not be made (%s): Practice shows %s\'s' % (error, d.DONOR))

    donor_xml = archives.read_name(d.DONOR + '.xml')
    effect_files, _, _ = fx.copy_files(archives, d.DONOR, itemdb.effect_names(donor_xml), {}, log=sub)
    xml = itemdb.body_only(donor_xml, None)
    effect_files = fx.still_named(effect_files, itemdb.effect_files_named(xml))

    phases('outfits')
    contents = {'.xml': xml, '.nud': nud, '.nut': nut, '.bon': bon, '.mop': mop, '.moveset': moveset, '.motion': motions}
    for more in (banks, files_pictures, shared.source_files(source, d, clips_), effect_files,
                 importer3.outfit_files(source, archives, rpx, d, slot, [(nud, nut)], bon, mop, xml, log=sub)):
        contents.update(more)
    if mvl is not None:
        contents['.mvl'] = mvl
    phases('writing')
    target = pack.write(out, d, contents, slot, chr_tones=chr_tones, voice_extra=voice_extra, sound_extra=sound_extra,
                        weapons=weapons.of_skeleton(fit.skel, body.definitions(model.things)), outfits=list(d.OUTFITS),
                        subtitle_languages=sources.SUBTITLE_LANGUAGES)
    step('wrote %s' % target)
    if make_shared:
        importer._shared(sources.Sources(tekken7, tekken8, files, opened=[source], tekken3=tekken3), archives, rpx, out,
                         log, step)
    return target


def _first(who, names):
    for n in names:
        objs, where = who.animation(n.lower())
        if objs:
            return objs, '%s in %s' % (n, where)
    return None, None
