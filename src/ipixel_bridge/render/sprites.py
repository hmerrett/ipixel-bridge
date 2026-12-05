"""Small pixel-art sprites, drawn as text so they are easy to tweak.

Each sprite is a block of characters. '.' is transparent; every other character is looked up
in the palette. Digits 1-6 mark "light" pixels that animations can twinkle; when drawn
statically they take the colours in ``LIGHTS``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from typing import Optional

from PIL import Image

Colour = tuple[int, int, int]

PALETTE: dict[str, Colour] = {
    "G": (0, 120, 20),      # tree green
    "g": (40, 190, 60),     # light green
    "Y": (255, 190, 0),     # gold
    "y": (255, 240, 140),   # pale gold
    "R": (220, 0, 0),       # red
    "r": (120, 0, 0),       # dark red
    "W": (255, 255, 255),   # white
    "w": (150, 150, 160),   # grey
    "B": (0, 60, 255),      # blue
    "b": (130, 190, 255),   # ice blue
    "T": (110, 55, 10),     # trunk brown
    "N": (150, 80, 25),     # brown
    "n": (90, 45, 15),      # dark brown
    "O": (255, 110, 0),     # orange
    "K": (10, 10, 10),      # near black
    "S": (255, 190, 150),   # skin
    "P": (255, 90, 160),    # pink
    "C": (0, 220, 220),     # cyan
    "M": (200, 0, 200),     # magenta
}

LIGHTS: dict[str, Colour] = {
    "1": (255, 20, 20),
    "2": (255, 200, 0),
    "3": (40, 90, 255),
    "4": (255, 255, 255),
    "5": (255, 0, 200),
    "6": (0, 230, 120),
}


@dataclass(frozen=True)
class Sprite:
    art: str
    palette: dict[str, Colour] = field(default_factory=dict)

    @cached_property
    def rows(self) -> list[str]:
        rows = [r.strip() for r in self.art.strip("\n").splitlines()]
        rows = [r for r in rows if r]
        width = max(len(r) for r in rows)
        return [r.ljust(width, ".") for r in rows]

    @property
    def width(self) -> int:
        return len(self.rows[0])

    @property
    def height(self) -> int:
        return len(self.rows)

    def colour_of(self, char: str) -> Optional[Colour]:
        if char == ".":
            return None
        return self.palette.get(char) or PALETTE.get(char) or LIGHTS.get(char)

    def lights(self) -> list[tuple[int, int, str]]:
        """(x, y, slot) for every light pixel."""
        return [(x, y, c) for y, row in enumerate(self.rows) for x, c in enumerate(row) if c in LIGHTS]

    def image(self, lights: Optional[dict[str, Colour]] = None, flip: bool = False) -> Image.Image:
        img = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        px = img.load()
        for y, row in enumerate(self.rows):
            for x, char in enumerate(row):
                colour = (lights or {}).get(char) if char in LIGHTS else None
                colour = colour or self.colour_of(char)
                if colour is not None:
                    px[x, y] = (*colour, 255)
        return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if flip else img

    def draw(self, canvas: Image.Image, x: int, y: int, **kwargs) -> None:
        img = self.image(**kwargs)
        canvas.paste(img, (int(x), int(y)), img)


TREE = Sprite("""
......Y......
.....YYY.....
......G......
.....G1G.....
....GGGGG....
...G2GGG3G...
.....GGG.....
....G4GGG....
...GGGG1GG...
..G3GGGGG2G..
....GGGGG....
...G1GGG4G...
..GGGG2GGGG..
.G4GGGGGG3GG.
GGGG1GGGG2GGG
.....TTT.....
""")

SMALL_TREE = Sprite("""
...Y...
...G...
..G1G..
..GGG..
.G2GG3.
..GGG..
.G4GGG.
G1GG2GG
...T...
""")

SNOWMAN = Sprite("""
...KKKKK...
...KKKKK...
..KKKKKKK..
...WWWWW...
...WKWKW...
...WWOOW...
....WWW....
..RRRRRR...
...WWWRR...
..WWWKWRW..
.WWWWWWWWW.
.WWWWKWWWW.
.WWWWWWWWW.
.WWWWKWWWW.
..WWWWWWW..
...WWWWW...
""")

PRESENT = Sprite("""
...YY..YY...
....YYYY....
RRRRRYYRRRRR
RRRRRYYRRRRR
YYYYYYYYYYYY
RRRRRYYRRRRR
RRRRRYYRRRRR
RRRRRYYRRRRR
RRRRRYYRRRRR
RRRRRYYRRRRR
""")

BAUBLE = Sprite("""
....w....
...YYY...
..RRRRR..
.RWWRRRR.
RRWRRRRRR
RRRRRRRRR
RRRRRRRRR
RRRRRRRRr
.RRRRRRr.
..RRRrr..
""")

CANDY_CANE = Sprite("""
..WWRR..
.RRWWRR.
WW....WW
RR....RR
......WW
......RR
......WW
......RR
......WW
......RR
......WW
......RR
""")

HOLLY = Sprite("""
..GG.....GG..
.GGGG...GGGG.
GGGgGG.GGgGGG
.GGGGGRGGGGG.
..GGGRRRGGG..
.GGGGGRGGGGG.
GGGgGG.GGgGGG
.GGGG...GGGG.
..GG.....GG..
""")

BELL = Sprite("""
.....Y.....
....YYY....
...YYyYY...
...YyYYY...
..YYyYYYY..
..YyYYYYY..
..YYYYYYY..
.YYYYYYYYY.
YYYYYYYYYYY
....RRR....
.....R.....
""")

STAR = Sprite("""
.....Y.....
.....Y.....
....YYY....
YYYYYyYYYYY
.YYYyyyYYY.
..YYYyYYY..
...YYYYY...
..YYY.YYY..
..YY...YY..
.YY.....YY.
""")

ROBIN = Sprite("""
....NNN.....
...NNNNN....
..NKNNNNN...
.ONNNNNNNN..
..ROONNNNNn.
.RROOONNNNnn
.RROOONNNNNn
..ROOWNNNNn.
...WWWWNNn..
....WWWW....
.....Y.Y....
....YY.YY...
""")

PUDDING = Sprite("""
.....GRG....
......R.....
...WWWWWW...
..WWWWWWWW..
.WWNWWWNWWW.
.NNNWNNNWNN.
NNNNNNNNNNNN
NNKNNNNKNNNN
NNNNNKNNNNKN
.NNNNNNNNNN.
..NNNNNNNN..
""")

STOCKING = Sprite("""
.WWWWWW...
.WWWWWW...
.RRRRRR...
.RRRRRR...
.RRGRRR...
.RRRRRR...
.RRRRRR...
.RRRRRRR..
.RRRRRRRR.
RRRRRRRRRR
RRRRRRRRRR
.RRRRRRRR.
..RRRRRR..
""")

GINGERBREAD = Sprite("""
....NNN....
...NNNNN...
...NKNKN...
...NNNNN...
...NWWWN...
.NNNNNNNNN.
NNNNNWNNNNN
NN.NNNNN.NN
...NNWNN...
...NNNNN...
..NNN.NNN..
..NN...NN..
.NNN...NNN.
""")

SNOWFLAKE = Sprite("""
.....b.....
..b..b..b..
...b.b.b...
....bWb....
.b...W...b.
bbbbWWWbbbb
.b...W...b.
....bWb....
...b.b.b...
..b..b..b..
.....b.....
""")

SANTA_HAT = Sprite("""
.........WW.
.......RRWWW
......RRRRW.
.....RRRRR..
....RRRRRR..
...RRRRRRR..
..RRRRRRRR..
.WWWWWWWWWW.
WWWWWWWWWWWW
.WWWWWWWWWW.
""")

CRACKER = Sprite("""
YY..............YY
.YY.RRRRRRRRRR.YY.
.YRRRWRRRRRRWRRRY.
.YRRWRWRRRRWRWRRY.
.YRRRWRRRRRRWRRRY.
.YY.RRRRRRRRRR.YY.
YY..............YY
""")

REINDEER_FACE = Sprite("""
N.N......N.N
NNN......NNN
.N...NN...N.
..NNNNNNNN..
...NNNNNN...
..NKNNNNKN..
...NNNNNN...
...NNNNNN...
....NNNN....
....NRRN....
.....RR.....
""")

CANDLE = Sprite("""
...O...
..OYO..
..OYO..
...Y...
..WWW..
..WWW..
..WWW..
..WWW..
..WWW..
.GGRGG.
GGGGGGG
""")

WREATH = Sprite("""
....GGGGG....
..GGG1GGGGG..
.GGG.....G2G.
.G3.......GG.
GG.........GG
GG.........1G
GG.........GG
G2.........GG
.GG.......G3.
.GGG.....GGG.
..GGGRRRGGG..
....RRYRR....
...RR...RR...
""")

MITTEN = Sprite("""
..RRRRR...
.RRRRRRR..
.RRWRRWR..
.RRRRRRR.R
.RRWRRWRRR
.RRRRRRRRR
.RRRRRRRR.
.RRRRRRR..
.WWWWWWW..
.WWWWWWW..
""")

MOON = Sprite("""
..yyy..
.yyy...
yyy....
yyy....
yyy....
.yyy...
..yyy..
""")

HOUSE = Sprite("""
.......ww.....
.......ww.....
....WWWWWW....
...WWWWWWWW...
..WWWWWWWWWW..
.WWWWWWWWWWWW.
WWWWWWWWWWWWWW
.nnnnnnnnnnnn.
.nYYnnnnnnYYn.
.nYYnnNNnnYYn.
.nnnnnNNnnnnn.
.nnnnnNNnnnnn.
""")

# Santa in his sleigh, facing right, and two gallop frames of a reindeer.
SLEIGH = Sprite("""
.....RRW......
....RRRRR.....
.....SSS......
....WWWWW.....
NN.RRRRRR.Y...
NNNRRRRRRYYYY.
NNRRRRRRRRRRY.
.YRRRRRRRRRY..
..YYYYYYYYYY..
.Y..........YY
""")

REINDEER_A = Sprite("""
........n.n
.........nn
........NNN
.......NNNR
NNNNNNNNN..
NNNNNNNNN..
.NNNNNNN...
.N.N..N.N..
N...N.N..N.
""")

REINDEER_B = Sprite("""
........n.n
.........nn
........NNN
.......NNNR
NNNNNNNNN..
NNNNNNNNN..
.NNNNNNN...
..NN..NN...
..N.N.N.N..
""")

ICONS: dict[str, Sprite] = {
    "tree": TREE,
    "small_tree": SMALL_TREE,
    "snowman": SNOWMAN,
    "present": PRESENT,
    "bauble": BAUBLE,
    "candy_cane": CANDY_CANE,
    "holly": HOLLY,
    "bell": BELL,
    "star": STAR,
    "robin": ROBIN,
    "pudding": PUDDING,
    "stocking": STOCKING,
    "gingerbread": GINGERBREAD,
    "snowflake": SNOWFLAKE,
    "santa_hat": SANTA_HAT,
    "cracker": CRACKER,
    "reindeer": REINDEER_FACE,
    "candle": CANDLE,
    "wreath": WREATH,
    "mitten": MITTEN,
    "moon": MOON,
    "house": HOUSE,
    "sleigh": SLEIGH,
}
