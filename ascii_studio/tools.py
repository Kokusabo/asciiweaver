"""Canvas tools. Each paints through editor.put() or exposes a preview {(x, y): cell} overlay."""
import random

from PySide6.QtCore import Qt

from . import draw
from .model import EMPTY, lerp_color

FALLBACK = (0xFFFFFF, 0x000000)  # fill colors when fg/bg are still "default"


def sel_mode(mods):
    return 'add' if mods & Qt.ShiftModifier else 'sub' if mods & Qt.AltModifier else 'new'


class Tool:
    name = ''
    label = ''
    key = ''
    caret = None

    def __init__(self, ed):
        self.ed = ed
        self.preview = {}

    def press(self, x, y, mods):
        pass

    def move(self, x, y, mods):
        pass

    def release(self, x, y, mods):
        pass

    def key_event(self, ev):
        return False

    def finish(self):
        pass

    def apply_preview(self, text):
        for (x, y), c in self.preview.items():
            self.ed.put(x, y, c)
        self.preview = {}
        self.ed.end(text)

    def box_cells(self, masks, style):
        g = self.ed.grid()
        out = {}
        for (x, y), m in masks.items():
            if g.inb(x, y):
                out[(x, y)] = (draw.join(g.get(x, y)[0], m, style), self.ed.fg, self.ed.bg)
        return out


