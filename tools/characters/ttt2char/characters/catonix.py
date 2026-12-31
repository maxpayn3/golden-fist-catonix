"""CATONIX, the channel's own cat: no fighter of any other game. His body, his fish, his milk, his voice and his pictures
are the project's own (own/); his skeleton, materials, moveset and most of his clips are made on the player's machine
from the player's own Tekken Tag Tournament 2, his donor's (own/importer.py)."""
NAME = 'CATONIX'
SHORT_NAME = 'CATONIX'        # his name on the 2D screens, cut from TTT2's own letters
OWN = 'catonix'               # (he needs no other game: characters.game_of)
CODE = 'ctx'                  # his three-letter code in the pack (not a code TTT2 or another added fighter has)
SEX = 'male'
REVISION = 1

# Alex: a small dinosaur with a tail on the same bones; a man's moves (Gon's donor too)
DONOR = 'alx'
DONOR_ROW = 51

# his material, as Gon's: Alex's body's
TEMPLATES = {'skin': ('alx.nud', 'MODEL_dummy', 0)}
TEMPLATE_TEXTURES = ['alx.nut']

# the white cat of the logo, and an orange one: the costume chooser's outfits, codes no other fighter has
OUTFITS = ('cxa', 'cxb')
WARDROBE = False
PRESETS = ()

# his body against a man's: his hurt and push spheres' radii (he is short and round), their heights; his height in mm for
# the port's cameras (title/giant_body.cpp, title/fight_camera.cpp)
BODY = (0.8, 0.6)
CAMERA = 1400

# his pictures (own/*.png, tools/characters/make_catonix_pictures.py): (x, y, eyes to chin) in pixels of the portrait. His
# head is as wide as a man's shoulders: the lengths are longer than his face's, so that his ears and cheeks show
ART = {
    'bust': ('portrait', (500, 345, 145)),
    'body': ('portrait', (500, 200, 117)),
    'name': 'name',
    'costume': 'costume1',
}

MOVESET = {
    'name': '[CATONIX]',      # the moveset's name (in its header)
    'bounds': {},
}

# how strong he is where nobody else is fighting on another phone (title/cat_power.cpp; character.ini): his hits do so
# many times their damage, what hits him does so little of its own, and drinking his milk (own/moves.MILK, over the frames
# he drinks) gives him so much health back; a full bar is 180. In a match between two phones all of it is off: there he
# fights as his donor does
POWER = {'strength': 3.0, 'armour': 0.4, 'heal': 90}
