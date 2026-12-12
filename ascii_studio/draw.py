"""Drawing algorithms: shapes, fill, box-drawing auto-join, mirroring, text layout. No Qt."""
import colorsys
import textwrap
from collections import deque

N, E, S, W = 1, 2, 4, 8
_MASK_ORDER = [N | S, E | W, E | S, S | W, N | E, N | W, N | E | S, N | S | W, E | S | W, N | E | W, N | E | S | W]
_STYLE_CHARS = {
    'single': '│─┌┐└┘├┤┬┴┼',
    'double': '║═╔╗╚╝╠╣╦╩╬',
    'heavy': '┃━┏┓┗┛┣┫┳┻╋',
    'rounded': '│─╭╮╰╯├┤┬┴┼',
    'ascii': '|-+++++++++',
}
BOX_STYLES = list(_STYLE_CHARS)
_BOX = {s: dict(zip(_MASK_ORDER, chars)) for s, chars in _STYLE_CHARS.items()}
# '+' is ambiguous (any junction), so it carries no direction info.
CHAR_MASK = {c: m for s, t in _BOX.items() if s != 'ascii' for m, c in t.items()}
CHAR_MASK.update({'|': N | S, '-': E | W})
for _t in _BOX.values():
    _t[N] = _t[S] = _t[N | S]
    _t[E] = _t[W] = _t[E | W]


def box_char(style, mask):
    return _BOX[style].get(mask, ' ')


def join(existing_ch, mask, style):
    """Box char for `mask` merged with whatever line directions `existing_ch` already has."""
    if style == 'ascii' and existing_ch == '+':  # '+' carries no direction info but is already a junction
        return '+'
    return box_char(style, CHAR_MASK.get(existing_ch, 0) | mask)


def path_masks(points, closed=False):
    """Direction mask per point from connections between consecutive, orthogonally adjacent points."""
    masks = {p: 0 for p in points}
    pairs = list(zip(points, points[1:]))
    if closed and len(points) > 2:
        pairs.append((points[-1], points[0]))
    for (ax, ay), (bx, by) in pairs:
        dx, dy = bx - ax, by - ay
        if (dx, dy) == (1, 0):
            masks[(ax, ay)] |= E; masks[(bx, by)] |= W
        elif (dx, dy) == (-1, 0):
            masks[(ax, ay)] |= W; masks[(bx, by)] |= E
        elif (dx, dy) == (0, 1):
            masks[(ax, ay)] |= S; masks[(bx, by)] |= N
        elif (dx, dy) == (0, -1):
            masks[(ax, ay)] |= N; masks[(bx, by)] |= S
    return masks


def line(x0, y0, x1, y1):
    pts = []
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        pts.append((x0, y0))
        if x0 == x1 and y0 == y1:
            return pts
        e2 = 2 * err
        if e2 >= dy:
            err += dy; x0 += sx
        if e2 <= dx:
            err += dx; y0 += sy


def axis_line(x0, y0, x1, y1):
    """Line snapped to horizontal or vertical (for box-drawing strokes)."""
    if abs(x1 - x0) >= abs(y1 - y0):
        return line(x0, y0, x1, y0)
    return line(x0, y0, x0, y1)


def auto_line_char(dx, dy):
    # Cells are ~2x taller than wide, so weight dy by 2 when judging the slope.
    ax, ay = abs(dx), abs(dy) * 2
    if ay <= ax * 0.4:
        return '-'
    if ax <= ay * 0.4:
        return '|'
    return '/' if dx * dy < 0 else '\\'


def _norm(x0, y0, x1, y1):
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def rect_path(x0, y0, x1, y1):
    """Perimeter points in drawing order (closed loop) for box-style outlines."""
    x0, y0, x1, y1 = _norm(x0, y0, x1, y1)
    if x0 == x1 or y0 == y1:
        return line(x0, y0, x1, y1)
    pts = [(x, y0) for x in range(x0, x1 + 1)]
    pts += [(x1, y) for y in range(y0 + 1, y1 + 1)]
    pts += [(x, y1) for x in range(x1 - 1, x0 - 1, -1)]
    pts += [(x0, y) for y in range(y1 - 1, y0, -1)]
    return pts


def rect(x0, y0, x1, y1, fill=False):
    x0, y0, x1, y1 = _norm(x0, y0, x1, y1)
    if fill:
        return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    return rect_path(x0, y0, x1, y1)


def ellipse(x0, y0, x1, y1, fill=False):
    x0, y0, x1, y1 = _norm(x0, y0, x1, y1)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    rx, ry = (x1 - x0) / 2 + 0.5, (y1 - y0) / 2 + 0.5

    def inside(x, y):
        return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0

    pts = []
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if inside(x, y) and (fill or not all(inside(x + a, y + b) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)))):
                pts.append((x, y))
    return pts


