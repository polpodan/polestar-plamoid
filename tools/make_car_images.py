#!/usr/bin/env python3
"""Génère plasmoid/contents/images/cars/<modèle>_<couleur>.jpg (développement seulement).

- Polestar 2 : la photo polestar_car.jpg, dont seule la peinture est recolorée.
- Polestar 1, 3, 4 et 5 : illustrations originales, à la même échelle que la photo.

Dépendances : numpy, Pillow et rsvg-convert.
COLORS et PALETTES doivent correspondre à main.qml (vérifié par les tests).
"""
import io
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

IMAGES = Path(__file__).resolve().parent.parent / "plasmoid/contents/images"
W, H = 600, 386

# Teintes officielles de Polestar. Sources (décembre 2026) :
# - pastilles des configurateurs de polestar.com : snow, vapour, magnesium, jupiter,
#   krypton, electron, storm, space ;
# - brochure Polestar 2 2021 : midnight, thunder, void ;
# - estimées sur des images officielles (configurateur, modèles réduits) : dune, osmium,
#   gold (pas de pastille) et moon (pastille olive, loin de la vraie peinture).
# « storm_dark » est le Storm des Polestar 3 et 5, plus foncé que celui des 2 et 4.
COLORS = {
    "snow":       "#EFEFEF",
    "vapour":     "#DADCDE",
    "magnesium":  "#BFC2C3",
    "moon":       "#7D7064",
    "dune":       "#DAD4CB",
    "jupiter":    "#D3C8C9",
    "gold":       "#C8A760",
    "krypton":    "#848C7D",
    "electron":   "#B1BDC7",
    "storm":      "#6F747A",
    "storm_dark": "#454D51",
    "thunder":    "#525458",
    "osmium":     "#464C51",
    "midnight":   "#1F3548",
    "space":      "#000000",
    "void":       "#050506",
}
# Couleurs offertes par modèle, toutes années confondues.
PALETTES = {
    "1": ["snow", "magnesium", "osmium", "midnight", "space", "gold"],
    "2": ["snow", "vapour", "magnesium", "moon", "dune", "jupiter", "storm", "thunder", "midnight", "space", "void"],
    "3": ["snow", "magnesium", "jupiter", "krypton", "storm_dark", "thunder", "midnight", "space"],
    "4": ["snow", "magnesium", "electron", "gold", "storm", "space"],
    "5": ["snow", "magnesium", "storm_dark", "space"],
}


def paint(color):
    """Un noir pur effacerait les formes : on garde un minimum de lumière."""
    return "#" + "".join(f"{max(int(color[i:i + 2], 16), 0x14):02x}" for i in (1, 3, 5))


# ─── Polestar 2 : photo ───────────────────────────────────────────────────────
# Contours relevés sur deux agrandissements 6× (origines 80,160 et 285,160).
def _l(*pts): return [(80 + x / 6, 160 + y / 6) for x, y in pts]
def _r(*pts): return [(285 + x / 6, 160 + y / 6) for x, y in pts]


PAINT = (
    _l((60, 668), (66, 600), (62, 480), (75, 425), (135, 385), (300, 310), (450, 275), (645, 256), (690, 288),
       (790, 303), (870, 293), (872, 262), (890, 240), (915, 233), (945, 245), (960, 292), (1230, 292))
    + _r((150, 290), (500, 275), (610, 240), (690, 212), (690, 172), (660, 138), (500, 93), (220, 88), (0, 90))
    + _l((1075, 100), (1060, 98), (1130, 65), (1230, 54))
    + _r((90, 49), (300, 46), (520, 58), (528, 47), (590, 47), (605, 78), (820, 143), (1040, 230), (1120, 234),
         (1168, 260), (1175, 298), (1020, 306), (1075, 402), (1170, 398), (1175, 440), (1214, 460), (1214, 490),
         (1205, 560), (1140, 578), (1110, 610), (990, 630), (960, 540), (900, 480), (820, 440), (740, 438),
         (650, 473), (580, 538), (540, 610), (520, 690), (110, 668), (0, 672))
    + _l((700, 680), (680, 600), (620, 520), (540, 465), (440, 440), (360, 458), (280, 520), (235, 600), (215, 690))
)
HEADLIGHT = _l((78, 432), (140, 404), (302, 398), (200, 492), (110, 490))


