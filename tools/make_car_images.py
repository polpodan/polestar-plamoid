#!/usr/bin/env python3
"""Génère plasmoid/contents/images/cars/<modèle>_<couleur>.png (développement seulement).

Illustrations originales vues de dessus, avant vers le haut, sur fond transparent.
Tous les modèles sont à la même échelle.

Dépendance : rsvg-convert. COLORS et PALETTES doivent correspondre à main.qml (vérifié par les tests).
"""
import subprocess
from pathlib import Path

IMAGES = Path(__file__).resolve().parent.parent / "plasmoid/contents/images"
W, H = 340, 760                 # pixels
VIEW_W, VIEW_H = 2326, 5200    # mm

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


def rgb(color): return [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]


# ─── Formes ───────────────────────────────────────────────────────────────────
# Moitié droite seulement, en mm : (distance de l'axe, distance de l'avant).
# Un point (x, y, 1) est un coin ; les autres sont lissés. Le miroir est ajouté ensuite.
CARS = {
    "1": dict(
        length=4585, doors=2, roof_paint="#17191b", glass_roof=None, mirror=1830,
        body=[(0, 0), (480, 25), (770, 120), (900, 330), (950, 800), (960, 1300), (925, 2000), (930, 2700),
              (967, 3400), (955, 3950), (890, 4330), (740, 4530), (420, 4580), (0, 4585)],
        glass=[(0, 1500), (420, 1530), (700, 1680), (775, 1900), (780, 2500), (740, 3050), (640, 3500), (500, 3860),
               (0, 3900)],
        roof=[(0, 2190), (400, 2205), (545, 2270), (580, 2600), (560, 2950), (490, 3190), (0, 3230)],
        cut=[1950, 3230], hood=1420, trunk=3960),
    "2": dict(
        length=4606, doors=4, roof_paint=None, glass_roof=(2010, 3260, 480), mirror=1690,
        body=[(0, 0), (500, 18), (745, 90), (870, 290), (915, 700), (928, 1300), (905, 2000), (905, 2800),
              (928, 3500), (915, 4000), (860, 4350), (730, 4540), (440, 4595), (0, 4606)],
        glass=[(0, 1090), (400, 1125), (690, 1270), (775, 1500), (800, 2100), (795, 2900), (745, 3500), (620, 4020),
               (520, 4200), (0, 4240)],
        roof=[(0, 1850), (420, 1870), (575, 1950), (625, 2500), (615, 3000), (555, 3500), (0, 3530)],
        cut=[1560, 2600, 3560], hood=1030, trunk=4270),
    "3": dict(
        length=4900, doors=4, roof_paint=None, glass_roof=(2060, 3560, 520), mirror=1790,
        body=[(0, 0), (560, 15), (820, 90), (925, 290), (965, 750), (980, 1350), (955, 2100), (958, 3000),
              (984, 3800), (972, 4350), (915, 4690), (790, 4850), (480, 4895), (0, 4900)],
        glass=[(0, 1230), (440, 1262), (740, 1400), (825, 1620), (850, 2300), (848, 3200), (810, 3900), (715, 4420),
               (610, 4590), (0, 4620)],
        roof=[(0, 1900), (450, 1920), (620, 2000), (675, 2600), (668, 3300), (630, 4100), (575, 4300), (0, 4330)],
        cut=[1660, 2790, 3850], hood=1170, trunk=4660),
    "4": dict(   # pas de lunette arrière : le toit peint descend jusqu'au coffre
        length=4840, doors=4, roof_paint=None, glass_roof=(1960, 3560, 530), mirror=1690,
        body=[(0, 0), (560, 20), (820, 110), (940, 320), (990, 800), (1008, 1350), (980, 2100), (982, 2900),
              (1015, 3700), (1000, 4250), (930, 4620), (780, 4790), (460, 4835), (0, 4840)],
        glass=[(0, 1080), (440, 1115), (750, 1260), (840, 1490), (870, 2200), (860, 3000), (775, 3600), (640, 4000),
               (560, 4150), (0, 4200)],
        roof=[(0, 1790), (450, 1810), (630, 1890), (690, 2500), (680, 3200), (610, 3900), (590, 4260), (0, 4290)],
        cut=[1550, 2700, 3750], hood=1020, trunk=4330),
    "5": dict(
        length=5087, doors=4, roof_paint=None, glass_roof=(2190, 4090, 480), mirror=1860,
        body=[(0, 0), (540, 20), (800, 115), (920, 330), (968, 850), (985, 1450), (945, 2200), (945, 3000),
              (995, 3850), (985, 4400), (915, 4850), (760, 5035), (440, 5082), (0, 5087)],
        glass=[(0, 1290), (420, 1325), (720, 1480), (805, 1720), (825, 2400), (810, 3100), (740, 3800), (610, 4330),
               (500, 4480), (0, 4520)],
        roof=[(0, 2060), (420, 2080), (585, 2170), (630, 2750), (615, 3300), (545, 4050), (480, 4260), (0, 4290)],
        cut=[1740, 2850, 3880], hood=1230, trunk=4570),
}


