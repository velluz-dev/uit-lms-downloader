"""Make a UIT-teal copy of the Sun Valley ttk theme (sv-ttk, MIT licence).
Blue accent pixels in the sprite sheets are shifted to the UIT logo teal;
grey pixels are left alone."""
import colorsys, shutil, sys
from pathlib import Path
from PIL import Image
import sv_ttk

SRC = Path(sv_ttk.__file__).parent
DST = Path(sys.argv[1])
shutil.rmtree(DST, ignore_errors=True)
shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("__pycache__", "*.py", "py.typed"))
lic = next(Path(SRC.parent).glob("sv_ttk-*.dist-info/licenses/LICENSE"))
shutil.copy(lic, DST / "LICENSE-sv-ttk.txt")

TEAL_H = 185 / 360          # UIT logo teal #0E7C86 hue
def recolor(path, light_scale, sat_scale=0.85):
    im = Image.open(path).convert("RGBA")
    px = im.load()
    n = 0
    for y in range(im.height):
        for x in range(im.width):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            if s > 0.18 and 0.50 <= h <= 0.72:          # blue-ish accent pixel
                nr, ng, nb = colorsys.hls_to_rgb(TEAL_H, min(1, l * light_scale), s * sat_scale)
                px[x, y] = (round(nr * 255), round(ng * 255), round(nb * 255), a)
                n += 1
    im.save(path)
    return n

print("light pixels:", recolor(DST / "theme/spritesheet_light.png", 0.82))
print("dark pixels:", recolor(DST / "theme/spritesheet_dark.png", 0.52, 0.75))

subs = {"light.tcl": {"#005fb8": "#0e7c86", "#2f60d8": "#0e7c86", "#c1d8ee": "#c4e3e5"},
        "dark.tcl":  {"#57c8ff": "#3fb3ba", "#2f60d8": "#0e7c86", "#25536a": "#d0ecee",
                  '-anchor center -foreground "#000000"': '-anchor center -foreground "#ffffff"',
                  'selected "#000000"': 'selected "#ffffff"'}}
for fn, m in subs.items():
    p = DST / "theme" / fn
    t = p.read_text()
    for a, b in m.items():
        assert a in t, (fn, a)
        t = t.replace(a, b)
    p.write_text(t)
print("done ->", DST)
