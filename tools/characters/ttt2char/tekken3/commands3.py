"""The Practice command list of a Tekken 3 fighter made from his own list on the disc by itself, for a definition whose
COMMANDS is AUTO: each entry of his list (names3) is played through his Tekken 3 moveset (its inputs taken by his
moves' cancel rows as the game takes them) to the move it ends on, so the list needs nobody's numbers and is the same
for the same disc. The names stay the disc's and the inputs shown are walked out of the converted moveset
(convert/movelist_rows.py), as for every added fighter.

How an entry is played: from the stance, the crouch or the back-turned stance, as the words before its inputs say
(STATES: other words leave the entry out). At each move the first of its rows (in the list's order, the rows of a
requirement left out) that takes the next presses takes them: an input sequence as many as it has, a dash its two
taps (f, f+2: the second tap is the press's), a press one. A stick alone may also be taken by a row of a held
direction (the stick of a press too, held into the move the press is made from: d/b into the crouch, then its
d/b+2+3), and a move may go on by itself (an automatic row): both tried after the presses, the fewest first. An entry
no move is found for so is played again as his list may mean it (LOOSER): a press shown without a stick made with the
one before still held (D/B+3, 4), then rows with a requirement that has a rule taken to hold (a follow-up on a hit).

An entry is left out (counted) when its words before the inputs are not known, its inputs or its name hold something
not read, no input of it reaches a move, or an entry before it shows the same move.

Written for this project (no third-party code).
"""
import collections
import heapq

from . import exe as X, moves3

AUTO = 'auto'                       # COMMANDS: the list made here
# words before the inputs -> movelist_rows' state (looked for in this order, in lower case)
STATES = (('ris', 'rising'), ('crouch', 'crouch'), ('back', 'back'), ('jump', 'jump'))
STANCE, CROUCH = 3, 40              # global ids (moveset3's)
BACK_TURNED = 36                    # Tekken 3's requirement: turned away from the opponent
NUMPAD = {'d/b': 1, 'd': 2, 'd/f': 3, 'b': 4, 'n': 5, 'f': 6, 'u/b': 7, 'u': 8, 'u/f': 9}
NEUTRAL = (frozenset([5]), 0)
RUN_DISTANCE = 3000                 # mm the demo of an entry that dashes stands apart
LONGEST = 24                        # moves gone through for an entry, at most
# how an entry is played, in turn: (the stick kept held into presses without one, rows with a requirement taken)
LOOSER = ((False, False), (True, False), (False, True), (True, True))
JUMP = 8                            # a jump's stick (its entries play as from the stance with it tapped)

Found = collections.namedtuple('Found', 'ref state taps dashed')


def step(s):
    """A names3.Step -> (the numpad directions that make it, its buttons' bits)."""
    d = NUMPAD[s.direction] if s.direction else 5
    return frozenset([d]), sum(1 << b - 1 for b in s.buttons)


def played_inputs(alternative, held=False):
    """[names3.Step] -> ((directions, buttons), ...); held: a press shown without a stick also takes the one before."""
    out, stick = [], frozenset()
    for s in alternative:
        directions, buttons = step(s)
        if s.direction:
            stick = directions
        elif held and buttons:
            directions |= stick
        out.append((directions, buttons))
    return tuple(out)


def presses(nib, any_of, buttons):
    """Whether a row's buttons (nib; any_of: any one of them) are taken by the bits pressed."""
    return bool(buttons) and (bool(nib & buttons) and not buttons & ~nib if any_of else nib == buttons)


def sequence_steps(f, cmd):
    """[(numpad, buttons, any of them)] of an input sequence's steps, the stick let go left out; None: not one."""
    if cmd in (X.GROUP_CALL, X.GROUP_RETURN):
        return None
    try:
        s = f.sequence(cmd)
    except ValueError:
        return None
    if s is None:
        return None
    out = [(X.step_direction(v), X.step_buttons(v)) for v in s.steps]
    return [(d, b & moves3.BUTTONS, bool(b & moves3.ANY_OF)) for d, b in out if d != 5 or b & moves3.BUTTONS] or None


def takes(f, record, inputs):
    """What is left of inputs ((directions, buttons), ...) once a cancel record takes its first ones, or None: it does
    not take them. -> (left, 'press' | 'dash' | 'hold')."""
    c = record.cmd
    if c in (X.DASH, X.BACK_DASH):
        d = 6 if c == X.DASH else 4
        if len(inputs) > 1 and inputs[0] == (frozenset([d]), 0) and d in inputs[1][0]:
            again = inputs[1][1]
            return (((frozenset([5, d]), again),) if again else ()) + tuple(inputs[2:]), 'dash'
        return None
    if c >= X.END:
        steps, left = sequence_steps(f, c), list(inputs)
        for d, nib, any_of in steps or ():
            while left and left[0] == NEUTRAL:
                left.pop(0)
            if not left or d not in left[0][0] or not (presses(nib, any_of, left[0][1]) if nib else not left[0][1]):
                return None
            left.pop(0)
        return (tuple(left), 'press') if steps else None
    if not inputs:
        return None
    directions, nib = moves3.direction_set(c), c & moves3.BUTTONS
    stick, buttons = inputs[0]
    if directions and not directions & stick:
        return None
    if nib:
        return (tuple(inputs[1:]), 'press') if presses(nib, bool(c & moves3.ANY_OF), buttons) else None
    return (tuple(inputs[1:]), 'hold') if directions and not buttons else None