def curve(points, closed=True):
    """Courbe Catmull-Rom → Bézier de la moitié droite et de son miroir."""
    pts = list(points)
    if closed:
        pts += [(-x, y, *c) for x, y, *c in reversed(points) if x]
    n = len(pts)
    d = [f"M{pts[0][0]},{pts[0][1]}"]
    for i in range(n if closed else n - 1):
        a, b = pts[i], pts[(i + 1) % n]
        before = pts[i - 1] if closed or i else a
        after = pts[(i + 2) % n] if closed or i + 2 < n else b
        c1 = a if len(a) > 2 else (a[0] + (b[0] - before[0]) / 6, a[1] + (b[1] - before[1]) / 6)
        c2 = b if len(b) > 2 else (b[0] - (after[0] - a[0]) / 6, b[1] - (after[1] - a[1]) / 6)
        d.append(f"C{c1[0]:.0f},{c1[1]:.0f} {c2[0]:.0f},{c2[1]:.0f} {b[0]},{b[1]}")
    return " ".join(d) + ("Z" if closed else "")


def width_at(points, y):
    """Demi-largeur d'une forme à la distance y de l'avant."""
    for (x1, y1, *_), (x2, y2, *_) in zip(points, points[1:]):
        if y1 <= y <= y2 and y2 > y1:
            return x1 + (x2 - x1) * (y - y1) / (y2 - y1)
    return 0


def both(shape):
    return shape + f'<g transform="scale(-1,1)">{shape}</g>'


def illustration(model, color):
    m = CARS[model]
    length, body, glass, roof = m["length"], m["body"], m["glass"], m["roof"]
    light = sum(rgb(color)) / 3
    dark = 0.30 if light > 0.7 else 0.42         # ombres
    shine = 0.55 if light > 0.3 else 0.26        # reflets
    line = f'fill="none" stroke="#000" stroke-opacity="{0.42 if light > 0.3 else 0.75}" stroke-width="11" stroke-linecap="round"'
    half = max(p[0] for p in body)
    d_body, d_glass, d_roof = curve(body), curve(glass), curve(roof)
    roof_color = m["roof_paint"] or color
    y0, y1 = glass[0][1], glass[-1][1]
    r0, r1 = roof[0][1], roof[-1][1]
    rw0, rw1 = roof[2][0], roof[-2][0]
    # Montants peints : du toit vers les ailes, à l'avant et à l'arrière
    ax, ay = glass[3][0] + 25, glass[3][1] - 40
    bx, by = glass[-2][0] + 60, glass[-2][1] - 40
    pillars = both(f'<path d="M{rw0 - 40},{roof[2][1] - 50} L{ax + 20},{ay - 190} L{ax + 90},{ay - 60} L{rw0 + 14},{roof[2][1] + 160}Z"/>'
                   f'<path d="M{rw1 - 60},{r1 - 40} L{bx - 60},{by + 160} L{bx + 130},{by + 60} L{rw1 + 40},{r1 - 330}Z"/>')
    cuts = ""
    for i, y in enumerate(m["cut"]):
        cuts += f'<path d="M{width_at(glass, y) - 10:.0f},{y} Q{half - 60},{y + 25} {half + 10},{y + 5}" {line}/>'
    handles = "".join(
        f'<rect x="{width_at(body, y - 170) - 52:.0f}" y="{y - 290}" width="26" height="190" rx="13" fill="{color}" '
        f'stroke="#000" stroke-opacity=".5" stroke-width="9"/>' for y in m["cut"][1:])
    top_glass = ""
    if m["glass_roof"]:
        g0, g1, gw = m["glass_roof"]
        shape = f"M0,{g0} Q{gw * .7:.0f},{g0} {gw - 20},{g0 + 45} Q{gw + 45},{(g0 + g1) // 2} {gw - 15},{g1 - 40} Q{gw * .7:.0f},{g1} 0,{g1}"
        top_glass = both(f'<path d="{shape}Z" fill="url(#cabin)"/>')
        # Sièges devinés à travers le toit vitré
        top_glass += both(''.join(
            f'<rect x="{x}" y="{y}" width="{w}" height="330" rx="70" fill="#fff" opacity=".07"/>'
            for x, y, w in ((95, g0 + 330, 270), (30, g0 + 960, 330)) if y + 340 < g1))
    ty = length - 26
    mx, my = width_at(body, m["mirror"]), m["mirror"]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="{-VIEW_W / 2} {-(VIEW_H - length) / 2} {VIEW_W} {VIEW_H}">
