"""(CATONIX) The cat's moveset: his donor's own, with his own moves in it (Cat).

Every move of the donor's stays (they play on his shorter bones unchanged: every TTT2 skeleton turns alike), and:

* 1+2 is his fish slap (a copy of the donor's move that knocks an opponent farthest, with the slap's clip, the fish shown
  while it lasts and hitting with it) and 3+4 his milk (a clip that hits nothing; title/cat_power.cpp heals him while he
  drinks, offline). Where the donor has moves on those inputs, every row of his lists into them goes to the cat's;
* his win poses are his nap, his closed eyes shown from the frame he drops off, however long the donor's pose is;
* his paws and feet hit with the points body.py puts at their ends (body.REACH), not with their joints;
* the ground his clips cover is the donor's: the game counts a clip's travel at the fighter's size, a third of a man's
  here, so the clips he moves by have theirs that much longer. The clips his opponents play (the reactions to his hits,
  the ends of his throws) are played at their size and stay as they are;
* standing or crouching again puts all his things away.

Nothing of the game is in this file: moves are found in the player's own moveset by what they do. Written for this
project (no third-party code).
"""
import collections
import re
import struct

import numpy as np

from ..convert import idmaps as M
from ..convert import movelist, movelist_rows, tagsystem
from ..convert.moveset import TT_DISMISS, TT_SUMMON
from ..movesets import REACTION_MOVE_FIELDS
from ..tekken3 import moveset3 as graft
from ..ttt2 import animation, motbin, motion
from . import body, poses

PACK, COMMON, ID = 0x4000, 0x8000, 0x3FFF       # an animation id: the fighter's motion pack / every fighter's motions
LIST_END, GROUP, GROUP_END = M.LIST_END, M.GROUP, M.GROUP_END
STANDING, STANCES = 0x8001, (1, 2)              # the stance's alias slot (a target); the stance's and the crouch's
START, ALL = graft.START, 16                    # a property's frame: as the move starts; the dismissal of all things
POINT = 70                                      # the hit location of point slot 0
WIN = re.compile(r'^[A-Za-z]+_w(?=[ne][ms](?:_|$))')
PUNCHES, KICKS = 0x3, 0xC                       # the buttons 1+2, 3+4
SLAP, MILK, NAP = 'Cat_slap', 'Cat_milk', 'Cat_nap'
SLAP_DAMAGE, SLAP_PUSH = 32, 1.5                # his slap's damage before title/cat_power.cpp; its knock-back, times
KIND_MID = 7                                    # a hit level's low bits: a mid's (a high's: 2)
VOICE = graft.VOICE_PROP


def signed(v):
    return v - 0x10000 if v & 0x8000 else v


def knock(tables, i):
    """How far a pushback row takes someone (its frames' steps, then its extra ones; TTT2's units)."""
    if i is None or i >= len(tables['pushbacks']):
        return 0
    p = tables['pushbacks'][i]
    extra = tables['pushback_extras'][p['extradata']:p['extradata'] + p['loops']] if p['extradata'] is not None else []
    return abs(p['duration'] * signed(p['displacement']) + sum(signed(x['value']) for x in extra))


def travels(clip):
    """Whether a clip (bytes, big-endian) covers ground (its channel 0 moves)."""
    h = animation.header(clip)
    if h['type'] == animation.RAW:
        v = np.frombuffer(clip, '>f4', h['frames'] * h['nch'] * 3, h['data']).reshape(h['frames'], h['nch'], 3)
        return bool(len(v)) and float(np.abs(v[:, 0]).max()) > 1.0
    return h['frames'] > 1 and h['scales'][0] != 0 or max(abs(x) for x in h['first'][0]) > 1.0


def farther(clip, k):
    """The clip with its ground travel (channel 0: its scale and its first frame's place) k times as far; no other byte
    of it changes."""
    out, h = bytearray(clip), animation.header(clip)
    if h['type'] == animation.RAW:
        for f in range(h['frames']):
            at = h['data'] + 12 * h['nch'] * f
            struct.pack_into('>3f', out, at, *(k * v for v in struct.unpack_from('>3f', out, at)))
        return bytes(out)
    n = len(h['scales'])
    scales = 4 + 2 * h['nch'] + 6
    struct.pack_into('>f', out, scales, k * h['scales'][0])
    struct.pack_into('>3f', out, scales + 4 * n, *(k * v for v in h['first'][0]))
    return bytes(out)


