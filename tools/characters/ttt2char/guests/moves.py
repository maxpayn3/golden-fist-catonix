"""(CATONIX) A guest's moveset: his donor's own, with his game's own blows in the place of the donor's on the same
buttons, and his special moves added (the cat's way: own/moves.py, whose Cat this builds on).

* replace(): the donor's move on a command (tekken3/moveset3.ttt2_commands' steps) plays the guest's clip instead,
  stretched in time so that his blow lands on the frame the move's hit starts and ends with the move: the move's
  frame data (its hits, damage, hit levels, windows) stay the donor's, so he fights on Tekken's timings;
* special(): a new move made from one of the donor's (its hits; a new clip, a thing shown while it lasts, its hit at
  the thing's point) on a button chord from the stance, as the cat's fish slap is.

Written for this project (no third-party code).
"""
import collections

from ..convert import movelist, movelist_rows, tagsystem
from ..convert.moveset import TT_DISMISS, TT_SUMMON
from ..own import moves as cat_moves, poses
from ..tekken3 import moveset3 as graft
from ..ttt2 import motbin, motion

POINT = cat_moves.POINT


class Guest(cat_moves.Cat):
    """donor, pack, common, row, d: as Cat's; fit: guests/body.Fit; convert: guests/clips.Converter."""

    def __init__(self, donor, pack, common, row, d, fit, donor_scale, converter, log=print):
        from ..importer import stand_in_moveset
        self.m = motbin.read(stand_in_moveset(donor, row, d.MOVESET['name'], shown={}))
        self.T, self.aliases = self.m.tables, self.m.aliases
        self.row, self.d, self.fit, self.log = row, d, fit, log
        self.farther = float(donor_scale) / fit.scale
        self.donor_moves = len(self.T['moves'])
        self.header, strings, self.blob, self.slots = motbin.split(self.m)
        self.strings = bytearray(strings)
        while self.strings and self.strings[-1] == 0:
            self.strings.pop()
        self.strings.append(0)
        self.items = [pack[o:o + s] for o, s in motion.pack_items(pack)]
        _, offs = motion.mota_offsets(self.items[0])
        ends = sorted(set(offs)) + [len(self.items[0])]
        self.clips = [self.items[0][o:ends[ends.index(o) + 1]] for o in offs]
        self.common = common
        self.common_offs = motion.mota_offsets(common)[1] if common else []
        self.added = []
        self.conv = converter
        self.stats = collections.Counter()
        self.own = {}
        self.commands = graft.ttt2_commands(self.m)

    def moves_on(self, steps):
        """The donor's moves whose command is exactly `steps` ((('p', numpad, buttons), ...))."""
        steps = tuple(steps)
        return sorted(i for i, k in self.commands.items() if tuple(k) == steps and i < self.donor_moves)

    def warped(self, local_R, hip_t, frames, first_active, stance):
        from . import clips
        hit, _ = self.conv.impact(local_R, hip_t)
        R, t = clips.warp(local_R, hip_t, hit, frames, first_active or max(1, frames // 3))
        v = self.conv.channels(R, t)
        return poses.retarget.encode(poses.from_stance(v, *stance) if stance else v)

    def replace(self, steps, local_R, hip_t, label, stance):
        done = 0
        for i in self.moves_on(steps):
            x = self.T['moves'][i]
            frames = x['anim_len'] or self.frames(x['anim'])
            if frames < 2:
                continue
            x['anim'] = self.add_clip(self.warped(local_R, hip_t, frames, x['first_active'], stance))
            done += 1
        self.stats['moves playing his own %s' % label] += done
        return done

    def special(self, name, local_R, hip_t, frames, stance, thing=None, summon=None, buttons=cat_moves.PUNCHES,
                damage=None):
        """A new move on `buttons` from the stance, made from the donor's farthest-knocking attack: its hits (damage
        `damage` if given), the guest's clip (`frames` long, its blow on the template's first active frame), `thing`
        shown while it lasts (its summon number) and its hit at the thing's point slot 0."""
        t = self.farthest()
        x = self.T['moves'][t]
        hits = tagsystem.hits(self.T, x['hit_condition'])
        if damage is not None:
            hits = [dict(h, damage=damage) for h in hits]
        first = x['first_active'] or max(1, frames // 3)
        last = max(first, x['last_active'] or first)
        clip = self.warped(local_R, hip_t, frames, first, stance)
        rows = []
        if summon is not None:
            rows = [(graft.START, TT_SUMMON, summon), (frames - 4, TT_DISMISS, summon)]
        fields = dict(hit_condition=tagsystem.write(self.T, 'hit_conditions', hits), first_active=first, last_active=last)
        if thing is not None:
            fields['hitbox'] = bytes([POINT, 0, 0, 0])
        move = self.add_move(name, t, clip, frames, rows, **fields)
        old = self.put_on(buttons, move)
        self.own[name] = move
        self.log('%s: made from the donor\'s %s, on %s%s' % (name, self.name(t), _chord(buttons),
                                                             ' in the place of the donor\'s ' + self.name(old) if old is not None else ''))
        return move

    def build(self, stance=None):
        for n in range(self.donor_moves, len(self.T['moves'])):
            combined = (self.row << 16) + n - (self.row - 1)
            self.T['moves'][n].update(move_id_hi=combined >> 16 & 0xFFFF, move_id_lo=combined & 0xFFFF)
        theirs = self.victims()
        his = {i for i in self.reached([a for a in self.aliases if a < len(self.T['moves'])], theirs) if i < self.donor_moves}
        self.travel(his, theirs)
        if len(self.T['pushback_extras']) % 2:
            self.T['pushback_extras'].append({'value': 0})
        moves = motbin.build(self.header, bytes(self.strings), self.T, self.blob, self.slots,
                             name_offsets=self.m.name_offsets)
        items = list(self.items)
        items[0] = motion.replace_mota(items[0], self.clips + self.added)
        for what, n in sorted(self.stats.items()):
            self.log('%d %s' % (n, what))
        return moves, motion.build_pack(items)

    def command_list(self, moves, donor_list=None, titles=()):
        """His own moves first (titles: [(name of his move, its title)]), then the donor's list but the buttons his
        own took."""
        m = motbin.read(moves)
        entries = [self.d.SHORT_NAME] + [(self.own[n], title, {}) for n, title in titles if n in self.own]
        own = movelist_rows.convert(m.tables, m.aliases, entries, log=self.log, parts=True)
        if own is None:
            return None
        theirs = cat_moves.parts_of(donor_list) if donor_list else None
        if theirs is not None:
            taken = {chr(0xE014 + b) for b in (cat_moves.PUNCHES, cat_moves.KICKS)}
            theirs = ([x for x in theirs[0] if x['strings'][4] not in taken],) + theirs[1:]
        return movelist.joined([own, theirs])


def _chord(buttons):
    return '+'.join(str(n + 1) for n in range(4) if buttons >> n & 1)
