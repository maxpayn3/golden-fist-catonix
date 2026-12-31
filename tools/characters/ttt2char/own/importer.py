"""(CATONIX) Makes the cat's pack from the player's own Tekken Tag Tournament 2: no other game, no disc. importer.run
hands him over here (characters.game_of 'catonix').

    place     the pack's place (pack.choose_slot) -> select id, motion row, cell
    body      body.py: his mesh on the donor's skeleton, both costumes, his things
    pictures  his own (portrait.png ...) in the title's frames (convert/art.py)
    voice     meows.py's in the donor's sound banks (convert/voice.py)
    moves     moves.py: the donor's moveset with his moves in it, his clips in the donor's motion pack
    pack      pack.write; character.ini gets his size and his power (POWER, title/cat_power.cpp)

Written for this project (no third-party code).
"""
import io
import os
import struct

import numpy as np

from .. import InputError, pack, shared, source as sources
from ..characters import definition
from ..convert import art, effects as fx, itemdb, model as cmodel, tiger, voice, weapons
from ..tekken3 import body3, importer3
from ..ttt2 import bone
from ..ttt2.archive import key_of
from . import body, meows, moves, poses

STEPS = [('reading', 'reading', 1), ('model', 'model', 4), ('pictures', 'pictures', 6), ('voice', 'voice', 4), ('moves', 'moves', 6),
         ('outfits', 'outfits', 1), ('writing', 'writing', 1)]


class Source:
    """His pictures and voice, as the importer asks a fighter's game for them (source.py)."""

    game, NAME = 'catonix', 'CATONIX'

    def __init__(self):
        self._clips = None

    def picture(self, key):
        from PIL import Image
        name, box = key if isinstance(key, tuple) else (key, None)
        img = np.array(Image.open(io.BytesIO(body.data(name + '.png'))).convert('RGBA'))
        return img if box is None else img[box[1]:box[3], box[0]:box[2]]

    def clips(self, d, log=None):
        if self._clips is None:
            self._clips = meows.Clips()
        return self._clips

    def of(self, d):
        return self


def power_lines(d, fit):
    """His power and his floor as character.ini has them: `strength`, `armour`, `heal = <move>:<first frame>:<last>:<health>`,
    `floor = <bone>:<x>,<y>,<z>:<radius> ...` (title/cat_power.cpp)."""
    first, last = poses.MILK_DRINK
    return ['strength = %g\n' % d.POWER['strength'], 'armour = %g\n' % d.POWER['armour'],
            'heal = %s:%d:%d:%d\n' % (moves.MILK, first, last, d.POWER['heal']),
            'floor = %s\n' % ' '.join('%d:%.1f,%.1f,%.1f:%.1f' % ((i,) + tuple(p) + (r,)) for i, p, r in body.floor_balls(fit))]


def with_lines(target, lines):
    """Adds lines to the pack's character.ini (the file is replaced whole)."""
    path = os.path.join(target, 'character.ini')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    part = path + '.part'
    with open(part, 'w', encoding='utf-8', newline='') as f:
        f.write(text + ''.join(lines))
    os.replace(part, path)


def donor_commands(archives, d):
    """The donor's command list (MVLT bytes), or None."""
    name = d.DONOR + '.mvl'
    return archives.read_name(name) if archives.has(key_of(name)) else None