def rgb(color): return np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)]) / 255


def photo(color):
    src = Image.open(IMAGES / "polestar_car.jpg").convert("RGB")
    k = 8
    mask = Image.new("L", (W * k, H * k), 0)
    draw = ImageDraw.Draw(mask)
    draw.polygon([(x * k, y * k) for x, y in PAINT], fill=255)
    draw.polygon([(x * k, y * k) for x, y in HEADLIGHT], fill=0)
    mask = mask.resize((W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.4))
    m = np.asarray(mask)[..., None] / 255

    a = np.asarray(src) / 255
    lum = a @ [0.299, 0.587, 0.114]
    ratio = (lum / np.median(lum[m[..., 0] > 0.99]))[..., None]  # 1 = peinture moyenne de la photo
    c = rgb(color)
    light = c.mean()
    gamma = 0.6 if light > 0.7 else 1.0                # le blanc garde des ombres douces
    shine = np.clip(ratio - 1, 0, 0.35) * 0.45 * (1 - light)  # reflets visibles sur les teintes foncées
    painted = np.clip(c * np.minimum(ratio, 1.08 if light > 0.5 else 1.3) ** gamma + shine, 0, 1)
    out = a * (1 - m) + painted * m
    return Image.fromarray((out * 255 + 0.5).astype("uint8"))


