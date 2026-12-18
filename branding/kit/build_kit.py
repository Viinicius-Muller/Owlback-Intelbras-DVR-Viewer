"""Build the Owlback logo kit: python build_kit.py [folder of render_png.py]

Without the folder only the SVGs are written. PNG and ICO files use the
renderer of the logo-design skill (Chrome).
"""
import math, os, struct, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
f = lambda v: f'{v:.2f}'.rstrip('0').rstrip('.')

def rpoly(pts, r):
    """Polygon with corners rounded by exact arcs (one radius, or one per corner)."""
    n, rs, d = len(pts), r if isinstance(r, list) else [r]*len(pts), ''
    for i, p in enumerate(pts):
        a, b = pts[i-1], pts[(i+1) % n]
        u = [(q[0]-p[0], q[1]-p[1]) for q in (a, b)]
        l = [math.hypot(*v) for v in u]
        u = [(v[0]/m, v[1]/m) for v, m in zip(u, l)]
        ang = math.acos(u[0][0]*u[1][0]+u[0][1]*u[1][1])
        t = rs[i]/math.tan(ang/2)
        s = 1 if u[0][0]*u[1][1]-u[0][1]*u[1][0] < 0 else 0
        p1, p2 = [(p[0]+v[0]*t, p[1]+v[1]*t) for v in u]
        d += f"{'L' if d else 'M'}{f(p1[0])} {f(p1[1])}"
        if rs[i]: d += f"A{f(rs[i])} {f(rs[i])} 0 0 {s} {f(p2[0])} {f(p2[1])}"
    return d+'Z'

def circ(x, y, r):
    return f'M{f(x-r)} {f(y)}A{f(r)} {f(r)} 0 1 1 {f(x+r)} {f(y)}A{f(r)} {f(r)} 0 1 1 {f(x-r)} {f(y)}Z'

def path(d, c='#111'): return f'<path fill="{c}" fill-rule="evenodd" d="{d}"/>'

INK, AMB, CREAM, DARK = '#1b1508', '#e8a33d', '#fff3dc', '#15181c'
DEEP, ORANGE = '#b36a1c', '#d9541e'
BODY = ('M36 14C37 7 45 5 51 9C76 26 102 35 128 35S180 26 205 9C211 5 219 7 220 14C222 26 219 40 221 54'
        'C225 80 228 106 228 134C228 194 186 232 128 232S28 194 28 134C28 106 31 80 35 54C37 40 34 26 36 14Z')
half = lambda x, y, r: f'M{x-r} {y}H{x+r}A{r} {r} 0 0 1 {x-r} {y}Z'
WINGS = 'M35 150C62 158 80 184 73 214C66 188 54 168 35 150ZM221 150C194 158 176 184 183 214C190 188 202 168 221 150Z'
FEATH = ''.join(half(x, y, 9) for x, y in ((102, 186), (128, 186), (154, 186), (115, 206), (141, 206)))
BEAK = rpoly([(106, 138), (150, 138), (128, 172)], 5)

p = lambda d, c: f'<path fill="{c}" fill-rule="evenodd" d="{d}"/>'
M_TOP = 'M38 44C36 32 36 22 38 14C39 7 46 5 52 9C76 26 102 35 128 35S180 26 204 9C210 5 217 7 218 14C220 22 220 32 218 44'
M_BODY = M_TOP + 'C223 72 228 100 228 134C228 194 186 232 128 232S28 194 28 134C28 100 33 72 38 44Z'
M_CAP = M_TOP + 'C198 60 152 54 128 94C104 54 58 60 38 44Z'
M_WING_L = 'M28 126C60 138 80 176 70 212C68 220 61 223 54 219C22 202 6 164 28 126Z'
M_WING_R = 'M228 126C196 138 176 176 186 212C188 220 195 223 202 219C234 202 250 164 228 126Z'
M_FEATHERS = ''.join(half(x, y, 10) for x, y in ((102, 184), (128, 184), (154, 184), (115, 204), (141, 204)))
M_FEET = ''.join(circ(x, 233, 8) for x in (87, 100, 113, 143, 156, 169)) + 'M79 233V212H121V233ZM135 233V212H177V233Z'
M_EYES = (83, 173)

