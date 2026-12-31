"""Gun Jack from Tekken 3 (PlayStation, Europe: SCES-01237), a man-sized fighter made by the shared Tekken 3 converter.

Only numbers, rules and our own words live here; every byte of his model, textures, animations, moveset, voice,
pictures and the names of his command list is read from the player's own Tekken 3 disc image and Tekken Tag
Tournament 2 when the importer runs (tekken3/importer3.py). Unlike Gon's, this definition names his fighter by the
moveset id alone: his select-grid cell, costume slots, voice record, hit points past his joints, bounds, command list
and the donor's motion row are found in the player's two games at import (tekken3/roster3.py, importer3.own_points,
moveset3.Graft3.paired_bounds, commands3.py), so the same discs always make the same pack.
"""
NAME = 'Gun Jack'
SHORT_NAME = 'GUN JACK'       # his name on the 2D screens, cut from TTT2's own letters
TEKKEN3_CODE = 'gun_jack'
CODE = 'gjk'                  # his three-letter code in the pack (not a code TTT2 or another added fighter has)
SEX = 'male'
REVISION = 2                  # his pictures: his face looks to the left, over the frame's edge until now (2)

# Jack-6: a Jack's build, records and moves of the same commands
DONOR = 'jac'

TEKKEN3 = {'fid': 0x10}       # his fighter id (his moveset is BNS 280 + fid); the rest is found (roster3.resolved)

# his materials (tekken3/body3.py), as Gon's: Alex's body material, and for the texels his textures leave out Alex's
# lizard head's alpha-tested one: (file name or (pack key, member), mesh, polygon)
TEMPLATES = {
    'skin': ('alx.nud', 'MODEL_dummy', 0),
    'skin_alpha': ((0xF5594F46, 2), 'alx_hed_rizard_head', 0),
}
TEMPLATE_TEXTURES = ['alx.nut']

# his first two Tekken 3 costumes as the costume chooser's outfits, codes no other fighter has
OUTFITS = ('gja', 'gjb')

# no Customize wardrobe (TTT2's garments are not made for his body), no Tekken 7 preset outfits
WARDROBE = False
PRESETS = ()

# his name call on the select screen: the last word of TTT2's own call of Prototype Jack (convert/namecall.py: needs
# TTT2 only; no announcer's call has "Gun") [not heard yet]
NAME_CALL_JOIN = {'words': [('pja', 'last')], 'crossfade': 0.015}

# his pictures (convert/art.py) from Tekken 3 (tekken3/pictures3.py): (x, y of the eyes' middle, eyes to chin) in pixels
# of the portrait as pictures3 returns it
# (measured on the player's phone, build 24's VS and select screens: he looks to the left, his head from about 62 to 600
# across and 35 to 650 down, the near eye at 284, 347, the far one at the face's edge. His head is what is centred, not
# his eyes)
ART = {
    'bust': ('portrait', (315, 350, 280)),
    # (the sizes as Gon's: the portraits are all the same size, a head and shoulders; the whole of it from the top of
    # the narrow window, and smaller where only the window's top shows)
    'body': ('portrait', (325, 221.3, 135)),
    'select': ('portrait', (315, 269, 165)),
    'name': 'name',
    'costume': 'costume1',
}

MOVESET = {
    'name': '[GUNJACK]',        # the moveset's name (in its header)
    'fid': 0x10,
    'prefix': 'T3g',         # his moves' names' (the donor keeps the names of his own)
    'bounds': 'paired',      # Tekken 3 has none: his moves are bounds where the donor's of the same command are
    'learnt_requirements': True,    # (moveset3.LEARNT_RULES)
}

COMMANDS = 'auto'            # his whole Tekken 3 list, played through his moveset (tekken3/commands3.py)
