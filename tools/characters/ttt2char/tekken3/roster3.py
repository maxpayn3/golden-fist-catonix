"""Who is who in the player's Tekken 3, for every fighter but Gon (whose numbers were found one by one): a definition
names its fighter by the moveset id alone (TEKKEN3 'fid') and resolved() finds the rest in the player's own two games
at import, so the same disc always gives the same numbers:

    cell, slots     the select-grid cell whose costume slots hold that moveset (exe.select_grid; the slot's D file's
                    second byte is the moveset id), and its first costume slots (as many as the definition's OUTFITS).
                    Two cells can share a moveset (the same fighter in another body): the definition's 'nth' picks one
                    of them (0: the first)
    voice_record    his record of the program's voice table, by his cell (record_of): nothing in the table names its
                    fighter, and his moveset's and his bank's numbers alone fit several (voice_fits)
    DONOR_ROW       the donor's TTT2 motion row, from the game's own character records (donor_row)
    points, fit     the places past his model's joints his moves hit with (hit parts 18 and up), when the definition
                    names none (auto_points): each is a still point on the model part Tekken 3's baked hit points
                    follow best (importer3.fitted_point)

Nothing of either game is in this file. Written for this project (no third-party code).
"""
import collections
import types

from .. import InputError
from . import bns, exe as X, moves3, voice3

# TTT2 (EU v16; runtime/src/title/roster.cpp's tables): each fighter's code, and the character records
CODES, CODE_COUNT = 0x107C57F4, 63
RECORDS, RECORD_COUNT, RECORD_SIZE = 0x107B4220, 139, 84
RECORD_ID, RECORD_SLOT, RECORD_ROW, RECORD_IN_USE = 0, 4, 12, 80
MOTION_ROWS = 58
POINT_SLOTS = 4                         # still points a fighter can have (convert/weapons.POINTS)


def slot_fid(t3, slot):
    """The moveset id of costume slot `slot` (its D file's second byte), or None (an empty slot)."""
    data = t3.bns(bns.slot_entry(slot, 'moveset'))
    return data[1] if len(data) > 1 and data[0] == 0 else None


def cells_of(t3, fid):
    """[(cell, [costume slots])] of the select-grid cells whose first costume plays moveset `fid`."""
    out = []
    for cell, slots in enumerate(X.select_grid(t3.exe)):
        slots = [s for s in slots if s < bns.SLOTS]
        if slots and slot_fid(t3, slots[0]) == fid:
            out.append((cell, slots))
    return out


def said_shouts(f):
    """The numbers of the voice table's type-2 entries his own moves say (moves3.Fighter f), throw sequences too:
    {type: {entry numbers}}."""
    out = collections.defaultdict(set)
    for ref in f.refs():
        for v in f.sounds(ref):
            if v >> 12 in moves3.VOICE_TYPES:
                out[v >> 12].add(v & 0xFFF)
            elif v >> 12 == moves3.THROW_SEQUENCE:
                for _, kind, w in f.throw_sequence(v):
                    if kind == moves3.SEQ_OWN and w >> 12 in moves3.VOICE_TYPES:
                        out[w >> 12].add(w & 0xFFF)
    return out


VoiceFit = collections.namedtuple('VoiceFit', 'record missing past unused counts')
# record: the voice table's; missing: own-bank entries naming a tone the fighter's bank lacks; past: sounds of his
# moves past the record's lists; unused: tones of the bank no entry plays; counts: the four lists' lengths


def voice_fits(t3, f, slot):
    """[VoiceFit] of every voice table record against costume slot `slot`'s bank and the moves of f (moves3.Fighter),
    the best first: no entry without a tone, no move saying an entry past its list, the fewest tones left unplayed,
    then the record nearest his moveset id."""
    container = t3.bns(bns.slot_entry(slot, 'container'))
    bank = voice3.Vab(t3.bns(bns.slot_entry(slot, 'voice_header')), bns.item(container, voice3.VOICE_PART) or b'')
    tones = {t.record for t in bank.tones}
    said = said_shouts(f)
    out = []
    for record in range(X.VOICE_RECORDS):
        try:
            lists = X.voice_lists(t3.exe, record)
        except ValueError:
            continue
        own = {X.tone(e) for found in lists.values() for e in found if e & voice3.OWN_BANK == voice3.OWN_BANK}
        past = sum(1 for t, numbers in said.items() for n in numbers if n >= len(lists.get(t, ())))
        out.append(VoiceFit(record, len(own - tones), past, len(tones - own),
                            tuple(len(lists[t]) for t in X.VOICE_TYPES)))
    return sorted(out, key=lambda v: (v.missing, v.past, v.unused, abs(v.record - f.fid), v.record))