<defs>
 <linearGradient id="side" gradientUnits="userSpaceOnUse" x1="{-half}" y1="0" x2="{half}" y2="0">
  <stop offset="0" stop-color="#000" stop-opacity="{dark * 1.5:.2f}"/><stop offset=".045" stop-color="#000" stop-opacity="{dark * .5:.2f}"/>
  <stop offset=".10" stop-color="#fff" stop-opacity="{shine:.2f}"/><stop offset=".2" stop-color="#fff" stop-opacity="{shine * .12:.2f}"/>
  <stop offset=".42" stop-color="#fff" stop-opacity="{shine * .45:.2f}"/><stop offset=".62" stop-color="#000" stop-opacity="0"/>
  <stop offset=".84" stop-color="#000" stop-opacity="{dark * .35:.2f}"/><stop offset=".91" stop-color="#fff" stop-opacity="{shine * .5:.2f}"/>
  <stop offset=".96" stop-color="#000" stop-opacity="{dark * .7:.2f}"/><stop offset="1" stop-color="#000" stop-opacity="{dark * 1.7:.2f}"/></linearGradient>
 <linearGradient id="ends" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="{length}">
  <stop offset="0" stop-color="#000" stop-opacity="{dark * 1.4:.2f}"/><stop offset=".035" stop-color="#000" stop-opacity="{dark * .3:.2f}"/>
  <stop offset=".1" stop-color="#000" stop-opacity="0"/><stop offset=".93" stop-color="#000" stop-opacity="0"/>
  <stop offset="1" stop-color="#000" stop-opacity="{dark * 1.5:.2f}"/></linearGradient>
 <linearGradient id="front" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4b5359"/>
  <stop offset=".45" stop-color="#1d2124"/><stop offset="1" stop-color="#0d0f10"/></linearGradient>
 <linearGradient id="cabin" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2b3034"/>
  <stop offset=".5" stop-color="#15181a"/><stop offset="1" stop-color="#1c2022"/></linearGradient>
 <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".45"/>
  <stop offset=".5" stop-color="#fff" stop-opacity=".22"/><stop offset="1" stop-color="#fff" stop-opacity=".3"/></linearGradient>
 <filter id="soft" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="22"/></filter>
 <clipPath id="in"><path d="{d_body}"/></clipPath>
 <clipPath id="inglass"><path d="{d_glass}"/></clipPath>