# ─── Illustrations ────────────────────────────────────────────────────────────
# Coordonnées en mm, avant à gauche, y = hauteur au-dessus du sol.
# Un point (x, y, 1) est un coin ; les autres sont lissés.
CARS = {
    "1": dict(
        length=4585, wheels=(870, 3612), r=345, sill=290, belt=880,
        body=[(90, 230, 1), (30, 330), (10, 480), (25, 620), (110, 700), (420, 800), (900, 885), (1430, 945, 1),
              (1750, 1130), (2080, 1275), (2450, 1345), (2800, 1335), (3200, 1245), (3600, 1105), (3880, 1010),
              (4200, 985), (4500, 965, 1), (4545, 850), (4585, 640), (4570, 450), (4480, 260, 1)],
        roof=[(1430, 945, 1), (1750, 1130), (2080, 1275), (2450, 1345), (2800, 1335), (3200, 1245), (3600, 1105),
              (3300, 1175), (2900, 1250), (2450, 1268), (2140, 1215), (1830, 1070), (1640, 938, 1)],
        glass=[(1690, 935, 1), (1880, 1070), (2170, 1200), (2480, 1245), (2850, 1225), (3150, 1130), (3290, 1010, 1),
               (3200, 965), (2600, 940)],
        pillars=[(2830, 1240, 2790, 935)],
        doors=[[(1560, 930), (1530, 700), (1590, 340)], [(2830, 930), (2850, 700), (2720, 340)]],
        handles=[(2480, 805)], mirror=(1800, 945),
        head=[(60, 690, 1), (330, 735, 1), (420, 700, 1), (250, 640, 1), (60, 620, 1)],
        tail=[(4270, 900, 1), (4535, 880, 1), (4550, 780, 1), (4480, 780, 1), (4470, 840, 1), (4290, 855, 1)],
    ),
    "3": dict(
        length=4900, wheels=(890, 3875), r=385, sill=430, belt=1010,
        body=[(120, 270, 1), (45, 400), (15, 600), (20, 780), (90, 880), (420, 980), (900, 1050), (1330, 1095, 1),
              (1650, 1290), (1980, 1470), (2350, 1580), (2800, 1614), (3400, 1590), (4000, 1520), (4560, 1420, 1),
              (4660, 1200), (4760, 1070), (4880, 960), (4895, 700), (4860, 480), (4740, 300, 1)],
        roof=[],
        glass=[(1560, 1085, 1), (1800, 1260), (2080, 1420), (2420, 1510), (2850, 1540), (3400, 1510), (3900, 1420),
               (4290, 1290, 1), (4150, 1190), (3800, 1115), (2700, 1080)],
        pillars=[(2730, 1550, 2790, 1070), (3700, 1480, 3860, 1110)],
        doors=[[(1530, 1080), (1480, 850), (1500, 440)], [(2790, 1080), (2800, 800), (2780, 440)],
               [(3850, 1120), (3830, 980), (3620, 860)]],
        handles=[(2430, 960), (3480, 985)], mirror=(1720, 1100),
        head=[(35, 860, 1), (360, 925, 1), (430, 890, 1), (250, 850, 1), (190, 760, 1), (120, 760, 1), (130, 820, 1),
              (30, 800, 1)],
        tail=[(4560, 1030, 1), (4800, 1035, 1), (4892, 960, 1), (4895, 860, 1), (4850, 860, 1), (4830, 970, 1),
              (4580, 985, 1)],
    ),
    "4": dict(
        length=4840, wheels=(880, 3879), r=380, sill=390, belt=955,
        body=[(120, 250, 1), (40, 380), (10, 560), (15, 720), (90, 820), (400, 915), (820, 985), (1200, 1035, 1),
              (1550, 1245), (1900, 1420), (2300, 1515), (2700, 1534), (3200, 1505), (3700, 1410), (4200, 1260),
              (4660, 1100, 1), (4760, 1000), (4825, 830), (4835, 620), (4800, 420), (4690, 290, 1)],
        roof=[],
        glass=[(1440, 1030, 1), (1720, 1220), (2020, 1370), (2350, 1445), (2750, 1460), (3200, 1425), (3650, 1320),
               (4050, 1170, 1), (3850, 1080), (3400, 1040), (2500, 1025)],
        pillars=[(2640, 1470, 2720, 1020), (3560, 1360, 3740, 1050)],
        doors=[[(1430, 1020), (1400, 800), (1440, 400)], [(2720, 1020), (2740, 760), (2710, 400)],
               [(3800, 1070), (3790, 930), (3600, 810)]],
        handles=[(2370, 895), (3420, 915)], mirror=(1620, 1045),
        head=[(35, 800, 1), (380, 860, 1), (420, 830, 1), (240, 800, 1), (180, 700, 1), (120, 700, 1), (120, 765, 1),
              (25, 750, 1)],
        tail=[(4500, 985, 1), (4775, 985, 1), (4815, 860, 1), (4775, 860, 1), (4745, 945, 1), (4510, 950, 1)],
    ),
    "5": dict(
        length=5087, wheels=(900, 3954), r=380, sill=330, belt=880,
        body=[(120, 220, 1), (40, 330), (10, 480), (20, 620), (110, 710), (450, 810), (900, 890), (1330, 940, 1),
              (1720, 1140), (2120, 1315), (2550, 1410), (2950, 1425), (3400, 1380), (3900, 1260), (4400, 1110),
              (4960, 975, 1), (5030, 860), (5080, 680), (5075, 500), (4950, 270, 1)],
        roof=[],
        glass=[(1580, 930, 1), (1880, 1100), (2220, 1255), (2600, 1335), (2980, 1348), (3400, 1300), (3850, 1165),
               (4120, 1040, 1), (3900, 975), (3300, 945), (2500, 930)],
        pillars=[(2780, 1355, 2840, 930), (3650, 1250, 3820, 960)],
        doors=[[(1560, 925), (1520, 720), (1560, 340)], [(2840, 930), (2860, 700), (2830, 340)],
               [(3880, 970), (3860, 850), (3660, 720)]],
        handles=[(2480, 805), (3520, 825)], mirror=(1760, 940),
        head=[(45, 700, 1), (400, 760, 1), (450, 725, 1), (260, 700, 1), (200, 610, 1), (140, 610, 1), (140, 665, 1),
              (35, 650, 1)],
        tail=[(4700, 910, 1), (5000, 900, 1), (5055, 780, 1), (5010, 780, 1), (4975, 860, 1), (4710, 875, 1)],
    ),
}
SCALE = 397 / 4606  # échelle de la photo de la Polestar 2
GROUND = 303


def smooth(pts, closed=False):
    """Courbe Catmull-Rom → Bézier ; un coin garde des tangentes nulles."""
    p = [(q[0], q[1], len(q) > 2) for q in pts]
    n = len(p)
    d = [f"M{p[0][0]},{p[0][1]}"]
    for i in range(n if closed else n - 1):
        a, b = p[i], p[(i + 1) % n]
        prev = p[i - 1] if closed or i else a
        nxt = p[(i + 2) % n] if closed or i + 2 < n else b
        def ctrl(q, before, after, sign):
            if q[2]:
                return q[0], q[1]
            return q[0] + sign * (after[0] - before[0]) / 6, q[1] + sign * (after[1] - before[1]) / 6
        c1, c2 = ctrl(a, prev, b, 1), ctrl(b, a, nxt, -1)
        d.append(f"C{c1[0]:.0f},{c1[1]:.0f} {c2[0]:.0f},{c2[1]:.0f} {b[0]},{b[1]}")
    return " ".join(d) + ("Z" if closed else "")