def mascot():
    s = p(M_FEET, ORANGE).replace('evenodd', 'nonzero') + p(M_BODY, AMB) + p(M_CAP, DEEP) + p(M_WING_L, DEEP) + p(M_WING_R, DEEP)
    for x in M_EYES: s += p(circ(x, 104, 47), CREAM) + p(circ(x-6, 104, 33), INK) + p(circ(x+6, 92, 11), CREAM) + p(circ(x-17, 117, 5), CREAM)
    return s + p(rpoly([(104, 135), (152, 135), (128, 171)], 6), ORANGE) + p(M_FEATHERS, CREAM)

def owl(light_on_dark=False):
    """Pupils are always dark: on dark backgrounds the white of the eye is the owl's own colour."""
    d = BODY + BEAK + WINGS + FEATH
    for x in (83, 173):
        if light_on_dark: d += circ(x, 102, 43) + circ(x, 102, 37.5)
        else: d += circ(x, 102, 40)
        d += circ(x-5, 102, 28.5) + circ(x+5, 91, 10) + circ(x-15, 113, 4.5)
    return d

def small():
    """Up to 32 px: only the eyes, one highlight and the beak."""
    d = BODY
    for x in (80, 176): d += circ(x, 106, 42) + circ(x-4, 106, 28) + circ(x+6, 95, 11)
    return d + rpoly([(98, 152), (158, 152), (128, 200)], 6)

def word(x):
    """"Owlback" as outlines. Caps 54-202, x-height 98, stem 22. Returns (path, end x)."""
    B, X, C, m, q = 202, 98, 54, 150, math.cos(math.pi/4)
    poly = lambda *pts: 'M' + 'L'.join(f'{f(x+px)} {f(py)}' for px, py in pts) + 'Z'
    o = circ(x+75, 128, 75) + circ(x+75, 128, 53); x += 150 + 8                               # O
    o += poly((0, X), (23, X), (42, X+68.1), (61, X), (84, X), (103, X+68.1), (122, X), (145, X),
              (116, B), (90, B), (72.5, B-62.8), (55, B), (29, B)); x += 145 + 14             # w
    o += poly((0, C), (22, C), (22, B), (0, B)); x += 22 + 28                                 # l
    o += f'M{x} {C}H{x+22}V107A53 53 0 1 1 {x+22} 193V{B}H{x}Z' + circ(x+53, m, 31); x += 106 + 12    # b
    o += f'M{x+106} {X}V{B}H{x+84}V193A53 53 0 1 1 {x+84} 107V{X}Z' + circ(x+53, m, 31); x += 106 + 18  # a
    c = x+53
    o += (f'M{f(c+53*q)} {f(m-53*q)}A53 53 0 1 0 {f(c+53*q)} {f(m+53*q)}L{f(c+31*q)} {f(m+31*q)}'
          f'A31 31 0 1 1 {f(c+31*q)} {f(m-31*q)}Z'); x += 91 + 14                             # c
    o += poly((0, C), (22, C), (22, 136), (60, 98), (91, 98), (48.14, 140.86), (94, B), (66.5, B),
              (32.43, 156.57), (22, 167), (22, B), (0, B))                                    # k
    return o, x+94

def P(d, c, t=''):
    p = f'<path fill="{c}" fill-rule="evenodd" d="{d}"/>'
    return f'<g transform="{t}">{p}</g>' if t else p
def svg(w, h, body): return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(w)} {f(h)}" width="{f(w)}" height="{f(h)}" '
                             f'role="img"><title>Owlback</title>{body}</svg>\n')
def save(rel, s):
    path = os.path.join(HERE, rel); os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w', encoding='utf-8').write(s); return path

def art(kind, co, ct, dark):
    if kind == 'symbol': return 256, 256, P(owl(dark), co, 'translate(0 8)')
    if kind == 'horizontal':
        d, x = word(262); return x+14, 256, P(owl(dark), co, 'translate(-14 8)')+P(d, ct)
    if kind == 'wordmark':
        d, x = word(14); return x+14, 176, P(d, ct, 'translate(0 -40)')
    d, x = word(24); w = x+24; k = 1.7
    return w, 654, P(owl(dark), co, f'translate({f(w/2-128*k)} 12) scale({k})')+P(d, ct, 'translate(0 418)')

