"""Document model: cells, grids, layers, frames, compositing and palettes. No Qt."""
from dataclasses import dataclass, field

EMPTY = (' ', None, None)


class Grid:
    __slots__ = ('w', 'h', 'cells')

    def __init__(self, w, h, cells=None):
        self.w, self.h = w, h
        self.cells = cells if cells is not None else [EMPTY] * (w * h)

    def inb(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h

    def get(self, x, y):
        return self.cells[y * self.w + x]

    def set(self, x, y, cell):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.cells[y * self.w + x] = cell

    def copy(self):
        return Grid(self.w, self.h, list(self.cells))

    def resized(self, w, h, ox=0, oy=0):
        """New grid of w x h with this grid's content placed at (ox, oy)."""
        g = Grid(w, h)
        for y in range(self.h):
            ny = y + oy
            if 0 <= ny < h:
                for x in range(self.w):
                    nx = x + ox
                    if 0 <= nx < w:
                        g.cells[ny * w + nx] = self.cells[y * self.w + x]
        return g

    def crop(self, x0, y0, w, h):
        return self.resized(w, h, -x0, -y0)

    def rows(self):
        return [''.join(c[0] for c in self.cells[y * self.w:(y + 1) * self.w]) for y in range(self.h)]

    def text(self):
        return '\n'.join(r.rstrip() for r in self.rows())


@dataclass
class Layer:
    name: str
    visible: bool = True
    locked: bool = False


@dataclass
class Frame:
    duration_ms: int = 100
    grids: list = field(default_factory=list)  # one Grid per layer, same order as Document.layers


@dataclass
class Tag:
    name: str
    start: int
    end: int
    mode: str = 'loop'  # loop | pingpong


class Document:
    def __init__(self, w=80, h=25):
        self.w, self.h = w, h
        self.tags = []      # [Tag]
        self.guides = []    # [{'axis': 'h'|'v', 'pos': int}]
        self.emitters = []  # [particles.Emitter]
        self.rules = []     # [{'trigger', 'target', 'action', 'params'}], see interact.py
        self.layers = [Layer('Background')]
        self.frames = [Frame(100, [Grid(w, h)])]

    def add_layer(self, name, index=None):
        index = len(self.layers) if index is None else index
        self.layers.insert(index, Layer(name))
        for f in self.frames:
            f.grids.insert(index, Grid(self.w, self.h))
        return index

    def resize(self, w, h, ox=0, oy=0):
        self.w, self.h = w, h
        for f in self.frames:
            f.grids = [g.resized(w, h, ox, oy) for g in f.grids]


def is_opaque(cell):
    return cell[0] != ' ' or cell[2] is not None


def composite(layers, frame, w=None, h=None):
    """Flatten visible layers. Layer 0 is the bottom. Spaces are transparent; a bg-only cell hides chars below."""
    grids = [g for l, g in zip(layers, frame.grids) if l.visible]
    if not grids:
        g0 = frame.grids[0]
        return Grid(g0.w, g0.h)
    if len(grids) == 1:
        return grids[0].copy()
    top_down = grids[::-1]
    out = []
    for cells in zip(*(g.cells for g in top_down)):
        ch, fg, bg, found = ' ', None, None, False
        for c in cells:
            if not found and (c[0] != ' ' or c[2] is not None):
                ch, fg, found = c[0], c[1], True
            if c[2] is not None:
                bg = c[2]
                break
        out.append((ch, fg, bg))
    return Grid(grids[0].w, grids[0].h, out)


def diff(old_cells, new_cells):
    return [(i, a, b) for i, (a, b) in enumerate(zip(old_cells, new_cells)) if a != b]


def apply_diff(cells, d, undo=False):
    for i, old, new in d:
        cells[i] = old if undo else new


ANSI16 = [0x000000, 0xcd0000, 0x00cd00, 0xcdcd00, 0x0000ee, 0xcd00cd, 0x00cdcd, 0xe5e5e5,
          0x7f7f7f, 0xff0000, 0x00ff00, 0xffff00, 0x5c5cff, 0xff00ff, 0x00ffff, 0xffffff]


def _xterm256():
    levels = [0, 95, 135, 175, 215, 255]
    pal = list(ANSI16)
    pal += [(levels[r] << 16) | (levels[g] << 8) | levels[b] for r in range(6) for g in range(6) for b in range(6)]
    pal += [(v << 16) | (v << 8) | v for v in (8 + 10 * i for i in range(24))]
    return pal


XTERM256 = _xterm256()


def rgb(c):
    return (c >> 16) & 255, (c >> 8) & 255, c & 255


def nearest(color, palette):
    r, g, b = rgb(color)
    best, bi = None, 0
    for i, p in enumerate(palette):
        pr, pg, pb = rgb(p)
        d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if best is None or d < best:
            best, bi = d, i
            if d == 0:
                break
    return bi


def lerp_color(a, b, t):
    ar, ag, ab = rgb(a)
    br, bg, bb = rgb(b)
    return (round(ar + (br - ar) * t) << 16) | (round(ag + (bg - ag) * t) << 8) | round(ab + (bb - ab) * t)