def brush(x, y, size, round_=False):
    r = (size - 1) / 2
    pts = []
    for dy in range(size):
        for dx in range(size):
            if not round_ or (dx - r) ** 2 + (dy - r) ** 2 <= (r + 0.5) ** 2:
                pts.append((x + dx - size // 2, y + dy - size // 2))
    return pts


def _match_key(cell, match):
    return cell[0] if match == 'char' else (cell[1], cell[2]) if match == 'color' else cell


def flood(grid, x, y, match='both', contiguous=True):
    """Indices of cells matching the start cell (4-connected when contiguous)."""
    if not grid.inb(x, y):
        return []
    w, h, cells = grid.w, grid.h, grid.cells
    key = _match_key(cells[y * w + x], match)
    if not contiguous:
        return [i for i, c in enumerate(cells) if _match_key(c, match) == key]
    seen = {y * w + x}
    q = deque([(x, y)])
    while q:
        cx, cy = q.popleft()
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < w and 0 <= ny < h:
                i = ny * w + nx
                if i not in seen and _match_key(cells[i], match) == key:
                    seen.add(i)
                    q.append((nx, ny))
    return sorted(seen)


def spray(cx, cy, radius, count, rng):
    pts = []
    for _ in range(count):
        dx, dy = rng.uniform(-1, 1), rng.uniform(-1, 1)
        if dx * dx + dy * dy <= 1:
            pts.append((cx + round(dx * radius), cy + round(dy * radius / 2)))
    return pts


def elbow(x0, y0, x1, y1):
    """Orthogonal connector path: horizontal leg, then vertical leg."""
    pts = line(x0, y0, x1, y0)
    if y1 != y0:
        pts += line(x1, y0, x1, y1)[1:]
    return pts


ARROWHEADS = '▶◀▲▼<>^v'


def arrowhead(dx, dy, style):
    uni = style != 'ascii'
    if dx > 0:
        return '▶' if uni else '>'
    if dx < 0:
        return '◀' if uni else '<'
    if dy > 0:
        return '▼' if uni else 'v'
    return '▲' if uni else '^'


def connector(x0, y0, x1, y1, style='single', heads='end'):
    """{(x, y): char} for an elbow connector with box lines and arrowheads."""
    pts = elbow(x0, y0, x1, y1)
    masks = path_masks(pts)
    out = {p: box_char(style, m) for p, m in masks.items()}
    if len(pts) > 1:
        if heads in ('end', 'both'):
            (ax, ay), (bx, by) = pts[-2], pts[-1]
            out[pts[-1]] = arrowhead(bx - ax, by - ay, style)
        if heads == 'both':
            (ax, ay), (bx, by) = pts[1], pts[0]
            out[pts[0]] = arrowhead(bx - ax, by - ay, style)
    return out


SHADE_RAMP = ' ░▒▓█'


def shade_step(ch, ramp=SHADE_RAMP, up=True):
    i = ramp.find(ch)
    i = max(0, i)
    return ramp[max(0, min(len(ramp) - 1, i + (1 if up else -1)))]


def _pairs(s):
    m = {}
    for a, b in zip(s[0::2], s[1::2]):
        m[a], m[b] = b, a
    return m


MIRROR_H = _pairs('/\\()[]{}<>┌┐└┘├┤╔╗╚╝╠╣┏┓┗┛┣┫╭╮╰╯▌▐▖▗▘▝▙▟▛▜▚▞◀▶◄►←→bdpq⌐¬')
MIRROR_V = _pairs('/\\┌└┐┘┬┴╔╚╗╝╦╩┏┗┓┛┳┻╭╰╮╯▀▄▘▖▝▗▛▙▜▟▚▞^v▲▼↑↓bpdq\',¯_')
_BRAILLE_COLS = [(0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80)]


def _braille_mirror(ch, horizontal):
    bits = ord(ch) - 0x2800
    out = 0
    for r, (a, b) in enumerate(_BRAILLE_COLS):
        if horizontal:
            out |= (b if bits & a else 0) | (a if bits & b else 0)
        else:
            ra, rb = _BRAILLE_COLS[3 - r]
            out |= (ra if bits & a else 0) | (rb if bits & b else 0)
    return chr(0x2800 + out)


def mirror_char(ch, horizontal=True):
    if 0x2800 <= ord(ch) <= 0x28FF:
        return _braille_mirror(ch, horizontal)
    return (MIRROR_H if horizontal else MIRROR_V).get(ch, ch)


# Clockwise successor of each char; the inverse map is the counter-clockwise rotation.
_ROT_CYCLES = ['─│', '-|', '/\\', '═║', '━┃', '┌┐┘└', '├┬┤┴', '╔╗╝╚', '╠╦╣╩', '┏┓┛┗', '┣┳┫┻', '╭╮╯╰',
               '▀▐▄▌', '▘▝▗▖', '▲▶▼◀', '←↑→↓', '^>v<']
ROT_CW = {c: cyc[(i + 1) % len(cyc)] for cyc in _ROT_CYCLES for i, c in enumerate(cyc)}
ROT_CCW = {b: a for a, b in ROT_CW.items()}


def rotate_char(ch, cw=True):
    return (ROT_CW if cw else ROT_CCW).get(ch, ch)


def rotate_cells(cells, w, h, cw=True):
    """Rotate 90 degrees. Returns (new_w, new_h, cells)."""
    out = []
    for ny in range(w):
        for nx in range(h):
            sx, sy = (ny, h - 1 - nx) if cw else (w - 1 - ny, nx)
            c = cells[sy * w + sx]
            out.append((rotate_char(c[0], cw), c[1], c[2]))
    return h, w, out


def scale_cells(cells, w, h, pct):
    """Nearest-neighbour scale by pct percent. Returns (new_w, new_h, cells)."""
    nw, nh = max(1, round(w * pct / 100)), max(1, round(h * pct / 100))
    return nw, nh, [cells[min(h - 1, y * h // nh) * w + min(w - 1, x * w // nw)] for y in range(nh) for x in range(nw)]


_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def dither_level(t, x, y, n):
    """Level 0..n-1 for coverage t in 0..1 at cell (x, y): ordered 4x4 Bayer dithering."""
    v = max(0.0, min(1.0, t)) * (n - 1)
    i = int(v)
    return min(n - 1, i + (v - i > (_BAYER[y % 4][x % 4] + 0.5) / 16))


def gradient_t(p, p0, p1):
    """Position of cell p along the p0->p1 drag, 0..1. Cells are ~2x taller than wide, so y counts double."""
    dx, dy = p1[0] - p0[0], (p1[1] - p0[1]) * 2
    d = dx * dx + dy * dy
    if not d:
        return 0.0
    return max(0.0, min(1.0, ((p[0] - p0[0]) * dx + (p[1] - p0[1]) * 2 * dy) / d))


def replace_cells(cells, find, repl):
    """find/repl are (ch, fg, bg) triples where ... means any (find) or unchanged (repl)."""
    return [tuple(v if r is ... else r for r, v in zip(repl, c)) if all(f is ... or f == v for f, v in zip(find, c)) else c
            for c in cells]


def flip_cells(cells, w, h, horizontal=True):
    out = []
    for y in range(h):
        sy = y if horizontal else h - 1 - y
        for x in range(w):
            sx = w - 1 - x if horizontal else x
            c = cells[sy * w + sx]
            out.append((mirror_char(c[0], horizontal), c[1], c[2]))
    return out


def layout_text(text, width, height=0, align='left', valign='top', border=None, padding=0):
    """Lay text into a box. Returns rows, each exactly `width` chars. height=0 means fit to content."""
    b = 1 if border else 0
    inner_w = max(1, width - 2 * b - 2 * padding)
    lines = []
    for para in text.split('\n'):
        lines += textwrap.wrap(para, inner_w, replace_whitespace=False, drop_whitespace=True) or ['']
    if height <= 0:
        height = len(lines) + 2 * b + 2 * padding
    inner_h = max(0, height - 2 * b - 2 * padding)
    lines = lines[:inner_h]
    top = {'top': 0, 'middle': (inner_h - len(lines)) // 2, 'bottom': inner_h - len(lines)}[valign]
    just = {'left': str.ljust, 'center': str.center, 'right': str.rjust}[align]
    body = [''] * top + lines + [''] * (inner_h - top - len(lines))
    pad = ' ' * padding
    rows = [' ' * (width - 2 * b)] * padding + [pad + just(l, inner_w)[:inner_w] + pad for l in body] + [' ' * (width - 2 * b)] * padding
    if b:
        hz, vt = box_char(border, E | W), box_char(border, N | S)
        rows = ([box_char(border, E | S) + hz * (width - 2) + box_char(border, S | W)]
                + [vt + r + vt for r in rows]
                + [box_char(border, N | E) + hz * (width - 2) + box_char(border, N | W)])
    return [r[:width].ljust(width) for r in rows[:height]] + [' ' * width] * max(0, height - len(rows))


COLORIZE_MODES = ['Rainbow horizontal', 'Rainbow vertical', 'Gradient horizontal', 'Gradient vertical']


def colorize_cells(cells, w, h, mode, c0=0xffffff, c1=0x000000):
    """Set the foreground of every non-space cell by its position. mode is one of COLORIZE_MODES."""
    if mode not in COLORIZE_MODES:
        raise ValueError(f'unknown mode {mode!r}')
    out = []
    for i, c in enumerate(cells):
        if c[0] == ' ':
            out.append(c)
            continue
        x, y = i % w, i // w
        t = (x / (w - 1) if w > 1 else 0) if mode.endswith('horizontal') else (y / (h - 1) if h > 1 else 0)
        if mode.startswith('Rainbow'):
            r, g, b = colorsys.hsv_to_rgb(t * 5 / 6, 1, 1)  # stop short of 1.0, which wraps back to red
            col = (round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255)
        else:
            col = sum(round(((c0 >> s) & 255) * (1 - t) + ((c1 >> s) & 255) * t) << s for s in (16, 8, 0))
        out.append((c[0], col, c[2]))
    return out