def tile(bg, d, c, rx=56, k=.8): return svg(256, 256, f'<rect width="256" height="256" rx="{rx}" fill="{bg}"/>'+P(d, c, f'translate({f(128-128*k)} {f(128-119*k)}) scale({k})'))

# version: (owl colour, name colour, drawing for dark backgrounds)
VER = {'black': (INK, INK, 0), 'orange': (AMB, INK, 0), 'orange-on-dark': (AMB, '#e9ecef', 1), 'white-on-dark': ('#ffffff', '#ffffff', 1)}
made = []
for kind in ('symbol', 'horizontal', 'stacked', 'wordmark'):
    for v, (a, b, dk) in VER.items():
        if kind == 'wordmark' and v == 'orange': b = AMB
        if kind == 'wordmark' and v == 'orange-on-dark': b = AMB
        w, h, s = art(kind, a, b, dk)
        made.append((save(f'svg/owlback-{kind}-{v}.svg', svg(w, h, s)), f'png/owlback-{kind}-{v}.png', w, h))
icon = save('icons/icon-orange.svg', tile(AMB, owl(), INK))
icon_dark = save('icons/icon-dark.svg', tile('#272c33', owl(True), AMB))
fav = save('icons/favicon.svg', tile(AMB, small(), INK, k=.92))
full = save('icons/icon-square.svg', tile(AMB, owl(), INK, rx=0, k=.68))
save('icons/symbol-small-black.svg', svg(256, 256, P(small(), INK, 'translate(0 8)')))
masc = save('mascot/owl-color.svg', svg(256, 256, mascot()))
d, x = word(290)
for n, c in (('light', INK), ('dark', '#e9ecef')): save(f'mascot/owl-color-horizontal-on-{n}.svg', svg(x+16, 256, mascot()+P(d, c)))
hw, hh, hs = art('horizontal', AMB, '#e9ecef', 1)
k = 1000/hw
social = save('png/github-social-preview.svg', svg(1280, 640, f'<rect width="1280" height="640" fill="{DARK}"/><g transform="translate(140 {f(320-120*k)}) scale({f(k*1000)}e-3)">{hs}</g>'))

if len(sys.argv) > 1:
    R = os.path.join(sys.argv[1], 'render_png.py')
    def png(src, dst, w, h):
        dst = os.path.join(HERE, dst); os.makedirs(os.path.dirname(dst), exist_ok=True)
        subprocess.run([sys.executable, R, src, '-o', dst, '--width', str(round(w)), '--height', str(round(h))], check=True, stdout=subprocess.DEVNULL)
        return dst
    for src, dst, w, h in made:
        k = 1024/w if w == h else (1600/w if h < 300 else 1200/w)
        png(src, dst, w*k, h*k)
    png(social, 'png/github-social-preview.png', 1280, 640); os.remove(social)
    png(masc, 'mascot/owl-color.png', 1024, 1024)
    for s in (192, 512): png(icon, f'icons/icon-{s}.png', s, s)
    png(full, 'icons/apple-touch-icon.png', 180, 180)
    blobs = []
    for s in (16, 24, 32, 48, 64, 128, 256):
        t = png(fav if s <= 32 else icon, f'icons/_{s}.png', s, s); blobs.append((s, open(t, 'rb').read()))
        if s in (16, 32): os.replace(t, os.path.join(HERE, f'icons/favicon-{s}.png'))
        else: os.remove(t)
    def ico(name, items):
        off, head, data = 6+16*len(items), struct.pack('<HHH', 0, 1, len(items)), b''
        for s, b in items:
            head += struct.pack('<BBBBHHII', s % 256, s % 256, 0, 0, 1, 32, len(b), off+len(data)); data += b
        open(os.path.join(HERE, name), 'wb').write(head+data)
    ico('icons/owlback.ico', blobs); ico('icons/favicon.ico', [b for b in blobs if b[0] in (16, 32, 48)])