def run(name, game, out=None, log=print, make_shared=True, tekken7=None, tekken8=None, tekken3=None, files=None, progress=None):
    """Makes fighter `name`'s pack from the player's TTT2 -> its folder. make_shared and the other games' folders: as
    importer.run takes them (what the packs share is made of every added fighter)."""
    from .. import importer
    d = definition(name)
    game = importer.ttt2_folder(game)
    out = pack.output_folder(out)
    step = importer3._steps(log)
    phases = importer.Phases(progress, STEPS)

    def sub(s):
        log('         ' + s.strip())
    phases('reading')
    step('reading Tekken Tag Tournament 2 (%s)' % game)
    archives, rpx = importer._archives(game), importer._rpx(game)
    if not archives.has(key_of(d.DONOR + '.xml')):
        raise InputError('%s has no %s files: is it the Wii U game\'s folder?' % (game, d.DONOR))
    slot = pack.choose_slot(out, d.CODE)
    if slot is None:
        raise InputError('the game has room for %d added fighters and %s holds them already: delete one\'s folder first'
                         % (pack.MAX_FIGHTERS, out))
    pack.target_of(out, d)
    place, source = pack.place(slot), Source()

    phases('model')
    step('body: %s on %s\'s skeleton (place %d), both costumes' % (d.NAME, d.DONOR, slot))
    donor_bon = bone.read(archives.read_name(d.DONOR + '.bon'))
    fit = body.fit(donor_bon, log=sub)
    bon = bone.write(fit.skel)
    template = archives.read_name(tiger.SPRING_TEMPLATE[0] + '.mop')
    mop = body.springs(archives.read_name(d.DONOR + '.mop'), template, donor_bon, fit, tiger.SPRING_TEMPLATE[1])
    templates = importer3.templates_of(archives, d)
    first = cmodel.GIDX_BASE + cmodel.SLOT_GIDX * slot
    bodies = [body.convert(fit, templates, n, d.CODE, first + n * body3.COSTUME_GIDX, log=sub) for n in range(len(d.OUTFITS))]

    phases('pictures')
    step('pictures: his portrait for the loading and VS screens and the costume chooser')
    pictures = art.pack_files(source, archives, rpx, d, slot, log=sub)

    phases('voice')
    step('voice: his meows in %s\'s sound banks' % d.DONOR)
    clips = source.clips(d)
    try:
        vlist = voice.voice_list(rpx, d.DONOR)
        donor_banks = {w: archives.raw(key_of('%s_%s.nus3bank' % (w, d.DONOR))) for w in ('se_Chr', 'se_Dwi', 'rm_Dst', 'rm_Dwi')}
    except KeyError as error:
        raise InputError('%s has no %s voice files (%s): is it the Wii U game\'s folder?' % (game, d.DONOR, error))
    banks, lines, _, voice_extra, sound_extra, _ = voice.build(clips, donor_banks, d.CODE, vlist, slot)
    merged, chr_tones = voice.merge(banks.pop('se_Chr_%s.nus3bank' % d.CODE), banks.pop('se_Dwi_%s.nus3bank' % d.CODE))
    banks['se_Chr_%s.nus3bank' % d.CODE] = merged
    for line in lines:
        sub(line)

    phases('moves')
    step('moves: %s\'s, with the fish slap, the milk and the nap (motion row %d)' % (d.DONOR, place['row']))
    cat = moves.Cat(archives.entry('data006', d.DONOR_ROW), archives.entry('data005', d.DONOR_ROW), archives.entry('data004', 0),
                    place['row'], d, fit, float(donor_bon['scale']), log=sub)
    moveset, motions = cat.build()
    mvl = None
    try:
        mvl = cat.command_list(moveset, donor_commands(archives, d))
    except (ValueError, KeyError, IndexError, struct.error) as error:
        sub('WARNING: the command list could not be made (%s): Practice shows %s\'s' % (error, d.DONOR))

    donor_xml = archives.read_name(d.DONOR + '.xml')
    effect_files, _, _ = fx.copy_files(archives, d.DONOR, itemdb.effect_names(donor_xml), {}, log=sub)
    xml = itemdb.body_only(donor_xml, None)
    effect_files = fx.still_named(effect_files, itemdb.effect_files_named(xml))

    phases('outfits')
    step('outfits: the white cat and the orange one')
    contents = {'.xml': xml, '.nud': bodies[0][0], '.nut': bodies[0][1], '.bon': bon, '.mop': mop, '.moveset': moveset,
                '.motion': motions}
    for more in (banks, pictures, shared.source_files(source, d, clips), effect_files,
                 importer3.outfit_files(source, archives, rpx, d, slot, bodies, bon, mop, xml, log=sub)):
        contents.update(more)
    if mvl is not None:
        contents['.mvl'] = mvl
    phases('writing')
    target = pack.write(out, d, contents, slot, chr_tones=chr_tones, voice_extra=voice_extra, sound_extra=sound_extra,
                        weapons=weapons.of_skeleton(fit.skel, body.definitions()), outfits=list(d.OUTFITS),
                        subtitle_languages=sources.SUBTITLE_LANGUAGES)
    real = pack.target_of(out, d)
    importer3.with_body(real, d)
    with_lines(real, power_lines(d, fit))
    step('wrote %s' % target)
    if make_shared:
        importer._shared(sources.Sources(tekken7, tekken8, files, opened=[source], tekken3=tekken3), archives, rpx, out, log, step)
    return target


