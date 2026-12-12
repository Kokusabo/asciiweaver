"""Editor hub: document, undo stack, current tool/brush/selection. Tools and panels talk through this."""
import copy
import uuid

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoGroup, QUndoStack

from . import animate, draw, particles
from .model import EMPTY, Document, Frame, Grid, Layer, Tag, apply_diff, composite, diff, is_opaque


class CellsCommand(QUndoCommand):
    def __init__(self, editor, grid, d, text):
        super().__init__(text)
        self.editor, self.grid, self.d, self.first = editor, grid, d, True

    def redo(self):
        if self.first:  # QUndoStack.push calls redo(), but the edit is already applied
            self.first = False
            return
        apply_diff(self.grid.cells, self.d)
        self.editor.changed.emit()

    def undo(self):
        apply_diff(self.grid.cells, self.d, undo=True)
        self.editor.changed.emit()


class DocCommand(QUndoCommand):
    """Structural snapshot. Grids are shared by reference: safe because the stack is linear and
    every op that rewrites cells structurally creates new Grid objects."""

    def __init__(self, editor, before, after, text):
        super().__init__(text)
        self.editor, self.before, self.after, self.first = editor, before, after, True

    def redo(self):
        if self.first:
            self.first = False
            return
        self.editor._restore(self.after)

    def undo(self):
        self.editor._restore(self.before)


DEFAULT_OPTS = dict(size=1, round=False, fill=False, box='none', line_mode='char', contiguous=True,
                    match='both', heads='end', density=6, ramp=draw.SHADE_RAMP, fill_mode='solid', dither_ramp='')


class Session:
    """Everything that belongs to one document tab."""

    def __init__(self, doc, path=None, sid=None, parent=None):
        self.id = sid or uuid.uuid4().hex
        self.doc, self.path = doc, path
        self.undo = QUndoStack(parent)
        self.frame = self.layer = 0
        self.selection = None   # (x, y, w, h): bounding box
        self.sel_mask = None    # set of grid indices inside the box; None means the whole box
        self.floating = None    # dict(x, y, w, h, cells, label)
        self.emitter_index = -1

    emitters = property(lambda self: self.doc.emitters)  # saved with the document


def _per_session(name):
    return property(lambda self: getattr(self.s, name), lambda self, v: setattr(self.s, name, v))


