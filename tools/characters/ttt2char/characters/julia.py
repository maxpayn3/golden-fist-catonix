"""Julia Chang from Tekken 3 (PlayStation, Europe: SCES-01237), a man-sized fighter made by the shared Tekken 3 converter.

Only numbers, rules and our own words live here; every byte of her model, textures, animations, moveset, voice,
pictures and the names of her command list is read from the player's own Tekken 3 disc image and Tekken Tag
Tournament 2 when the importer runs (tekken3/importer3.py). Unlike Gon's, this definition names her fighter by the
moveset id alone: her select-grid cell, costume slots, voice record, hit points past her joints, bounds, command list
and the donor's motion row are found in the player's two games at import (tekken3/roster3.py, importer3.own_points,
moveset3.Graft3.paired_bounds, commands3.py), so the same discs always make the same pack.
"""
NAME = 'Julia Chang'
SHORT_NAME = 'JULIA'          # her name on the 2D screens, cut from TTT2's own letters
TEKKEN3_CODE = 'julia'
CODE = 'jlc'                  # her three-letter code in the pack (not a code TTT2 or another added fighter has)
SEX = 'female'
REVISION = 1

# Jaycee: Julia herself in TTT2 (whose files keep Julia's code; the select screen's label is jc), her records and moves
# of the same commands
DONOR = 'jul'

TEKKEN3 = {'fid': 0x0A}       # her fighter id (her moveset is BNS 280 + fid); the rest is found (roster3.resolved)

# her materials (tekken3/body3.py), as Gon's: Alex's body material, and for the texels her textures leave out Alex's
# lizard head's alpha-tested one: (file name or (pack key, member), mesh, polygon)
TEMPLATES = {
    'skin': ('alx.nud', 'MODEL_dummy', 0),
    'skin_alpha': ((0xF5594F46, 2), 'alx_hed_rizard_head', 0),
}
TEMPLATE_TEXTURES = ['alx.nut']

# her first two Tekken 3 costumes as the costume chooser's outfits, codes no other fighter has
OUTFITS = ('jua', 'jub')

# no Customize wardrobe (TTT2's garments are not made for her body), no Tekken 7 preset outfits
WARDROBE = False
PRESETS = ()

# her pictures (convert/art.py) from Tekken 3 (tekken3/pictures3.py): (x, y of the eyes' middle, eyes to chin) in pixels
# of the portrait as pictures3 returns it
# (the face's place judged from the picture's outline and where its skin and dark parts are, as the checks on the
# player's phone printed them)
ART = {
    'bust': ('portrait', (335, 335, 205)),
    # (framings, as Gon's: the portraits are all the same size, a head and shoulders; the whole of it from the top of
    # the narrow window, and smaller where only the window's top shows)
    'body': ('portrait', (385, 221.3, 135)),
    'select': ('portrait', (365, 269, 165)),
    'name': 'name',
    'costume': 'costume1',
}

MOVESET = {
    'name': '[JULIA]',        # the moveset's name (in its header)
    'fid': 0x0A,
    'prefix': 'T3j',         # her moves' names' (the donor keeps the names of her own)
    'bounds': 'paired',      # Tekken 3 has none: her moves are bounds where the donor's of the same command are
    'learnt_requirements': True,    # (moveset3.LEARNT_RULES)
}

COMMANDS = 'auto'            # her whole Tekken 3 list, played through her moveset (tekken3/commands3.py)