def wheel(x, r):
    rim = r * 0.77
    spokes = "".join(
        f'<g transform="rotate({i * 72})"><path d="M-26,40 L-78,{rim * .95:.0f} L-28,{rim * .97:.0f} L0,95 L28,{rim * .97:.0f} '
        f'L78,{rim * .95:.0f} L26,40Z" fill="url(#rim)"/></g>' for i in range(5))
    return (f'<g transform="translate({x},{r})"><circle r="{r}" fill="#17181a"/>'
            f'<circle r="{r * .9:.0f}" fill="none" stroke="#2a2c2f" stroke-width="8"/>'
            f'<circle r="{rim:.0f}" fill="#0c0d0e"/><circle r="{rim * .62:.0f}" fill="#34373a"/>'
            f'<circle r="{rim * .3:.0f}" fill="#1a1b1d"/>{spokes}'
            f'<circle r="{rim:.0f}" fill="none" stroke="#a9adb1" stroke-width="11"/>'
            f'<circle r="48" fill="#3a3d40"/></g>')


def illustration(model, color):
    m = CARS[model]
    c, light = color, rgb(color).mean()
    hi, lo = (0.55 if light > 0.3 else 0.30), (0.16 if light > 0.7 else 0.34)
    line = 'fill="none" stroke="#000" stroke-opacity="%s" stroke-width="%d" stroke-linecap="round"'
    length, r, sill, belt = m["length"], m["r"], m["sill"], m["belt"]
    x1, x2 = m["wheels"]
    arch = r + 62
    top = max(p[1] for p in m["body"])
    body = smooth(m["body"]) + "Z"
    holes = "".join(f'<circle cx="{x}" cy="{r}" r="{arch}" fill="#000"/>' for x in (x1, x2))
    # Bas de caisse noir : plus haut au centre qu'aux extrémités
    lower = (f"M-50,0 L-50,{sill - 60} L{x1 - arch},{sill - 30} L{x1 + arch},{sill} L{x2 - arch},{sill} "
             f"L{x2 + arch},{sill} L{length + 50},{sill + 40} L{length + 50},0Z")
    mx, my = m["mirror"]
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W * 2}" height="{H * 2}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fbfbfb"/>
  <stop offset=".72" stop-color="#f9f9f9"/><stop offset="1" stop-color="#fdfdfd"/></linearGradient>
 <linearGradient id="shade" gradientUnits="userSpaceOnUse" x1="0" y1="{top}" x2="0" y2="{sill - 60}">
  <stop offset="0" stop-color="#fff" stop-opacity="{hi * .7}"/>
  <stop offset="{(top - belt - 60) / (top - sill + 60):.2f}" stop-color="#fff" stop-opacity="{hi * .45}"/>
  <stop offset="{(top - belt + 60) / (top - sill + 60):.2f}" stop-color="#fff" stop-opacity="{hi * .15}"/>
  <stop offset="{(top - belt + 190) / (top - sill + 60):.2f}" stop-color="#000" stop-opacity="{lo * .75}"/>
  <stop offset=".8" stop-color="#fff" stop-opacity="{hi * .12}"/>
  <stop offset="1" stop-color="#000" stop-opacity="{lo}"/></linearGradient>
 <linearGradient id="ends" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="{length}" y2="0">
  <stop offset="0" stop-color="#000" stop-opacity="{lo}"/><stop offset=".09" stop-color="#000" stop-opacity="0"/>
  <stop offset=".9" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity="{lo}"/></linearGradient>
 <linearGradient id="glass" gradientUnits="userSpaceOnUse" x1="1500" y1="{top}" x2="2100" y2="{belt}">
  <stop offset="0" stop-color="#7d848b"/><stop offset=".55" stop-color="#3a3f45"/><stop offset="1" stop-color="#22252a"/></linearGradient>
 <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8d9195"/>
  <stop offset="1" stop-color="#e3e5e7"/></linearGradient>
 <filter id="blur" x="-30%" y="-200%" width="160%" height="500%"><feGaussianBlur stdDeviation="55 28"/></filter>
 <filter id="soft" x="-10%" y="-50%" width="120%" height="200%"><feGaussianBlur stdDeviation="16"/></filter>
 <clipPath id="body"><path d="{body}"/></clipPath>
 <mask id="paint" maskUnits="userSpaceOnUse" x="-100" y="-100" width="5400" height="2000">
  <path d="{body}" fill="#fff"/><path d="{lower}" fill="#000"/>{holes}</mask>