def fighter_moves(t3, fid, cell, animations=None):
    """moves3.Fighter of moveset `fid` as the fighter in select-grid cell `cell` plays it."""
    return moves3.Fighter(moves3.DFile(t3.bns(bns.MOVESET_COPIES + fid)), moves3.DFile(t3.bns(bns.COMMON_MOVES)),
                          t3.exe, cell, animations)


def donor_rows(rpx):
    """[(code, motion row or None)] of TTT2's fighters by select id: the row of the first costume's record in use."""
    codes = [rpx.read(rpx.u32(CODES + 4 * i), 4).split(b'\0')[0].decode('latin1') for i in range(CODE_COUNT)]
    rows = {}
    for r in range(RECORD_COUNT):
        at = RECORDS + RECORD_SIZE * r
        if rpx.u32(at + RECORD_SLOT) == 0 and rpx.u32(at + RECORD_IN_USE) == 1:
            row = rpx.u32(at + RECORD_ROW)
            if row < MOTION_ROWS:
                rows.setdefault(rpx.u32(at + RECORD_ID), row)
    return [(code, rows.get(i)) for i, code in enumerate(codes)]


def donor_row(rpx, code):
    """The motion row (data005 / data006 entry) of TTT2 fighter `code`: the row of his first costume's character
    record."""
    try:
        row = next(r for c, r in donor_rows(rpx) if c == code)
        if row is not None:
            return row
    except (StopIteration, ValueError, KeyError, IndexError, TypeError):
        pass
    raise InputError('Tekken Tag Tournament 2\'s executable has no motion row for its fighter %s: is it the '
                     'European game with its update?' % code)


def record_of(cell):
    """The voice table's record of the fighter of a select-grid cell: the cells' order, a record of nobody's (12)
    between the twelfth and the thirteenth. Seen on the disc: Gon's (cell 17: 18, known by ear), Mokujin's empty one
    (cell 15: 16), and no record so given names a tone its fighter's bank lacks (voice_fits)."""
    return cell + (cell >= 12)


def resolved(d, t3, rpx=None, log=lambda s: None):
    """Definition d with what the player's games say filled in (the module's text), as a namespace of its names: a
    definition that names its cell, slots and donor row (Gon's) comes back with the same values."""
    out = types.SimpleNamespace(**{k: v for k, v in vars(d).items() if k.isupper()})
    spec = out.TEKKEN3 = dict(d.TEKKEN3)
    fid = spec['fid']
    if spec.get('cell') is None or not spec.get('slots'):
        found = cells_of(t3, fid)
        nth = spec.get('nth', 0)
        if nth >= len(found):
            raise InputError('Tekken 3\'s select screen has no fighter %d with moveset %d' % (nth, fid))
        cell, slots = found[nth]
        want = max(1, len(getattr(d, 'OUTFITS', ()) or ()))
        spec['cell'], spec['slots'] = cell, tuple(slots[k] if k < len(slots) else slots[0] for k in range(want))
        log('Tekken 3: %s is moveset %d, select-grid cell %d, costume slots %s' % (
            d.NAME, fid, cell, ', '.join(map(str, slots))))
    if spec.get('voice_record') is None:
        spec['voice_record'] = record_of(spec['cell'])
        log('Tekken 3: %s\'s voice is record %d of the voice table' % (d.NAME, spec['voice_record']))
    if getattr(out, 'DONOR_ROW', None) is None and rpx is not None:
        out.DONOR_ROW = donor_row(rpx, d.DONOR)
        log('Tekken Tag Tournament 2: the donor %s is motion row %d' % (d.DONOR, out.DONOR_ROW))
    return out


def point_parts(f, first=18):
    """Counter of the hit parts from `first` on (places past the model's joints) the fighter's own attacks (moves3
    Fighter f) hit with."""
    out = collections.Counter()
    for ref in f.refs():
        if f.move(ref).first_active:
            out.update({p for p in f.hit_parts(ref) if p >= first})
    return out
