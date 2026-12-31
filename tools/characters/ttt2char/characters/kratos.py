"""Kratos, from the player's own God of War Collection (PS3) disc image (guests/gow.py). This build's first step only
finds him in the image and writes what holds him to the log; his body and moves are read from it in the next build."""
NAME = 'Kratos'
SHORT_NAME = 'Kratos'
GUEST = 'gow'                 # (characters.game_of: 'guests')
CODE = 'krt'                  # his three-letter code in the pack (not a code TTT2 or another added fighter has)
SEX = 'male'
REVISION = 1

DONOR = 'lar'                 # until his own skeleton is read: a male skeleton of the same build
DONOR_ROW = 38

TEMPLATES = {'skin': ('alx.nud', 'MODEL_dummy', 0)}
TEMPLATE_TEXTURES = ['alx.nut']

OUTFITS = ('kra',)
WARDROBE = False
PRESETS = ()
BODY = (1.0, 1.0)
CAMERA = 1750

ART = {
    'bust': ('portrait', (500, 345, 145)),
    'body': ('portrait', (500, 345, 145)),
    'name': 'name',
    'costume': 'costume1',
}

MOVESET = {
    'name': '[KRATOS]',
    'bounds': {},
}

GUEST_MOVES = []   # (his own blows, Blades of Chaos included, once his animations are read: next build)
