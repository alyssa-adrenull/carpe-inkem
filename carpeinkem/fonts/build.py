"""Makes the font files in this folder, except for Inter's. Only needed to add a font, which then goes in
lettering.py and on the Credits page too, or for a newer version of one.

    pip install fonttools brotli && python carpeinkem/fonts/build.py

Each font is fetched from Google Fonts, cut down to its three weights and to the letters that calendars need, and
resized to look as big as Inter and sit at the same height on the line. That way every page and every picture made for
Inter also works with the rest. Their licenses allow changed versions, as long as the font has no "Reserved Font Name".
"""
import io
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

HERE = Path(__file__).parent
FROM = "https://raw.githubusercontent.com/google/fonts/COMMIT/ofl/"
COMMIT = "main"
WEIGHTS = {"Regular": 400, "SemiBold": 600, "Bold": 700}
# The name of our files, the folder at Google Fonts, and its one file for every weight with what to set besides the
# weight, or a file for each weight.
FONTS = {
    "Nunito": ("nunito", "Nunito[wght].ttf", {}),
    "Atkinson": ("atkinsonhyperlegiblenext", "AtkinsonHyperlegibleNext[wght].ttf", {}),
    "Literata": ("literata", "Literata[opsz,wght].ttf", {"opsz": 14}),
    "Fraunces": ("fraunces", "Fraunces[SOFT,WONK,opsz,wght].ttf", {"opsz": 20, "SOFT": 50, "WONK": 0}),
    "Playpen": ("playpensans", "PlaypenSans[wght].ttf", {}),
    "Caveat": ("caveat", "Caveat[wght].ttf", {}),
    "Courier": ("courierprime", {400: "CourierPrime-Regular.ttf", 600: "CourierPrime-Bold.ttf", 700: "CourierPrime-Bold.ttf"}, {}),
}
LETTERS = [*range(0x20, 0x250), *range(0x2B0, 0x530), *range(0x1E00, 0x2000), *range(0x2000, 0x2070), *range(0x20A0, 0x20C1),
           0x2116, 0x2122, *range(0x2190, 0x2194), 0x2212, 0x2248, 0x2260, 0x2264, 0x2265, 0x2713]
SAMPLE = "Dinner with the neighbors, Saturday 14 March at 6:30 pm. Dentist, library books and swimming lessons"


def fetch(folder: str, name: str) -> bytes:
    with urllib.request.urlopen(FROM.replace("COMMIT", COMMIT) + folder + "/" + urllib.parse.quote(name)) as answer:
        return answer.read()


def measure(font: TTFont) -> tuple[float, float]:
    """How tall an x is and how wide a usual line is, for a font size of 1."""
    shapes, letters, em = font.getGlyphSet(), font.getBestCmap(), font["head"].unitsPerEm
    return font["OS/2"].sxHeight / em, sum(shapes[letters[ord(c)]].width for c in SAMPLE) / em / len(SAMPLE)


def resize(font: TTFont, like: TTFont) -> float:
    """Match the height of an x, unless lines would get wider than Inter's. A typewriter's always would, so they may be a bit.
    Quick handwriting has a tiny x and long tails, so it isn't matched all the way, or lines would touch.
    Changing what the font's units are measured against does it, without touching a letter."""
    (tall, wide), (x, w) = measure(like), measure(font)
    scale = min(tall / x, max(wide / w, .9), 1.2)
    em = font["head"].unitsPerEm = round(font["head"].unitsPerEm / scale)
    line, os2 = font["hhea"], font["OS/2"]
    up, down = (round(v / like["head"].unitsPerEm * em) for v in (like["hhea"].ascent, like["hhea"].descent))
    line.ascent, line.descent, line.lineGap = up, down, 0
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = up, down, 0
    os2.fsSelection |= 1 << 7  # so Windows goes by these too
    return scale


def note_letters() -> None:
    """The first and last of each run of characters a font has, for lettering.py."""
    found = {}
    for name in FONTS:
        spans = []
        for c in sorted(TTFont(HERE / f"{name}-Regular.ttf").getBestCmap()):
            if spans and spans[-1][1] == c - 1:
                spans[-1][1] = c
            else:
                spans.append([c, c])
        found[name] = spans
    (HERE / "letters.json").write_text("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in found.items()) + "\n}\n")


def pack() -> None:
    """The same files for web pages, where a smaller download counts. Inter's too."""
    for path in sorted(p for weight in WEIGHTS for p in HERE.glob(f"*-{weight}.[ot]tf")):
        font = TTFont(path)
        font.flavor = "woff2"
        font.save(path.with_suffix(".woff2"))


def main(only: list[str]) -> None:
    """All of them, or just the ones that are named."""
    for name, (folder, files, rest) in FONTS.items():
        if only and name not in only:
            continue
        (HERE / f"LICENSE-{name}.txt").write_bytes(fetch(folder, "OFL.txt"))
        for weight, number in WEIGHTS.items():
            if isinstance(files, dict):
                font = TTFont(io.BytesIO(fetch(folder, files[number])))
            else:
                font = instantiateVariableFont(TTFont(io.BytesIO(fetch(folder, files))), {"wght": number, **rest})
            options = Options(hinting=False, name_IDs=["*"], notdef_outline=True, drop_tables=["DSIG", "meta", "STAT"])
            options.layout_features = ["ccmp", "kern", "liga", "locl", "mark", "mkmk"]  # no spare versions of letters, which make files large
            cut = Subsetter(options)
            cut.populate(unicodes=LETTERS)
            cut.subset(font)
            font["OS/2"].usWeightClass = number
            scale = resize(font, TTFont(HERE / f"Inter-{weight}.otf"))
            path = HERE / f"{name}-{weight}.ttf"
            font.save(path)
            print(f"{path.name}: {path.stat().st_size // 1024} KB, {scale:.2f} times the size, {len(font.getBestCmap())} letters")


if __name__ == "__main__":
    main(sys.argv[1:])
    note_letters()
    pack()