def play(f, start, inputs, back=False, situations=()):
    """The move of fighter f (moves3.Fighter) that `inputs` ((directions, buttons), ...) end on from move `start` ->
    (Ref, whether a stick alone was taken by a held direction's row, whether he dashed), or None. back: rows for his
    back turned hold; situations: the other requirements taken to hold."""
    if start is None:
        return None
    heap, order, seen = [(0, 0, start, tuple(inputs), False, False)], 0, set()
    while heap:
        cost, _, ref, left, taps, dashed = heapq.heappop(heap)
        if not left:
            return ref, taps, dashed
        if (ref, left) in seen or cost > LONGEST:
            continue
        seen.add((ref, left))
        pressed = False
        for row in f.rows(ref):
            r = row.record
            if r.cmd == X.END or r.req and r.req not in situations and not (back and r.req == BACK_TURNED):
                continue
            t = f.target(r.move)
            if t is None:
                continue
            order += 1
            if moves3.automatic(r):
                heapq.heappush(heap, (cost + 2, order, t, left, taps, dashed))
                continue
            stick, buttons = left[0]
            if buttons and 5 not in stick:                      # (the press's stick, held into the move it is made from)
                into = takes(f, r, ((stick, 0),) + left)
                if into is not None and into[1] == 'hold' and t != ref:
                    heapq.heappush(heap, (cost + 4, order, t, left, True, dashed))
                    order += 1
            got = takes(f, r, left)
            if got is None or got[1] != 'hold' and pressed:
                continue
            rest, kind = got
            pressed = pressed or kind != 'hold'
            heapq.heappush(heap, (cost + (3 if kind == 'hold' else 1), order, t, rest, taps or kind == 'hold',
                                  dashed or kind == 'dash'))
    return None


def state_of(text):
    """The state the words before an entry's inputs name: None (no words: the stance), STATES' or '' (not known)."""
    text = text.lower().strip(' ,.()')
    if not text:
        return None
    return next((state for word, state in STATES if word in text), '')


def found(f, entry, words, learnt=False):
    """An entry of his list (names3.Entry; words: its state's) -> Found, or why not (a str). learnt: his moveset's
    'learnt_requirements'."""
    state = state_of(words)
    if state == '':
        return 'a state before the inputs not known'
    if entry.rest or not entry.inputs or not any(entry.inputs):
        return 'inputs not read'
    from . import moveset3
    known = frozenset(moveset3.REQUIREMENT_RULES) | frozenset(moveset3.LEARNT_RULES if learnt else ())
    known -= moveset3.THROW_CONNECTS | {BACK_TURNED}
    for (held, situations), alternative in ((way, a) for way in LOOSER for a in entry.inputs):
        if not alternative:
            continue
        inputs = played_inputs(alternative, held)
        start, lead = f.target(CROUCH if state in ('crouch', 'rising') else STANCE), ()
        if state == 'rising':
            lead = (NEUTRAL,)
        elif state == 'jump':
            lead = ((frozenset([JUMP]), 0),)
        got = play(f, start, lead + inputs, back=state == 'back', situations=known if situations else ())
        if got is not None and got[0] != start and f.move(got[0]) is not None:
            ref, taps, dashed = got
            return Found(ref, state, taps and not lead or dashed and taps, dashed)
    return 'no move of his from its inputs'


def commands(f, names, log=print, own_words=None, learnt=False):
    """The COMMANDS (importer3.command_list's: (his move's key, the entry's number[, options])) of fighter f's own list
    `names` (names3.MoveList), in its order."""
    out, why, shown = [], collections.Counter(), set()
    for e in names.entries:
        text = names.text(e, own_words)
        if not text or '{' in text:
            why['a name not read'] += 1
            continue
        got = found(f, e, names.state(e, own_words), learnt)
        if isinstance(got, str):
            why[got] += 1
            continue
        options = {}
        if got.state:
            options['state'] = got.state
        if got.taps:
            options['taps'] = True
        if got.dashed:
            options['distance'] = RUN_DISTANCE
        if (got.ref, got.state) in shown:
            why['a move shown already'] += 1
            continue
        shown.add((got.ref, got.state))
        out.append((('c%d' if got.ref.common else 'm%d') % got.ref.index, e.index) + ((options,) if options else ()))
    log('command list: %d of his list\'s %d entries found in his moveset%s' % (
        len(out), len(names.entries), ''.join('; %d left out: %s' % (n, w) for w, n in sorted(why.items()))))
    return out