class Cat:
    """donor: the donor's moveset (motbin bytes), pack its motion pack, common: the motions every fighter shares
    (data004's first; None: none known), row: his motion row, d: his definition, fit: body.Fit, donor_scale: the donor's
    skeleton's scale. build() -> (moveset bytes, motion pack bytes)."""

    def __init__(self, donor, pack, common, row, d, fit, donor_scale, log=print):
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
        self.rig = poses.Rig(fit)
        self.stats = collections.Counter()

    # ------------------------------------------------------------------------------------------- his donor's things
    def resolve(self, mid):
        t = tagsystem.resolve(self.aliases, mid)
        return t if t is not None and t < len(self.T['moves']) else None

    def name(self, i):
        off = self.T['moves'][i]['name']
        return bytes(self.strings[off:self.strings.index(b'\0', off)]).decode('latin1')

    def string(self, s):
        off = len(self.strings)
        self.strings += s.encode('latin1') + b'\0'
        return off

    def clip(self, aid):
        """The bytes of animation id aid, or None (not a body animation of his pack's or the shared ones)."""
        n = aid & ID
        if aid & 0xFFFF0000 or not aid & (PACK | COMMON):
            return None
        if aid & COMMON:
            if n >= len(self.common_offs):
                return None
            later = [o for o in self.common_offs if o > self.common_offs[n]]
            return self.common[self.common_offs[n]:min(later) if later else len(self.common)]
        everything = self.clips + self.added
        return everything[n] if n < len(everything) else None

    def frames(self, aid):
        clip = self.clip(aid)
        return animation.header(clip)['frames'] if clip else 0

    def add_clip(self, data):
        self.added.append(bytes(data))
        return PACK | (len(self.clips) + len(self.added) - 1)

    def rows(self, i):
        """(the table a row stands in, the row) of a move's cancel list, its groups' rows too."""
        for r in tagsystem.cancels(self.T, self.T['moves'][i]['cancel']):
            yield 'cancels', r
            if r['direction'] == GROUP:
                for g in tagsystem.chain(self.T['group_cancels'], r['move_id'], lambda g: g['direction'] == GROUP_END):
                    if g['direction'] != GROUP_END:
                        yield 'group_cancels', g

    def reached(self, start, stop=frozenset()):
        """The moves the lists and ends of the moves `start` lead to, never on through one of `stop`."""
        found, queue = set(), [i for i in start if i is not None and i not in stop]
        while queue:
            i = queue.pop()
            if i in found:
                continue
            found.add(i)
            to = [r['move_id'] for _, r in self.rows(i) if r['direction'] != GROUP] + [self.T['moves'][i]['transition']]
            queue += [t for t in map(self.resolve, to) if t is not None and t not in found and t not in stop]
        return found

    def victims(self):
        """The moves his opponents play when he hits or throws them: a reaction's, and what those go on to before they
        stand again (the alias slots are where their own fight goes on)."""
        ends = {a for a in self.aliases if a < len(self.T['moves'])}
        first = {r[f] for r in self.T['reactions'] for f in REACTION_MOVE_FIELDS if r[f] is not None and r[f] < 0x8000}
        first = {i for i in first if i < len(self.T['moves']) and i not in ends}
        return self.reached(first, ends)

    # ------------------------------------------------------------------------------------------- his own moves
    def farthest(self):
        """The donor's attack his slap is made from: standing, without a jump, hitting mid when there is one, whose hit
        knocks an opponent down farthest."""
        found = []
        for i in sorted(graft.ttt2_commands(self.m)):
            x = self.T['moves'][i]
            if not x['first_active'] or x['hit_condition'] is None or x['airborne_end'] or i >= self.donor_moves:
                continue
            if x['hitlevel'] & graft.THROW_FLAG << 16 or any(c in graft.THROW_STATES for _, r in self.rows(i)
                                                               for c, _ in tagsystem.reqs(self.T, r['req'])):
                continue
            hits = tagsystem.hits(self.T, x['hit_condition'])
            if not hits or hits[-1]['reactions'] is None:
                continue
            react = self.T['reactions'][hits[-1]['reactions']]
            kind = graft.ttt2_reaction_kind(self.m, react['default'])
            if kind is None:
                continue
            found.append((kind[0] == graft.DOWN, x['hitlevel'] & 7 == KIND_MID, knock(self.T, react['pb_front']), -i))
        if not found:
            raise ValueError('the donor has no attack to make the slap from')
        return -max(found)[3]

    def end_row(self, template, frames):
        """The list of a move that ends by itself after `frames` frames, into the stance: its end as the template's."""
        own = [r for r in tagsystem.cancels(self.T, self.T['moves'][template]['cancel']) if r['direction'] == LIST_END]
        if not own:
            raise ValueError('a move without an end')
        end = dict(own[-1], req=self.always(), win_start=frames, win_end=max(own[-1]['win_end'], frames),
                   start_frame=frames, move_id=STANDING)
        return tagsystem.write(self.T, 'cancels', [end])

    def always(self):
        """A requirement list that always holds."""
        if not hasattr(self, '_always'):
            self._always = tagsystem.write(self.T, 'requirements', [dict(condition=0, param=0), dict(condition=M.END_REQ['ttt2'], param=0)])
        return self._always

    def properties(self, rows):
        return tagsystem.write(self.T, 'extra_move_properties', [dict(frame=f, id=i, value=v) for f, i, v in rows] +
                               [dict(frame=0, id=0, value=0)])

    def add_move(self, name, template, clip, frames, rows, **fields):
        off = self.string(name)
        x = dict(self.T['moves'][template], name=off, anim_name=off, anim=self.add_clip(clip), transition=STANDING,
                 cancel=self.end_row(template, frames), voiceclip=None, begin_props=None, end_props=None,
                 extraprops=self.properties(rows))
        x['anim_len'] = frames if x['anim_len'] else 0
        x.update(fields)
        self.T['moves'].append(x)
        return len(self.T['moves']) - 1

    def slap(self, stance):
        t = self.farthest()
        x = self.T['moves'][t]
        hits = []
        for h in tagsystem.hits(self.T, x['hit_condition']):
            h = dict(h, damage=SLAP_DAMAGE)
            if h['reactions'] is not None:
                r = dict(self.T['reactions'][h['reactions']])
                for f in ('pb_front', 'pb_front_ch', 'pb_left', 'pb_right', 'pb_back'):
                    r[f] = self.pushed(r[f])
                h['reactions'] = tagsystem.write(self.T, 'reactions', [r])
            hits.append(h)
        a, b = poses.SLAP_HIT
        clip = self.own_clip('slap', stance)
        self.log('fish slap: made from the donor\'s %s (its hits knock back %d, times %.1f)' % (
            self.name(t), knock(self.T, self.T['reactions'][hits[-1]['reactions']]['pb_front']) / SLAP_PUSH, SLAP_PUSH))
        return self.add_move(SLAP, t, clip, poses.SLAP_FRAMES,
                             [(START, TT_SUMMON, body.FISH), (4, VOICE, 2 << 24 | 2), (poses.SLAP_FRAMES - 8, TT_DISMISS, body.FISH)],
                             hit_condition=tagsystem.write(self.T, 'hit_conditions', hits), first_active=a, last_active=b,
                             hitbox=bytes([POINT, 9, 0, 0]))

    def pushed(self, i):
        """Pushback row i, SLAP_PUSH times as far (a new row)."""
        if i is None or i >= len(self.T['pushbacks']):
            return i
        key = ('push', i)
        made = self.__dict__.setdefault('_pushed', {})
        if key not in made:
            p = dict(self.T['pushbacks'][i])

            def far(v):
                return max(-0x8000, min(0x7FFF, int(round(signed(v) * SLAP_PUSH)))) & 0xFFFF
            p['displacement'] = far(p['displacement'])
            if p['extradata'] is not None and p['loops']:
                extra = [dict(value=far(x['value'])) for x in self.T['pushback_extras'][p['extradata']:p['extradata'] + p['loops']]]
                p['extradata'] = tagsystem.write(self.T, 'pushback_extras', extra)
            made[key] = tagsystem.write(self.T, 'pushbacks', [p])
        return made[key]

    def milk(self, stance, slap):
        still = self.T['moves'][self.aliases[1]]
        return self.add_move(MILK, slap, self.own_clip('milk', stance), poses.MILK_FRAMES,
                             [(START, TT_SUMMON, body.MILK), (poses.MILK_DRINK[1] + 6, VOICE, 2 << 24 | 0),
                              (poses.MILK_FRAMES - 10, TT_DISMISS, body.MILK)],
                             hit_condition=still['hit_condition'], first_active=0, last_active=0, hitlevel=0, hitbox=bytes(4))

    def own_clip(self, name, stance):
        keys, frames = poses.CLIPS[name]
        v = self.rig.values(keys, frames)
        return poses.retarget.encode(poses.from_stance(v, *stance) if stance else v)

    def stance_values(self):
        """(values of frame 0, type) of his stance's clip, or None."""
        clip = self.clip(self.T['moves'][self.aliases[1]]['anim'])
        if clip is None:
            return None
        v = animation.decode_frame(clip, 0)
        return (v[:len(animation.BODY_BONES)], animation.header(clip)['type']) if len(v) >= len(animation.BODY_BONES) else None

    def put_on(self, buttons, move):
        """`buttons` pressed with the stick let go -> `move`, from the stance and wherever the donor's lists take that press
        to the move his stance has on it."""
        press, stick = graft.PRESS | buttons, graft.NEUTRAL
        old, template = None, None
        for _, r in self.rows(self.aliases[1]):
            if movelist_rows.Walk.kind(r) != 'press':
                continue
            template = template or r
            plain = r['button'] == press and (not r['direction'] or r['direction'] & stick)
            if plain and old is None and r['move_id'] < 0x8000 and r['move_id'] < self.donor_moves and \
                    not [c for c, _ in tagsystem.reqs(self.T, r['req']) if c]:
                old, template = r['move_id'], r
        if template is None:
            raise ValueError('the donor\'s stance takes no button')
        moved = 0
        if old is not None:                     # (a row of any direction: the neutral part of it is the cat's)
            for table in ('cancels', 'group_cancels'):
                for r in self.T[table]:
                    if r['button'] == press and r['move_id'] == old and r['direction'] == stick:
                        r['move_id'] = move
                        moved += 1
        mine = dict(template, direction=stick, button=press, req=self.always(), win_start=1, win_end=graft.OPEN, start_frame=1,
                    move_id=move, option=0)
        slot = self.aliases[1]
        for i in {slot} | set(self.walks()):
            x = self.T['moves'][i]
            x['cancel'] = tagsystem.write(self.T, 'cancels', [dict(mine)] + [dict(r) for r in tagsystem.cancels(self.T, x['cancel'])])
        self.stats['rows into his own moves'] += moved
        return old

    def walks(self):
        """The donor's plain walking moves (forward and back)."""
        out = []
        for i in range(self.donor_moves):
            if tagsystem.state_name(self.name(i)) in ('sWALKF', 'sWALKB') and self.T['moves'][i]['cancel'] is not None:
                out.append(i)
        return out

    # ------------------------------------------------------------------------------------------- his nap
    def naps(self, stance):
        """The donor's win poses (the round-start list's moves named so) play his nap: the first part of each that has a
        clip of its own falls asleep over its length, the parts it goes on to sleep on."""
        done = set()
        for r in tagsystem.cancels(self.T, self.T['moves'][self.aliases[0]]['cancel']):
            j = r['move_id']
            if r['direction'] >= 0x8000 or j >= self.donor_moves or j in done or not WIN.match(self.name(j)):
                continue
            family = self.name(j).split('_')[0].lower() + '_'
            order = [j]
            for i in order:
                for x in tagsystem.cancels(self.T, self.T['moves'][i]['cancel']):
                    t = x['move_id']
                    if t < self.donor_moves and t not in order and t not in done and self.name(t).lower().startswith(family):
                        order.append(t)
            asleep = False
            for i in order:
                done.add(i)
                x = self.T['moves'][i]
                n = self.frames(x['anim'])
                if n < 2 or self.string_at(x['anim_name']).startswith('co_dummy'):
                    continue
                keys, eyes = poses.nap(n, asleep)
                v = self.rig.values(keys, n)
                x['anim'] = self.add_clip(poses.retarget.encode(poses.from_stance(v, *stance) if stance and not asleep else v))
                rows = [(p['frame'], p['id'], p['value']) for p in tagsystem.props(self.T, x['extraprops'])] if x['extraprops'] is not None else []
                x['extraprops'] = self.properties(rows + [(eyes or START, TT_SUMMON, body.LIDS)])
                asleep = True
                self.stats['win pose parts he naps in'] += 1

    def string_at(self, off):
        return bytes(self.strings[off:self.strings.index(b'\0', off)]).decode('latin1')

    # ------------------------------------------------------------------------------------------- his size
    def reach(self, his):
        for i in his:
            x = self.T['moves'][i]
            if not x['first_active']:
                continue
            box = list(x['hitbox'])
            new = [POINT + body.REACH[b] if b in body.REACH else b for b in box]
            if new != box:
                if new[0] >= POINT and not new[1]:
                    new[1] = box[0]                      # (from the joint out to its point)
                x['hitbox'] = bytes(new)
                self.stats['attacks hitting with his paws\' and feet\'s ends'] += 1

    def travel(self, his, theirs):
        """The clips he moves by, farther; one an opponent plays too is copied for him."""
        kept = {self.T['moves'][i]['anim'] for i in theirs}
        made = {}
        for i in sorted(his):
            x = self.T['moves'][i]
            aid = x['anim']
            if aid not in made:
                clip = self.clip(aid)
                if clip is None or not travels(clip):
                    made[aid] = aid
                elif aid in kept or aid & COMMON:
                    made[aid] = self.add_clip(farther(clip, self.farther))
                    self.stats['clips copied to travel a man\'s way'] += 1
                else:
                    self.clips[aid & ID] = farther(clip, self.farther)
                    made[aid] = aid
                    self.stats['clips made to travel a man\'s way'] += 1
            x['anim'] = made[aid]

    # ------------------------------------------------------------------------------------------- all of it
    def build(self):
        stance = self.stance_values()
        if stance is None:
            self.log('WARNING: the stance\'s clip is not known: his own clips start in their own first pose')
        slap = self.slap(stance)
        milk = self.milk(stance, slap)
        olds = [self.put_on(PUNCHES, slap), self.put_on(KICKS, milk)]
        self.log('1+2: fish slap (%s), 3+4: milk (%s)' % tuple(
            'in the place of the donor\'s ' + self.name(o) if o is not None else 'the donor has none' for o in olds))
        self.own = {'slap': slap, 'milk': milk}
        theirs = self.victims()
        his = {i for i in self.reached([a for a in self.aliases if a < len(self.T['moves'])], theirs) if i < self.donor_moves}
        self.reach(his)
        self.travel(his, theirs)
        self.naps(stance)                                # (after travel: the clips made here are at his size)
        for slot in STANCES:
            i = self.resolve(self.aliases[slot])
            x = self.T['moves'][i]
            rows = [(p['frame'], p['id'], p['value']) for p in tagsystem.props(self.T, x['extraprops'])] if x['extraprops'] is not None else []
            if (START, TT_DISMISS, ALL) not in rows:
                x['extraprops'] = self.properties([(START, TT_DISMISS, ALL)] + rows)
        for n in range(self.donor_moves, len(self.T['moves'])):
            combined = (self.row << 16) + n - (self.row - 1)
            self.T['moves'][n].update(move_id_hi=combined >> 16 & 0xFFFF, move_id_lo=combined & 0xFFFF)
        if len(self.T['pushback_extras']) % 2:
            self.T['pushback_extras'].append({'value': 0})
        moves = motbin.build(self.header, bytes(self.strings), self.T, self.blob, self.slots,
                             name_offsets=self.m.name_offsets)
        items = list(self.items)
        items[0] = motion.replace_mota(items[0], self.clips + self.added)
        for what, n in sorted(self.stats.items()):
            self.log('%d %s' % (n, what))
        return moves, motion.build_pack(items)

    def command_list(self, moves, donor_list=None):
        """His command list: his own moves first, then the donor's list as it is (its bytes, or None) but the moves his own
        took the place of. -> MVLT bytes or None."""
        m = motbin.read(moves)
        entries = [self.d.SHORT_NAME, (self.own['slap'], 'Fish Slap', {}), (self.own['milk'], 'Milk Break', {})]
        own = movelist_rows.convert(m.tables, m.aliases, entries, log=self.log, parts=True)
        if own is None:
            return None
        theirs = parts_of(donor_list) if donor_list else None
        if theirs is not None:
            taken = {chr(0xE014 + b) for b in (PUNCHES, KICKS)}
            kept = [x for x in theirs[0] if x['strings'][4] not in taken]
            theirs = (kept,) + theirs[1:]
        return movelist.joined([own, theirs])


def parts_of(data):
    """(entries, demos, inputs) of a TTT2 command list (MVLT bytes), as convert/movelist.write takes them."""
    magic, _, _, n, count, so, eo, do, io = struct.unpack_from('>4sHHIIIIII', data, 0)
    if magic != b'MVLT':
        raise ValueError('not a command list')
    entries = []
    for i in range(n):
        at = eo + 92 * i
        strings = [data[so + o:data.index(b'\0', so + o)].decode('utf-8', 'replace') for o in struct.unpack_from('>12I', data, at)]
        demo, number, kind, demo_kind = struct.unpack_from('>4H', data, at + 64)
        icons = struct.unpack_from('>2H', data, at + 84)
        entries.append(dict(strings=strings, demo=demo, count=number, kind=kind, demo_kind=demo_kind, icons=icons))
    demos, last = [], 0
    for k in range(count):
        d = struct.unpack_from('>8HI', data, do + 20 * k)
        demos.append((list(d[:7]), d[7], d[8]))
        last = max(last, d[7] + d[8])
    return entries, demos, [data[io + 4 * k:io + 4 * k + 4] for k in range(last)]