</defs>
{both(f'<path d="M{mx - 40:.0f},{my + 10} L{mx + 70:.0f},{my - 45} Q{mx + 165:.0f},{my - 40} {mx + 160:.0f},{my + 30} Q{mx + 140:.0f},{my + 95} {mx + 60:.0f},{my + 85} L{mx - 40:.0f},{my + 70}Z" fill="{color}" stroke="#888" stroke-opacity=".6" stroke-width="10"/>')}
<path d="{d_body}" fill="{color}"/>
<g clip-path="url(#in)">
 <path d="{d_body}" fill="url(#side)"/><path d="{d_body}" fill="url(#ends)"/>
 {both(f'<path d="M{half * .50:.0f},{150} C{half * .60:.0f},{m["hood"] * .5:.0f} {half * .68:.0f},{m["hood"] * .8:.0f} {glass[2][0] - 10},{glass[2][1] - 60}" fill="none" stroke="#000" stroke-opacity="{dark * .8:.2f}" stroke-width="34" filter="url(#soft)"/>'
       f'<path d="M{half * .46:.0f},{170} C{half * .56:.0f},{m["hood"] * .5:.0f} {half * .64:.0f},{m["hood"] * .8:.0f} {glass[2][0] - 50},{glass[2][1] - 60}" fill="none" stroke="#fff" stroke-opacity="{shine * .7:.2f}" stroke-width="22" filter="url(#soft)"/>')}
 {both(f'<path d="M0,{95} Q{half * .55:.0f},{105} {half * .76:.0f},{215} Q{half * .90:.0f},{500} {glass[3][0] + 60},{glass[3][1] - 60}" {line}/>')}
 {both(f'<path d="M0,{m["trunk"] + 75} Q{half * .5:.0f},{m["trunk"] + 70} {half * .70:.0f},{m["trunk"] - 30}" {line}/>')}
 {both(cuts)}
 {both(f'<path d="M{half * .60:.0f},{62} L{half * .80:.0f},{150} L{half * .90:.0f},{330} L{half * .845:.0f},{300} L{half * .76:.0f},{185} L{half * .58:.0f},{105}Z" fill="#f3f7fa" stroke="#15171a" stroke-width="20" stroke-linejoin="round"/>')}
 <path d="M{-half * .88:.0f},{ty - 330} Q{-half * .82:.0f},{ty - 60} {-half * .5:.0f},{ty - 22} Q0,{ty + 6} {half * .5:.0f},{ty - 22} Q{half * .82:.0f},{ty - 60} {half * .88:.0f},{ty - 330}" fill="none" stroke="#e3182c" stroke-width="34" stroke-linecap="round"/>
</g>
{both(handles)}
<path d="{d_glass}" fill="#0e1011" stroke="#0a0b0c" stroke-width="26"/>
<g clip-path="url(#inglass)">
 <path d="M{-half},{y0 - 50} H{half} V{r0 + 90} H{-half}Z" fill="url(#front)"/>
 <path d="M{-half},{r1 - 60} H{half} V{y1 + 60} H{-half}Z" fill="url(#cabin)"/>
 <path d="M-430,{y0 - 60} L-120,{y0 - 60} L-300,{r0 + 60} L-640,{r0 + 60}Z" fill="#fff" opacity=".10"/>
 {both(f'<path d="M{rw0 + 75},{roof[2][1] + 60} Q{rw0 + 140},{(r0 + r1) // 2} {rw1 + 90},{r1 - 200}" fill="none" stroke="#fff" stroke-opacity=".13" stroke-width="42" filter="url(#soft)"/>')}
</g>
<g fill="{roof_color}"><g clip-path="url(#inglass)">{pillars}</g><path d="{d_roof}"/></g>
<path d="{d_roof}" fill="url(#side)" opacity=".55"/>
{top_glass}
<path d="{d_body}" fill="none" stroke="url(#rim)" stroke-width="16"/>
</svg>"""


def main():
    out = IMAGES / "cars"
    out.mkdir(exist_ok=True)
    for model, palette in PALETTES.items():
        for key in palette:
            svg = illustration(model, paint(COLORS[key]))
            subprocess.run(["rsvg-convert", "-o", out / f"{model}_{key}.png"], input=svg.encode(), check=True)


if __name__ == "__main__":
    main()