class Pencil(Tool):
    name, label, key = 'pencil', 'Pencil', 'B'

    def cell(self):
        return self.ed.brush()

    def stamp(self, x, y):
        o, b = self.ed.opts, self.ed.brush_cells
        if b and self.name == 'pencil':  # a multi-cell brush; EMPTY cells stay transparent
            w, h, cells = b
            for i, c in enumerate(cells):
                if c != EMPTY:
                    self.ed.put(x - w // 2 + i % w, y - h // 2 + i // w, c)
            return
        for px, py in draw.brush(x, y, o['size'], o['round']):
            self.ed.put(px, py, self.cell())

    def press(self, x, y, mods):
        self.last = (x, y)
        self.stamp(x, y)

    def move(self, x, y, mods):
        for px, py in draw.line(*self.last, x, y)[1:]:
            self.stamp(px, py)
        self.last = (x, y)

    def release(self, x, y, mods):
        self.ed.end(self.label)


class Eraser(Pencil):
    name, label, key = 'eraser', 'Eraser', 'E'

    def cell(self):
        return EMPTY


class Shade(Pencil):
    name, label, key = 'shade', 'Shade', 'H'

    def press(self, x, y, mods):
        self.done = set()
        self.up = not mods & Qt.ShiftModifier
        super().press(x, y, mods)

    def stamp(self, x, y):
        o, g = self.ed.opts, self.ed.grid()
        for p in draw.brush(x, y, o['size'], o['round']):
            if p not in self.done and g.inb(*p):
                self.done.add(p)
                ch = draw.shade_step(g.get(*p)[0], o['ramp'] or draw.SHADE_RAMP, self.up)
                self.ed.put(*p, (ch, self.ed.fg, self.ed.bg))


class Spray(Pencil):
    name, label, key = 'spray', 'Spray', 'S'

    def __init__(self, ed):
        super().__init__(ed)
        self.rng = random.Random()

    def stamp(self, x, y):
        o = self.ed.opts
        for p in draw.spray(x, y, o['size'] + 2, o['density'], self.rng):
            self.ed.put(*p)

    def move(self, x, y, mods):
        self.stamp(x, y)


class Line(Tool):
    name, label, key = 'line', 'Line', 'L'

    def press(self, x, y, mods):
        self.start = self.ed.snap(x, y)
        self.move(x, y, mods)

    def cells(self, x0, y0, x1, y1):
        o, ed = self.ed.opts, self.ed
        if o['line_mode'] == 'box':
            style = o['box'] if o['box'] != 'none' else 'single'
            return self.box_cells(draw.path_masks(draw.axis_line(x0, y0, x1, y1)), style)
        if o['line_mode'] == 'auto':
            c = (draw.auto_line_char(x1 - x0, y1 - y0), ed.fg, ed.bg)
        else:
            c = ed.brush()
        return {p: c for p in draw.line(x0, y0, x1, y1)}

    def move(self, x, y, mods):
        self.preview = self.cells(*self.start, *self.ed.snap(x, y))

    def release(self, x, y, mods):
        self.apply_preview(self.label)


class Rect(Line):
    name, label, key = 'rect', 'Rectangle', 'R'

    def end_point(self, x, y, mods):
        if mods & Qt.ShiftModifier:  # square on screen: cells are ~2:1
            x0, y0 = self.start
            sx = 1 if x >= x0 else -1
            sy = 1 if y >= y0 else -1
            size = max(abs(x - x0), abs(y - y0) * 2)
            return x0 + sx * size, y0 + sy * (size // 2)
        return x, y

    def shape(self, x1, y1):
        o, ed = self.ed.opts, self.ed
        x0, y0 = self.start
        if o['box'] != 'none' and not o['fill']:
            return self.box_cells(draw.path_masks(draw.rect_path(x0, y0, x1, y1), closed=True), o['box'])
        return {p: ed.brush() for p in draw.rect(x0, y0, x1, y1, o['fill'])}

    def move(self, x, y, mods):
        self.preview = self.shape(*self.end_point(*self.ed.snap(x, y), mods))


class Ellipse(Rect):
    name, label, key = 'ellipse', 'Ellipse', 'O'

    def shape(self, x1, y1):
        return {p: self.ed.brush() for p in draw.ellipse(*self.start, x1, y1, self.ed.opts['fill'])}


class Connector(Line):
    name, label, key = 'connector', 'Arrow', 'A'

    def move(self, x, y, mods):
        o, ed = self.ed.opts, self.ed
        style = o['box'] if o['box'] != 'none' else 'single'
        x, y = ed.snap(x, y)
        pts = draw.elbow(*self.start, x, y)
        cells = self.box_cells(draw.path_masks(pts), style)
        heads = draw.connector(*self.start, x, y, style, o['heads'])
        for p in ([pts[0], pts[-1]] if len(pts) > 1 else []):
            if p in cells and heads[p] in draw.ARROWHEADS:
                cells[p] = (heads[p], ed.fg, ed.bg)
        self.preview = cells


class Fill(Tool):
    """Solid fill paints on press. Gradient and dither take a drag direction and paint on release."""
    name, label, key = 'fill', 'Fill', 'G'

    def region(self, x, y):
        ed = self.ed
        return sorted(ed.sel_cells()) if ed.selection and ed.opts['fill_mode'] != 'solid' else draw.flood(ed.grid(), x, y, ed.opts['match'], ed.opts['contiguous'])

    def press(self, x, y, mods):
        self.start = (x, y)
        self.idx = self.region(x, y)
        if self.ed.opts['fill_mode'] == 'solid':
            self.ed.region_fill({i: self.ed.brush() for i in self.idx})
        else:
            self.move(x, y, mods)

    def cells(self, end):
        ed, o, W = self.ed, self.ed.opts, self.ed.doc.w
        p0, p1 = self.start, end
        if p0 == p1 and self.idx:  # a click: sweep the region left to right
            xs = [i % W for i in self.idx]
            p0, p1 = (min(xs), p0[1]), (max(xs), p0[1])
        fg, bg = (c if c is not None else d for c, d in zip((ed.fg, ed.bg), FALLBACK))
        out = {}
        for i in self.idx:
            x, y = i % W, i // W
            t = draw.gradient_t((x, y), p0, p1)
            if o['fill_mode'] == 'gradient':
                col = lerp_color(fg, bg, t)
                out[i] = (' ', None, col) if ed.ch == ' ' else (ed.ch, col, None)
            else:
                ramp = o['dither_ramp']
                k = draw.dither_level(t, x, y, len(ramp) if ramp else 2)
                out[i] = (ramp[k], ed.fg, ed.bg) if ramp else ('█', (fg, bg)[k], None)
        return out

    def move(self, x, y, mods):
        if self.ed.opts['fill_mode'] != 'solid':
            self.preview = {(i % self.ed.doc.w, i // self.ed.doc.w): c for i, c in self.cells((x, y)).items()}

    def release(self, x, y, mods):
        if self.ed.opts['fill_mode'] != 'solid' and self.idx:
            self.preview = {}
            self.ed.region_fill(self.cells((x, y)))


class PixelPencil(Tool):
    """Two pixels per cell, painted as '▀' with the top half in fg and the bottom half in bg.
    The canvas hands this tool half-cell rows (y = 2 * row + half)."""
    name, label, key, subcell = 'pixel', 'Pixel Pencil', 'U', True

    @staticmethod
    def halves(c):
        ch, fg, bg = c
        return (fg, bg) if ch == '▀' else (bg, fg) if ch == '▄' else (fg, fg) if ch == '█' else (bg, bg)

    def paint(self, x, py):
        ed = self.ed
        g = ed.grid()
        if not g.inb(x, py // 2):
            return
        halves = list(self.halves(g.get(x, py // 2)))
        halves[py % 2] = ed.fg  # default color erases the half
        top, bot = halves
        ed.put(x, py // 2, EMPTY if top is bot is None else ('▄', bot, None) if top is None else ('▀', top, bot))

    def press(self, x, y, mods):
        self.last = (x, y)
        self.paint(x, y)

    def move(self, x, y, mods):
        for p in draw.line(*self.last, x, y)[1:]:
            self.paint(*p)
        self.last = (x, y)

    def release(self, x, y, mods):
        self.ed.end(self.label)


class Picker(Tool):
    name, label, key = 'picker', 'Picker', 'I'

    def press(self, x, y, mods):
        self.ed.pick(x, y)


class Select(Tool):
    name, label, key = 'select', 'Select', 'M'

    def press(self, x, y, mods):
        ed = self.ed
        self.mode = 'new'
        self.amode = sel_mode(mods)
        f = ed.floating
        if self.amode != 'new':
            ed.commit_floating()
            self.mode, self.base = 'shape', ed.sel_cells() or set()
        elif f and f['x'] <= x < f['x'] + f['w'] and f['y'] <= y < f['y'] + f['h']:
            self.mode = 'drag'
        elif f:
            ed.commit_floating()
        elif ed.selection and _inside(ed.selection, x, y) and (ed.sel_mask is None or y * ed.doc.w + x in ed.sel_mask):
            ed.lift_selection()
            self.mode = 'drag' if ed.floating else 'new'
        self.start = self.last = (x, y)
        if self.mode == 'new':
            ed.set_selection(None)

    def move(self, x, y, mods):
        ed = self.ed
        if self.mode == 'drag' and ed.floating:
            ed.floating['x'] += x - self.last[0]
            ed.floating['y'] += y - self.last[1]
            ed.stateChanged.emit()
        elif self.mode in ('new', 'shape'):
            x0, y0 = self.start
            x1 = max(0, min(ed.doc.w - 1, x)); y1 = max(0, min(ed.doc.h - 1, y))
            x0 = max(0, min(ed.doc.w - 1, x0)); y0 = max(0, min(ed.doc.h - 1, y0))
            r = (min(x0, x1), min(y0, y1), abs(x1 - x0) + 1, abs(y1 - y0) + 1)
            if self.mode == 'new':
                ed.set_selection(r)
            else:
                W = ed.doc.w
                ed.select_cells({yy * W + xx for yy in range(r[1], r[1] + r[3]) for xx in range(r[0], r[0] + r[2])},
                                self.amode, self.base)
        self.last = (x, y)

    def release(self, x, y, mods):
        if self.mode == 'new' and (x, y) == self.start:
            self.ed.set_selection(None)
        elif self.mode == 'shape' and (x, y) == self.start:
            self.move(x, y, mods)


class Wand(Tool):
    """Select the cells matching the clicked one (Fill's contiguous/match options). Shift adds, Alt subtracts."""
    name, label, key = 'wand', 'Magic Wand', 'W'

    def press(self, x, y, mods):
        ed, o = self.ed, self.ed.opts
        ed.commit_floating()
        ed.select_cells(draw.flood(ed.grid(), x, y, o['match'], o['contiguous']), sel_mode(mods))


def _inside(r, x, y):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


class Text(Tool):
    name, label, key = 'text', 'Text', 'T'

    def press(self, x, y, mods):
        self.finish()
        self.caret = (x, y)
        self.col = x

    def key_event(self, ev):
        if self.caret is None:
            return False
        ed = self.ed
        x, y = self.caret
        k = ev.key()
        if k == Qt.Key_Escape:
            self.finish()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.caret = (self.col, y + 1)
        elif k == Qt.Key_Backspace:
            self.caret = (x - 1, y)
            ed.put(x - 1, y, EMPTY, raw=True)
        elif k == Qt.Key_Left:
            self.caret = (x - 1, y)
        elif k == Qt.Key_Right:
            self.caret = (x + 1, y)
        elif k == Qt.Key_Up:
            self.caret = (x, y - 1)
        elif k == Qt.Key_Down:
            self.caret = (x, y + 1)
        elif ev.text() and ev.text().isprintable():
            for ch in ev.text():
                ed.put(self.caret[0], self.caret[1], (ch, ed.fg, ed.bg))
                self.caret = (self.caret[0] + 1, self.caret[1])
        else:
            return False
        if self.caret:
            self.caret = (max(0, min(ed.doc.w - 1, self.caret[0])), max(0, min(ed.doc.h - 1, self.caret[1])))
        return True

    def finish(self):
        if self.caret is not None:
            self.caret = None
            self.ed.end('Text')


class TextBox(Tool):
    name, label, key = 'textbox', 'Text Box', 'Shift+T'

    def press(self, x, y, mods):
        self.start = (x, y)
        self.move(x, y, mods)

    def move(self, x, y, mods):
        self.preview = {p: ('·', 0x808080, None) for p in draw.rect(*self.start, x, y)}

    def release(self, x, y, mods):
        self.preview = {}
        x0, y0 = self.start
        self.ed.textBoxRequested.emit(min(x0, x), min(y0, y), abs(x - x0) + 1, abs(y - y0) + 1)


class EmitterTool(Tool):
    name, label, key = 'emitter', 'Place Emitter', 'K'

    def press(self, x, y, mods):
        self.start = (x, y)
        e = self.current()
        if e:
            e.x, e.y = x, y
            self.ed.emittersChanged.emit()

    def current(self):
        ed = self.ed
        if not ed.emitters:
            self.ed.message.emit('Add an emitter in the Particles panel first')
            return None
        return ed.emitters[max(0, min(ed.emitter_index, len(ed.emitters) - 1))]

    def move(self, x, y, mods):
        e = self.current()
        if e and e.shape != 'point':
            x0, y0 = self.start
            e.x, e.y = min(x0, x), min(y0, y)
            e.w, e.h = abs(x - x0) + 1, abs(y - y0) + 1
            self.ed.emittersChanged.emit()


TOOLS = [Select, Wand, Pencil, PixelPencil, Eraser, Line, Rect, Ellipse, Connector, Fill, Text, TextBox, Picker, Spray, Shade, EmitterTool]