</defs>
<rect width="{W}" height="{H}" fill="url(#bg)"/>
<g transform="translate({(W - length * SCALE) / 2:.2f},{GROUND}) scale({SCALE:.5f},{-SCALE:.5f})">
 <ellipse cx="{length / 2}" cy="5" rx="{length / 2 - 80}" ry="60" fill="#000" opacity=".55" filter="url(#blur)"/>
 <path d="{body}" fill="#232527"/>
 <g clip-path="url(#body)">{''.join(f'<circle cx="{x}" cy="{r}" r="{r + 25}" fill="#0b0c0d"/>' for x in (x1, x2))}</g>
 <g mask="url(#paint)">
  <path d="{body}" fill="{c}"/><path d="{body}" fill="url(#shade)"/><path d="{body}" fill="url(#ends)"/>
  <path d="M150,{belt - 95} C900,{belt - 5} 1500,{belt - 20} {length / 2},{belt - 30} S{length - 700},{belt + 20} {length - 60},{belt - 10}"
   fill="none" stroke="#fff" stroke-opacity="{hi * .7}" stroke-width="24" filter="url(#soft)"/>
  <path d="M{x1 + arch + 60},{sill + 90} C{length * .45},{sill + 190} {length * .6},{sill + 170} {x2 - arch - 40},{sill + 120}"
   fill="none" stroke="#000" stroke-opacity="{lo * .9}" stroke-width="26" filter="url(#soft)"/>
  {''.join(f'<path d="{smooth(d)}" {line % (.6, 9)}/>' for d in m["doors"])}
  {''.join(f'<circle cx="{x}" cy="{r}" r="{arch + 14}" {line % (.25, 14)}/>' for x in (x1, x2))}
  <path d="{body}" {line % (.35, 14)}/>
 </g>
 {f'<path d="{smooth(m["roof"], True)}" fill="#1b1d20"/>' if m["roof"] else ''}
 <path d="{smooth(m["glass"], True)}" fill="url(#glass)" stroke="#121315" stroke-width="34" stroke-linejoin="round"/>
 {''.join(f'<path d="M{a},{b} L{d},{e}" stroke="#121315" stroke-width="62"/>' for a, b, d, e in m["pillars"])}
 {''.join(f'<rect x="{x}" y="{y}" width="215" height="34" rx="17" fill="{c}" stroke="#000" stroke-opacity=".55" stroke-width="9"/>' for x, y in m["handles"])}
 <path d="M{mx + 30},{my - 35} h70 l20,45 h-80Z" fill="#17181a"/>
 <path d="M{mx - 45},{my + 10} q0,95 90,105 q95,5 100,-105Z" fill="{c}" stroke="#000" stroke-opacity=".5" stroke-width="9"/>
 <g clip-path="url(#body)">
  <path d="{smooth(m["head"], True)}" fill="#f4f7fa" stroke="#17181a" stroke-width="26" stroke-linejoin="round"/>
  <path d="{smooth(m["tail"], True)}" fill="#e0162b" stroke="#3a0a10" stroke-width="16" stroke-linejoin="round"/>
 </g>
 {wheel(x1, r)}{wheel(x2, r)}
</g></svg>'''
    png = subprocess.run(["rsvg-convert"], input=svg.encode(), stdout=subprocess.PIPE, check=True).stdout
    return Image.open(io.BytesIO(png)).convert("RGB").resize((W, H), Image.LANCZOS)


def main():
    out = IMAGES / "cars"
    out.mkdir(exist_ok=True)
    for old in out.glob("*.jpg"):
        old.unlink()
    for model, palette in PALETTES.items():
        for key in palette:
            color = paint(COLORS[key])
            img = photo(color) if model == "2" else illustration(model, color)
            img.save(out / f"{model}_{key}.jpg", quality=88, optimize=True)


if __name__ == "__main__":
    main()