class Editor(QObject):
    changed = Signal()           # cell content
    structureChanged = Signal()  # layers, frames, size
    stateChanged = Signal()      # tool, brush, selection, current frame/layer
    message = Signal(str)
    textBoxRequested = Signal(int, int, int, int)
    emittersChanged = Signal()

    doc, undo, path, frame, layer, sel_mask, floating, emitters, emitter_index = map(
        _per_session, 'doc undo path frame layer sel_mask floating emitters emitter_index'.split())
    # assigning a plain rectangle drops any mask
    selection = property(lambda self: self.s.selection, lambda self, v: (setattr(self.s, 'selection', v), setattr(self.s, 'sel_mask', None)))

    def __init__(self, doc=None):
        super().__init__()
        self.undo_group = QUndoGroup(self)
        self.sessions = {}
        self.s = None
        self.add_session(doc or Document())
        self.tool = None
        self.ch, self.fg, self.bg = '#', None, None
        self.mask = {'ch': True, 'fg': True, 'bg': True}
        self.sym_x = self.sym_y = False
        self.opts = dict(DEFAULT_OPTS)
        self.clipboard = None   # (w, h, cells)
        self.brush_cells = None  # (w, h, cells): multi-cell pencil brush
        self.recent = []
        self._snap = None
        self._snap_grid = None
        self.hover = None       # last cell the mouse was over; where pastes land
        self.finishers = []     # callables that close pending tool sessions (text caret)

    # ---- sessions (tabs) ----
    def add_session(self, doc, path=None, sid=None):
        s = Session(doc, path, sid, self)
        self.sessions[s.id] = s
        self.undo_group.addStack(s.undo)
        self.switch(s)
        return s

    def switch(self, s):
        if s is self.s:
            return
        if self.s:
            self.flush()
        self._snap = self._snap_grid = None
        self.s = s
        self.undo_group.setActiveStack(s.undo)
        for sig in (self.structureChanged, self.changed, self.stateChanged, self.emittersChanged):
            sig.emit()

    def remove_session(self, s):
        """Drop a session that is not the active one."""
        del self.sessions[s.id]
        self.undo_group.removeStack(s.undo)
        s.undo.deleteLater()

    def is_blank(self):
        """An Untitled document nobody touched: opening something should reuse it."""
        d = self.doc
        return (not self.path and self.undo.isClean() and self.undo.count() == 0 and len(d.layers) == 1
                and len(d.frames) == 1 and all(c == EMPTY for c in d.frames[0].grids[0].cells))

    # ---- access ----
    def grid(self):
        return self.doc.frames[self.frame].grids[self.layer]

    def locked(self):
        return self.doc.layers[self.layer].locked

    def composite(self, fi=None):
        fi = self.frame if fi is None else fi
        return composite(self.doc.layers, self.doc.frames[fi])

    # ---- brush ----
    def set_char(self, ch):
        if not ch:
            return
        self.ch = ch[0]
        if self.ch in self.recent:
            self.recent.remove(self.ch)
        self.recent.insert(0, self.ch)
        del self.recent[40:]
        self.stateChanged.emit()

    def set_colors(self, fg=..., bg=...):
        if fg is not ...:
            self.fg = fg
        if bg is not ...:
            self.bg = bg
        self.stateChanged.emit()

    def brush(self):
        return (self.ch, self.fg, self.bg)

    # ---- cell strokes ----
    def begin(self):
        if self._snap is None:
            self._snap_grid = self.grid()
            self._snap = list(self._snap_grid.cells)

    def put(self, x, y, cell=None, raw=False):
        """Paint one cell on the current layer through the apply mask and symmetry. raw skips both."""
        if self.locked():
            return
        self.begin()
        g = self._snap_grid
        cell = cell or self.brush()
        pts = [(x, y, cell)]
        if not raw:
            if self.sym_x:
                pts.append((g.w - 1 - x, y, (draw.mirror_char(cell[0]), cell[1], cell[2])))
            if self.sym_y:
                pts += [(px, g.h - 1 - py, (draw.mirror_char(c[0], False), c[1], c[2])) for px, py, c in list(pts)]
        for px, py, c in pts:
            if 0 <= px < g.w and 0 <= py < g.h:
                i = py * g.w + px
                if not raw:
                    old = g.cells[i]
                    c = (c[0] if self.mask['ch'] else old[0], c[1] if self.mask['fg'] else old[1],
                         c[2] if self.mask['bg'] else old[2])
                g.cells[i] = c

    def end(self, text):
        if self._snap is None:
            return
        d = diff(self._snap, self._snap_grid.cells)
        grid = self._snap_grid
        self._snap = self._snap_grid = None
        if d:
            self.undo.push(CellsCommand(self, grid, d, text))
        self.changed.emit()

    def cancel(self):
        if self._snap is not None:
            self._snap_grid.cells[:] = self._snap
            self._snap = self._snap_grid = None
            self.changed.emit()

    def pick(self, x, y):
        g = self.composite()
        if g.inb(x, y):
            ch, fg, bg = g.get(x, y)
            self.ch, self.fg, self.bg = ch, fg, bg
            self.stateChanged.emit()

    # ---- structure (DocCommand) ----
    def flush(self):
        for f in self.finishers:
            f()
        if self.floating:
            self.commit_floating()

    def snapshot(self):
        d = self.doc
        return (d.w, d.h, [copy.copy(l) for l in d.layers], [(f.duration_ms, list(f.grids)) for f in d.frames],
                [copy.copy(t) for t in d.tags], [dict(g) for g in d.guides], copy.deepcopy(d.rules))

    def _restore(self, s):
        w, h, layers, frames, tags, guides, rules = s
        self.doc.rules = copy.deepcopy(rules)
        self.doc.guides = [dict(g) for g in guides]
        self.doc.w, self.doc.h = w, h
        self.doc.layers = [copy.copy(l) for l in layers]
        self.doc.frames = [Frame(dur, list(gs)) for dur, gs in frames]
        self.doc.tags = [copy.copy(t) for t in tags]
        self._clamp()
        self.structureChanged.emit()
        self.changed.emit()

    def _clamp(self):
        n = len(self.doc.frames)  # frame deletes can strand tags
        self.doc.tags = [Tag(t.name, t.start, min(t.end, n - 1), t.mode) for t in self.doc.tags if t.start < n]
        self.frame = max(0, min(self.frame, len(self.doc.frames) - 1))
        self.layer = max(0, min(self.layer, len(self.doc.layers) - 1))
        if self.selection:
            x, y, w, h = self.selection
            if x >= self.doc.w or y >= self.doc.h:
                self.selection = None

    def doc_op(self, text, fn):
        self.flush()
        before = self.snapshot()
        fn(self.doc)
        self._clamp()
        self.undo.push(DocCommand(self, before, self.snapshot(), text))
        self.structureChanged.emit()
        self.changed.emit()
        self.stateChanged.emit()

    def set_document(self, doc):
        self._snap = self._snap_grid = None
        self.floating = self.selection = None
        self.doc = doc
        self.frame = self.layer = 0
        self.undo.clear()
        self.structureChanged.emit()
        self.changed.emit()
        self.stateChanged.emit()

    def set_frame(self, i):
        if 0 <= i < len(self.doc.frames) and i != self.frame:
            self.flush()
            self.frame = i
            self.stateChanged.emit()
            self.changed.emit()

    def set_layer(self, i):
        if 0 <= i < len(self.doc.layers) and i != self.layer:
            self.flush()
            self.layer = i
            self.stateChanged.emit()

    # layers
    def add_layer(self, name=None):
        name = name or f'Layer {len(self.doc.layers) + 1}'

        def fn(d):
            self.layer = d.add_layer(name, self.layer + 1)
        self.doc_op('Add Layer', fn)

    def duplicate_layer(self):
        i = self.layer

        def fn(d):
            d.layers.insert(i + 1, Layer(d.layers[i].name + ' copy', d.layers[i].visible))
            for f in d.frames:
                f.grids.insert(i + 1, f.grids[i].copy())
            self.layer = i + 1
        self.doc_op('Duplicate Layer', fn)

    def delete_layer(self):
        if len(self.doc.layers) < 2:
            self.message.emit('Cannot delete the only layer')
            return
        i = self.layer

        def fn(d):
            del d.layers[i]
            for f in d.frames:
                del f.grids[i]
        self.doc_op('Delete Layer', fn)

    def merge_down(self):
        i = self.layer
        if i == 0:
            return

        def fn(d):
            pair = [Layer('a'), Layer('b')]
            for f in d.frames:
                f.grids[i - 1] = composite(pair, Frame(0, [f.grids[i - 1], f.grids[i]]))
                del f.grids[i]
            del d.layers[i]
            self.layer = i - 1
        self.doc_op('Merge Down', fn)

    def move_layer(self, delta):
        i, j = self.layer, self.layer + delta
        if not 0 <= j < len(self.doc.layers):
            return

        def fn(d):
            d.layers[i], d.layers[j] = d.layers[j], d.layers[i]
            for f in d.frames:
                f.grids[i], f.grids[j] = f.grids[j], f.grids[i]
            self.layer = j
        self.doc_op('Move Layer', fn)

    def set_layer_attr(self, i, **kw):
        def fn(d):
            for k, v in kw.items():
                setattr(d.layers[i], k, v)
        self.doc_op('Layer ' + ', '.join(kw), fn)

    # frames
    def add_frame(self, duplicate=False):
        i = self.frame

        def fn(d):
            src = d.frames[i]
            grids = [g.copy() for g in src.grids] if duplicate else [Grid(d.w, d.h) for _ in d.layers]
            d.frames.insert(i + 1, Frame(src.duration_ms, grids))
            self.frame = i + 1
        self.doc_op('Duplicate Frame' if duplicate else 'Add Frame', fn)

    def delete_frame(self):
        if len(self.doc.frames) < 2:
            self.message.emit('Cannot delete the only frame')
            return
        i = self.frame
        self.doc_op('Delete Frame', lambda d: d.frames.pop(i))

    def move_frame(self, delta):
        i, j = self.frame, self.frame + delta
        if not 0 <= j < len(self.doc.frames):
            return

        def fn(d):
            d.frames[i], d.frames[j] = d.frames[j], d.frames[i]
            self.frame = j
        self.doc_op('Move Frame', fn)

    def set_duration(self, ms, all_frames=False):
        targets = range(len(self.doc.frames)) if all_frames else [self.frame]
        if all(self.doc.frames[i].duration_ms == ms for i in targets):
            return

        def fn(d):
            for i in targets:
                d.frames[i].duration_ms = ms
        self.doc_op('Frame Duration', fn)

    def bake_particles(self, n, seed=0, fps=12, new_layer=True):
        """Bake n frames of the emitters from the current frame on, extending the animation by duplicating
        its last frame so the background persists."""
        if not self.emitters:
            self.message.emit('No emitters to bake')
            return
        if not new_layer and self.locked():
            self.message.emit('Layer is locked')
            return
        baked = particles.bake(self.emitters, n, self.doc.w, self.doc.h, seed, fps)
        start = self.frame

        def fn(d):
            while len(d.frames) < start + n:
                last = d.frames[-1]
                d.frames.append(Frame(last.duration_ms, [g.copy() for g in last.grids]))
            if new_layer:
                li = d.add_layer('Particles')
            else:
                li = self.layer
            for k, cells in enumerate(baked):
                f = d.frames[start + k]
                g = f.grids[li] = f.grids[li].copy()  # new grid: DocCommand snapshots hold the old one
                for (x, y), c in cells.items():
                    g.set(x, y, c)
                f.duration_ms = max(10, round(1000 / fps))
            self.layer = li
        self.doc_op(f'Bake Particles ({n} frames)', fn)

    # tags
    def tag_op(self, text, fn):
        self.doc_op(text, lambda d: fn(d.tags))

    def tween(self, layer, start, n, effect, **kw):
        """Overwrite frames start..start+n-1 of one layer with a tween of its cel at `start`."""
        if self.doc.layers[layer].locked:
            self.message.emit('Layer is locked')
            return
        out = animate.tween(self.doc.frames[start].grids[layer], effect, n, ink=kw.pop('ink', 0xd0d0d0), **kw)

        def fn(d):
            while len(d.frames) < start + n:
                last = d.frames[-1]
                d.frames.append(Frame(last.duration_ms, [g.copy() for g in last.grids]))
            for k, g in enumerate(out):
                d.frames[start + k].grids[layer] = g  # new Grid objects: DocCommand snapshots hold the old ones
        self.doc_op(f'Tween ({effect})', fn)

    def resize(self, w, h, ox=0, oy=0):
        self.doc_op('Resize Canvas', lambda d: d.resize(w, h, ox, oy))
        self.selection = None

    # ---- selection & floating ----
    def sel_rect(self):
        return self.selection or (0, 0, self.doc.w, self.doc.h)

    def set_selection(self, r, mask=None):
        self.selection = r
        self.sel_mask = mask
        self.stateChanged.emit()

    def sel_cells(self):
        """Grid indices of the selection (mask or clipped box); None when nothing is selected."""
        if not self.selection:
            return None
        if self.sel_mask is not None:
            return self.sel_mask
        x, y, w, h = self.selection
        W = self.doc.w
        return {yy * W + xx for yy in range(max(0, y), min(self.doc.h, y + h)) for xx in range(max(0, x), min(W, x + w))}

    def select_cells(self, idx, mode='new', base=None):
        """Select grid indices; mode 'add' or 'sub' combines with `base` (default: the current selection)."""
        cur = base if base is not None else self.sel_cells() or set()
        idx = cur | set(idx) if mode == 'add' else cur - set(idx) if mode == 'sub' else set(idx)
        if not idx:
            return self.set_selection(None)
        W = self.doc.w
        xs, ys = [i % W for i in idx], [i // W for i in idx]
        r = (min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
        self.set_selection(r, None if len(idx) == r[2] * r[3] else idx)

    def select_same(self, match):
        """Select every cell of the layer matching the anchor cell's char or colors."""
        x, y = self.anchor()
        self.select_cells(draw.flood(self.grid(), x, y, match, False))

    def _sel_points(self):
        W = self.doc.w
        return [(i % W, i // W) for i in sorted(self.sel_cells() or ())]

    def float_cells(self, w, h, cells, x, y, label='Paste'):
        self.flush()
        self.begin()
        self.floating = dict(x=x, y=y, w=w, h=h, cells=list(cells), label=label)
        self.selection = None
        self.stateChanged.emit()

    def lift_selection(self):
        if not self.selection or self.floating:
            return
        if self.locked():
            self.message.emit('Layer is locked')
            return
        x, y, w, h = self.selection
        g = self.grid()
        cells = [EMPTY] * (w * h)
        self.begin()
        for px, py in self._sel_points():
            cells[(py - y) * w + px - x] = g.get(px, py)
            g.set(px, py, EMPTY)
        self.floating = dict(x=x, y=y, w=w, h=h, cells=cells, label='Move')
        self.selection = None
        self.stateChanged.emit()

    def commit_floating(self):
        f = self.floating
        if not f:
            return
        self.floating = None
        if not self.locked():
            for i, c in enumerate(f['cells']):
                if is_opaque(c):
                    self.put(f['x'] + i % f['w'], f['y'] + i // f['w'], c, raw=True)
        self.selection = (f['x'], f['y'], f['w'], f['h'])
        self.end(f['label'])
        self.stateChanged.emit()

    def cancel_floating(self):
        if self.floating:
            self.floating = None
            self.cancel()
            self.stateChanged.emit()

    def selected_cells(self):
        if self.floating:
            f = self.floating
            return f['w'], f['h'], list(f['cells'])
        x, y, w, h = self.sel_rect()
        cells = self.grid().crop(x, y, w, h).cells
        if self.sel_mask is not None:
            W = self.doc.w
            cells = [c if (y + i // w) * W + x + i % w in self.sel_mask else EMPTY for i, c in enumerate(cells)]
        return w, h, cells

    def copy(self):
        w, h, cells = self.selected_cells()
        self.clipboard = (w, h, cells)
        return '\n'.join(''.join(c[0] for c in cells[r * w:(r + 1) * w]).rstrip() for r in range(h))

    def delete(self):
        if self.floating:
            self.floating = None
            self.end('Delete')
        elif self.selection and not self.locked():
            for px, py in self._sel_points():
                self.put(px, py, EMPTY, raw=True)
            self.end('Delete')
        self.stateChanged.emit()

    def anchor(self):
        """Where new floating content lands: selection corner, else the hovered cell, else the origin."""
        x, y = (self.selection or self.hover or (0, 0))[:2]
        return max(0, min(self.doc.w - 1, x)), max(0, min(self.doc.h - 1, y))

    def paste(self, text=None):
        if text is not None:
            lines = text.expandtabs(8).split('\n')[:1000]
            w = max(1, min(1000, max(len(l) for l in lines)))
            cells = [EMPTY] * (w * len(lines))
            for y, l in enumerate(lines):
                for x, ch in enumerate(l[:w]):
                    cells[y * w + x] = (ch if ch.isprintable() else ' ', None, None)
            data = (w, len(lines), cells)
        else:
            data = self.clipboard
        if data:
            self.float_cells(*data, *self.anchor(), 'Paste')

    def flip(self, horizontal):
        if self.floating:
            f = self.floating
            f['cells'] = draw.flip_cells(f['cells'], f['w'], f['h'], horizontal)
            self.stateChanged.emit()
            return
        if self.locked():
            return
        x, y, w, h = self.sel_rect()
        cells = draw.flip_cells(self.grid().crop(x, y, w, h).cells, w, h, horizontal)
        for i, c in enumerate(cells):
            self.put(x + i % w, y + i // w, c, raw=True)
        self.end('Flip ' + ('Horizontal' if horizontal else 'Vertical'))

    def fill_selection(self):
        if not self.selection:
            self.message.emit('No selection')
            return
        for px, py in self._sel_points():
            self.put(px, py)
        self.end('Fill Selection')

    def pattern_fill(self):
        """Tile the clipboard over the selection, anchored at its top-left."""
        if not self.selection or not self.clipboard or self.locked():
            self.message.emit('Needs a selection and something copied')
            return
        cw, ch, cells = self.clipboard
        x0, y0 = self.selection[:2]
        for px, py in self._sel_points():
            self.put(px, py, cells[(py - y0) % ch * cw + (px - x0) % cw], raw=True)
        self.end('Pattern Fill')

    def region_fill(self, cells_at):
        """Paint {index: cell} onto the current layer in one undo step."""
        W = self.doc.w
        for i, c in cells_at.items():
            self.put(i % W, i // W, c)
        self.end('Fill')

    def snap(self, x, y):
        """Pull a point onto a guide within one cell."""
        for g in self.doc.guides:
            if g['axis'] == 'v' and abs(x - g['pos']) <= 1:
                x = g['pos']
            elif g['axis'] == 'h' and abs(y - g['pos']) <= 1:
                y = g['pos']
        return x, y

    def set_guides(self, guides, text='Guides'):
        self.doc_op(text, lambda d: setattr(d, 'guides', guides))

    def rotate(self, cw):
        f = self._float_selection()
        if f:
            w, h = f['w'], f['h']
            f['w'], f['h'], f['cells'] = draw.rotate_cells(f['cells'], w, h, cw)
            f['x'] += (w - h) // 2  # keep the centre
            f['y'] += (h - w) // 2
            self.stateChanged.emit()

    def scale(self, pct):
        f = self._float_selection()
        if f:
            f['w'], f['h'], f['cells'] = draw.scale_cells(f['cells'], f['w'], f['h'], max(50, min(400, pct)))
            self.stateChanged.emit()

    def _float_selection(self):
        if not self.floating:
            self.lift_selection()
        if not self.floating:
            self.message.emit('Select something first')
        return self.floating

    def use_as_brush(self):
        if not (self.floating or self.selection):
            self.message.emit('Select something first')
            return
        self.brush_cells = self.selected_cells()
        self.stateChanged.emit()

    def clear_brush(self):
        self.brush_cells = None
        self.stateChanged.emit()

    def colorize(self, mode, c0, c1):
        """Recolor the non-space cells of the selection (the whole layer without one) in one undo step."""
        self.flush()
        if self.locked():
            self.message.emit('Layer is locked')
            return
        x, y, w, h = self.selection or (0, 0, self.doc.w, self.doc.h)
        g = self.grid()
        inside = self.sel_cells() or {i for i in range(self.doc.w * self.doc.h)}
        pts = [(px, py) for py in range(max(0, y), min(self.doc.h, y + h)) for px in range(max(0, x), min(self.doc.w, x + w))
               if py * self.doc.w + px in inside]
        keep = set(pts)
        block = draw.colorize_cells([g.get(px, py) if (px, py) in keep else EMPTY for py in range(y, y + h)
                                     for px in range(x, x + w)], w, h, mode, c0, c1)
        fi, li = self.frame, self.layer
        new = Grid(g.w, g.h, list(g.cells))
        for px, py in pts:
            new.set(px, py, block[(py - y) * w + px - x])
        if new.cells != g.cells:
            self.doc_op('Colorize', lambda d: d.frames[fi].grids.__setitem__(li, new))

    def replace(self, find, repl, scope='layer'):
        """Replace cells matching `find` with `repl` ((ch, fg, bg), ... = any/unchanged) in one undo step.
        scope: layer | layers (this frame) | frames. Returns the number of cells changed."""
        self.flush()
        fis = range(len(self.doc.frames)) if scope == 'frames' else [self.frame]
        lis = [self.layer] if scope == 'layer' else [i for i, l in enumerate(self.doc.layers) if not l.locked]
        new = {}
        n = 0
        for fi in fis:
            for li in lis:
                g = self.doc.frames[fi].grids[li]
                cells = draw.replace_cells(g.cells, find, repl)
                k = sum(a != b for a, b in zip(g.cells, cells))
                if k:
                    new[fi, li] = Grid(g.w, g.h, cells)
                    n += k

        def fn(d):
            for (fi, li), g in new.items():  # new Grid objects: DocCommand snapshots hold the old ones
                d.frames[fi].grids[li] = g
        if n:
            self.doc_op('Replace', fn)
        return n

    def crop_to_selection(self):
        if not self.selection:
            self.message.emit('No selection')
            return
        x, y, w, h = self.selection
        self.resize(w, h, -x, -y)

    def clear_layer(self):
        if self.locked():
            return
        g = self.grid()
        for i in range(len(g.cells)):
            self.put(i % g.w, i // g.w, EMPTY, raw=True)
        self.end('Clear Layer')
