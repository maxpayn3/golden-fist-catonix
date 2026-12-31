"""CJ, from the player's own Grand Theft Auto: San Andreas for Android (the APKs the player picks: base.apk and its
split APKs, or an .apks / .xapk bundle). His body, his clothes, his fighting styles and his pistol are read from those
files on the phone (guests/cj.py); his moves' timings are his donor's (guests/moves.py)."""
NAME = 'CJ'
SHORT_NAME = 'CJ'
GUEST = 'gtasa'               # (characters.game_of: 'guests')
CODE = 'cjs'                  # his three-letter code in the pack (not a code TTT2 or another added fighter has)
SEX = 'male'
REVISION = 1

DONOR = 'lar'                 # Lars Alexandersson: a slim male skeleton
DONOR_ROW = 38

TEMPLATES = {'skin': ('alx.nud', 'MODEL_dummy', 0)}   # (Alex's body material: the cat's and Gon's)
TEMPLATE_TEXTURES = ['alx.nut']

OUTFITS = ('cja',)
WARDROBE = False
PRESETS = ()
BODY = (1.0, 1.0)
CAMERA = 1750

# his pictures (guests/picture.py): the portrait's face at (x, y, eyes to chin) in pixels
ART = {
    'bust': ('portrait', (500, 345, 145)),
    'body': ('portrait', (500, 345, 145)),
    'name': 'name',
    'costume': 'costume1',
}

MOVESET = {
    'name': '[CJ]',
    'bounds': {},
}

# his own blows on the donor's buttons (command: the donor's moves on these steps play his clip, on their timings),
# then his special moves (a chord from the stance). clips: San Andreas's animation names, the first one found
_P = lambda direction, buttons: ('p', direction, buttons)
GUEST_MOVES = [
    dict(label='Jab', command=[_P(5, 1)], clips=['FightB_1', 'FIGHTA_1', 'FightD_1']),
    dict(label='Straight', command=[_P(5, 2)], clips=['FightB_2', 'FIGHTA_2', 'FightD_2']),
    dict(label='Low Kick', command=[_P(5, 4)], clips=['FightD_1', 'FIGHTKICK', 'FightC_1']),
    dict(label='High Kick', command=[_P(5, 8)], clips=['FightC_1', 'FIGHTKICK_B', 'FightD_2']),
    dict(label='Hook', command=[_P(6, 1)], clips=['FightB_3', 'FIGHTA_3', 'FightC_2']),
    dict(label='Uppercut', command=[_P(3, 2)], clips=['FightD_3', 'FightPPunch', 'FightB_2']),
    dict(label='Pistol Shot', special='CJ_pistol', buttons=0x3, thing='gun', frames=48, damage=24,
         clips=['colt45_fire', 'python_fire', 'colt45_crouchfire']),
    dict(label='Pistol Whip', special='CJ_whip', buttons=0xC, thing='gun', frames=40, damage=18,
         clips=['FightB_G', 'FIGHTA_G', 'colt45_fire']),
]
