"""Tweening and playback order. No Qt."""
from .model import EMPTY, Grid, lerp_color

EFFECTS = ('move', 'slide in', 'slide out', 'fade', 'typewriter')
EDGES = ('left', 'right', 'top', 'bottom')


def tween(grid, effect, n, dx=0, dy=0, edge='left', ink=0xd0d0d0, paper=0x1b1d21):
    """n new Grids from `grid`. Frame 0 is progress 0, the last frame is progress 1."""
    if effect not in EFFECTS:
        raise ValueError(f'unknown effect {effect!r}')
    if effect.startswith('slide') and edge not in EDGES:
        raise ValueError(f'unknown edge {edge!r}')
    if n < 1:
        raise ValueError('need at least one frame')
    w, h = grid.w, grid.h
    order = [i for i, c in enumerate(grid.cells) if c[0] != ' ']  # reading order
    out = []
    for k in range(n):
        t = k / (n - 1) if n > 1 else 1.0
        if effect == 'move':
            out.append(grid.resized(w, h, round(dx * t), round(dy * t)))
        elif effect.startswith('slide'):
            r = (1 - t) if effect == 'slide in' else t  # r = how far off-canvas
            ox, oy = {'left': (-w, 0), 'right': (w, 0), 'top': (0, -h), 'bottom': (0, h)}[edge]
            out.append(grid.resized(w, h, round(ox * r), round(oy * r)))
        elif effect == 'fade':
            g = Grid(w, h)
            if t < 1:
                g.cells = [(ch, lerp_color(ink if fg is None else fg, paper, t), bg) if ch != ' ' else (ch, fg, bg)
                           for ch, fg, bg in grid.cells]
            out.append(g)
        else:
            keep = set(order[:round(len(order) * t)])
            out.append(Grid(w, h, [c if c[0] == ' ' or i in keep else EMPTY for i, c in enumerate(grid.cells)]))
    return out


def sequence(start, end, pingpong=False):
    """Frame indices to play for the range start..end; ping-pong does not repeat the end frames."""
    fwd = list(range(start, end + 1))
    return fwd + fwd[-2:0:-1] if pingpong else fwd


def tag_sequence(doc, name=None, pingpong=False):
    """Playback order for a tag name (None = all frames). A pingpong tag always pingpongs."""
    for t in doc.tags:
        if t.name == name:
            return sequence(t.start, min(t.end, len(doc.frames) - 1), pingpong or t.mode == 'pingpong')
    return sequence(0, len(doc.frames) - 1, pingpong)


def frames_in(doc, rng=None):
    """doc.frames limited to an inclusive (start, end) range."""
    if rng is None:
        return doc.frames
    a, b = rng
    if not (type(a) is int and type(b) is int and 0 <= a <= b < len(doc.frames)):
        raise ValueError(f'bad frame range {rng!r}')
    return doc.frames[a:b + 1]
