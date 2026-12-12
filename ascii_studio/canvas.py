"""Grid rendering (shared by canvas, thumbnails, previews and PNG/GIF export) and the canvas widget."""
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QScrollArea, QWidget

from PIL import Image

from . import animate, draw, interact, theme
from .model import Grid, composite, is_opaque

# Quadrant bits: 1 upper-left, 2 upper-right, 4 lower-left, 8 lower-right.
QUADS = {'▘': 1, '▝': 2, '▖': 4, '▗': 8, '▀': 3, '▄': 12, '▌': 5, '▐': 10, '▚': 9, '▞': 6,
         '▛': 7, '▜': 11, '▙': 13, '▟': 14, '█': 15}
SHADES = {'░': 0.25, '▒': 0.5, '▓': 0.75}
DEFAULT_FONT = 'DejaVu Sans Mono'
BRUSH_TOOLS = ('pencil', 'eraser', 'spray', 'shade')


def qcolor(c, default):
    return default if c is None else QColor((c >> 16) & 255, (c >> 8) & 255, c & 255)


def make_font(family, px):
    f = QFont(family)
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(max(2, px))
    return f


def cell_size(font):
    fm = QFontMetrics(font)
    return max(1, fm.horizontalAdvance('M')), max(1, fm.height())


def paint_grid(p, grid, cw, chh, ink, cols=None, rows=None, ox=0, oy=0, tint=None):
    """Paint cells with the painter's current font. ox/oy offset in cells; tint overrides colors (onion skin)."""
    # shortcut: every char takes exactly one cell (wide CJK/emoji overflow), measure wide chars if users need them
    w = grid.w
    cells = grid.cells
    cols = cols or range(w)
    rows = rows or range(grid.h)
    ascent = QFontMetrics(p.font()).ascent()
    if tint is None:
        for y in rows:
            for x in cols:
                bg = cells[y * w + x][2]
                if bg is not None:
                    p.fillRect((x + ox) * cw, (y + oy) * chh, cw, chh, qcolor(bg, None))
    pen = None
    hw, hh = cw / 2, chh / 2
    for y in rows:
        for x in cols:
            ch, fg, _ = cells[y * w + x]
            if ch == ' ':
                continue
            col = tint or qcolor(fg, ink)
            px, py = (x + ox) * cw, (y + oy) * chh
            q = QUADS.get(ch)
            if q is not None:
                if q == 15:
                    p.fillRect(px, py, cw, chh, col)
                else:
                    for bit, dx, dy in ((1, 0, 0), (2, 1, 0), (4, 0, 1), (8, 1, 1)):
                        if q & bit:
                            p.fillRect(QRectF(px + dx * hw, py + dy * hh, hw, hh), col)
                continue
            s = SHADES.get(ch)
            if s is not None:
                c = QColor(col)
                c.setAlphaF(s * col.alphaF())
                p.fillRect(px, py, cw, chh, c)
                continue
            if pen != col:
                p.setPen(col)
                pen = col
            p.drawText(QPointF(px, py + ascent), ch)


def render_image(grid, family, px, ink, paper=None):
    """Render a grid to a QImage. paper=None gives a transparent background."""
    font = make_font(family, px)
    cw, chh = cell_size(font)
    img = QImage(grid.w * cw, grid.h * chh, QImage.Format_ARGB32)
    img.fill(paper if paper is not None else Qt.transparent)
    p = QPainter(img)
    p.setFont(font)
    paint_grid(p, grid, cw, chh, ink)
    p.end()
    return img


class GridView(QWidget):
    """Read-only grid preview for dialogs."""

    def __init__(self, px=12, parent=None):
        super().__init__(parent)
        self.grid = None
        self.font_ = make_font(DEFAULT_FONT, px)
        self.cw, self.chh = cell_size(self.font_)

    def set_grid(self, grid):
        self.grid = grid
        self.setFixedSize(QSize(grid.w * self.cw, grid.h * self.chh) if grid else QSize(10, 10))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.CURRENT['paper']))
        if self.grid:
            p.setFont(self.font_)
            paint_grid(p, self.grid, self.cw, self.chh, QColor(theme.CURRENT['ink']))


class CanvasWidget(QWidget):
    hovered = Signal(int, int)
    zoomChanged = Signal(float)
    playChanged = Signal(bool)
    viewChanged = Signal()  # scrolled, moved or resized: rulers and the navigator follow

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.ed = editor
        self.tool = None
        self.family = DEFAULT_FONT
        self.base_px = 16
        self.zoom = 1.0
        self.show_grid = False
        self.grid_step = 1
        self.onion = False
        self.particle_cells = {}
        self.ink, self.paper = QColor('#d0d0d0'), QColor('#1b1d21')
        self.scroll = None
        self.pressed = False
        self.space = False
        self.pan_from = None
        self.last_cell = None
        self.hover_cell = None
        self.rule_hl = []  # cell rects the open rule dialog outlines
        self.pick = None  # {'point', 'done', 'a', 'b'} while the rule dialog collects a drag
        self.rt = self.rt_grid = None  # interact.Runtime and its latest grid while Interactive Play runs
        self.rt_timer = QTimer(self, interval=33, timeout=self.rt_tick)
        self.rt_clock = QElapsedTimer()
        self.guide_drag = None  # (guides without the dragged one, axis, pos) while a ruler drags a guide
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.update_metrics()
        editor.changed.connect(self.update)
        editor.stateChanged.connect(self.update)
        editor.emittersChanged.connect(self.update)
        editor.structureChanged.connect(self.update_metrics)

    # ---- geometry ----
    def update_metrics(self):
        self.font_ = make_font(self.family, round(self.base_px * self.zoom))
        self.cw, self.chh = cell_size(self.font_)
        self.setFixedSize(self.ed.doc.w * self.cw, self.ed.doc.h * self.chh)
        self.update()

    def set_zoom(self, z, anchor=None):
        z = max(0.25, min(8.0, z))
        if self.scroll is None or anchor is None:
            self.zoom = z
            self.update_metrics()
            self.zoomChanged.emit(z)
            return
        # keep the cell under the cursor fixed while zooming
        fx, fy = anchor.x() / self.cw, anchor.y() / self.chh
        vp = self.mapTo(self.scroll.viewport(), anchor)
        self.zoom = z
        self.update_metrics()
        self.scroll.horizontalScrollBar().setValue(round(fx * self.cw - vp.x()))
        self.scroll.verticalScrollBar().setValue(round(fy * self.chh - vp.y()))
        self.zoomChanged.emit(z)

    def cell_at(self, pos):
        return int(pos.x() // self.cw), int(pos.y() // self.chh)

    def tool_cell(self, pos):
        """Cell for a tool; tools with `subcell` get half-cell rows (2 * row + half)."""
        x, y = self.cell_at(pos)
        if getattr(self.tool, 'subcell', False):
            return x, 2 * y + int(pos.y() % self.chh * 2 // self.chh)
        return x, y

    def shown_guides(self):
        if not self.guide_drag:
            return self.ed.doc.guides
        base, axis, pos = self.guide_drag
        return base + [{'axis': axis, 'pos': pos}]

    def zoom_fit(self):
        vp = self.scroll.viewport()
        for _ in range(5):  # font pixel sizes are integers, so converge on the fit
            self.set_zoom(self.zoom * min(vp.width() / self.width(), vp.height() / self.height()) * 0.98)
        while (self.width() > vp.width() or self.height() > vp.height()) and self.zoom > 0.25:
            self.set_zoom(self.zoom * 0.95)

    def moveEvent(self, ev):
        self.viewChanged.emit()

    # ---- pick mode (rule dialog) ----
    def start_pick(self, point, done):
        self.pick = {'point': point, 'done': done, 'a': None, 'b': None}
        self.setFocus()
        self.update()

    def pick_rect(self):
        a, b = self.pick['a'], self.pick['b']
        if not a:
            return None
        x, y = min(a[0], b[0]), min(a[1], b[1])
        return x, y, abs(a[0] - b[0]) + 1, abs(a[1] - b[1]) + 1

    def pick_cell(self, pos):
        x, y = self.cell_at(pos)
        return max(0, min(self.ed.doc.w - 1, x)), max(0, min(self.ed.doc.h - 1, y))

    def end_pick(self, rect):
        done, point, end, self.pick = self.pick['done'], self.pick['point'], self.pick['b'], None
        self.update()
        done(end if rect and point else rect)

    # ---- interactive play ----
    def start_play(self):
        self.ed.flush()
        self.rt = interact.Runtime(self.ed.doc)  # reads the document; never writes it
        self.rt_grid = self.rt.grid()
        self.rt_clock.start()
        self.rt_timer.start()
        self.setFocus()
        self.playChanged.emit(True)
        self.update()

    def stop_play(self):
        if self.rt:
            self.rt = self.rt_grid = None
            self.rt_timer.stop()
            self.playChanged.emit(False)
            self.update()

    def rt_event(self, kind, **d):
        self.rt_grid = self.rt.event(kind, **d)
        self.update()

    def rt_tick(self):
        self.rt_event('tick', dt=min(self.rt_clock.restart(), 250))

    # ---- painting ----
    def paintEvent(self, ev):
        ed = self.ed
        p = QPainter(self)
        r = ev.rect()
        p.fillRect(r, self.paper)
        p.setFont(self.font_)
        doc = ed.doc
        cols = range(max(0, r.left() // self.cw), min(doc.w, r.right() // self.cw + 1))
        rows = range(max(0, r.top() // self.chh), min(doc.h, r.bottom() // self.chh + 1))
        cw, chh = self.cw, self.chh
        if self.rt:
            paint_grid(p, self.rt_grid, cw, chh, self.ink, cols, rows)
            p.setFont(QFont(self.font().family(), 10, QFont.Bold))
            p.fillRect(0, 0, self.width(), 24, QColor(255, 176, 0))
            p.setPen(QColor(20, 20, 20))
            p.drawText(8, 17, '▶ Interactive Play — move your mouse · Esc to stop')
            return
        if self.onion and len(doc.frames) > 1:
            for fi, col in ((ed.frame - 1, QColor(255, 80, 80, 90)), (ed.frame + 1, QColor(80, 140, 255, 90))):
                if 0 <= fi < len(doc.frames):
                    paint_grid(p, ed.composite(fi), cw, chh, self.ink, cols, rows, tint=col)
        # shortcut: composite is recomputed every paint; cache per frame if huge multi-layer canvases lag
        paint_grid(p, ed.composite(), cw, chh, self.ink, cols, rows)
        f = ed.floating
        if f:
            fg = Grid(f['w'], f['h'], [c if is_opaque(c) else (' ', None, None) for c in f['cells']])
            paint_grid(p, fg, cw, chh, self.ink, ox=f['x'], oy=f['y'])
            self._dashed(p, f['x'], f['y'], f['w'], f['h'], QColor('#ffb000'))
        for cells in (getattr(self.tool, 'preview', None), self.particle_cells):
            if cells:
                self._paint_dict(p, cells)
        if ed.selection and ed.sel_mask is None:
            self._dashed(p, *ed.selection, QColor('#ffffff'))
        elif ed.selection:
            self._outline(p, ed.sel_mask, cols, rows)
        for x, y, w, h in ([self.pick_rect()] if self.pick and self.pick_rect() else self.rule_hl):
            p.fillRect(x * cw, y * chh, w * cw, h * chh, QColor(255, 176, 0, 60))
            p.setPen(QPen(QColor('#ffb000'), 2))
            p.drawRect(QRect(x * cw, y * chh, w * cw - 1, h * chh - 1))
        if self.pick:
            p.fillRect(0, 0, self.width(), 24, QColor(255, 176, 0))
            p.setFont(QFont(self.font().family(), 10, QFont.Bold))
            p.setPen(QColor(20, 20, 20))
            p.drawText(8, 17, ('Click a cell' if self.pick['point'] else 'Drag to choose the area') + ' · Esc cancels')
            r = self.pick_rect()
            if r and self.hover_cell:
                t = f'{r[2]}×{r[3]} at {r[0]},{r[1]}' if not self.pick['point'] else f'{r[0]},{r[1]}'
                tw = QFontMetrics(p.font()).horizontalAdvance(t) + 10
                tx, ty = (self.hover_cell[0] + 1) * cw + 6, (self.hover_cell[1] + 1) * chh + 6
                p.fillRect(tx, ty, tw, 20, QColor(20, 20, 20, 230))
                p.setPen(QColor('#ffb000'))
                p.drawText(tx + 5, ty + 15, t)
            p.setFont(self.font_)
        if self.hover_cell and not self.pan_from:  # faint crosshair along the hovered row and column
            hx, hy = self.hover_cell
            if 0 <= hx < doc.w and 0 <= hy < doc.h:
                p.fillRect(0, hy * chh, doc.w * cw, chh, QColor(255, 255, 255, 14))
                p.fillRect(hx * cw, 0, cw, doc.h * chh, QColor(255, 255, 255, 14))
        p.setPen(QPen(QColor(0, 200, 255, 200), 1))
        for g in self.shown_guides():
            if g['axis'] == 'v':
                p.drawLine(int((g['pos'] + 0.5) * cw), 0, int((g['pos'] + 0.5) * cw), doc.h * chh)
            else:
                p.drawLine(0, int((g['pos'] + 0.5) * chh), doc.w * cw, int((g['pos'] + 0.5) * chh))
        if self.show_grid:
            p.setPen(QColor(128, 128, 128, 60))
            n = self.grid_step
            for x in range(cols.start - cols.start % n, cols.stop + 1, n):
                p.drawLine(x * cw, rows.start * chh, x * cw, rows.stop * chh)
            for y in range(rows.start - rows.start % n, rows.stop + 1, n):
                p.drawLine(cols.start * cw, y * chh, cols.stop * cw, y * chh)
        axis = QPen(QColor(0, 200, 255, 150), 1, Qt.DashLine)
        p.setPen(axis)
        if ed.sym_x:
            p.drawLine(QPointF(doc.w * cw / 2, 0), QPointF(doc.w * cw / 2, doc.h * chh))
        if ed.sym_y:
            p.drawLine(QPointF(0, doc.h * chh / 2), QPointF(doc.w * cw, doc.h * chh / 2))
        for i, e in enumerate(ed.emitters):
            col = QColor('#ff40c0') if i == ed.emitter_index else QColor(255, 64, 192, 110)
            p.setPen(QPen(col, 2))
            if e.shape == 'point':
                cx, cy = (e.x + 0.5) * cw, (e.y + 0.5) * chh
                p.drawEllipse(QPointF(cx, cy), cw * 0.6, cw * 0.6)
            else:
                h = 1 if e.shape == 'line' else e.h
                p.drawRect(QRectF(e.x * cw, e.y * chh, e.w * cw, h * chh))
        if self.hover_cell and not self.pan_from:
            hx, hy = self.hover_cell
            o = ed.opts
            pts = draw.brush(hx, hy, o['size'], o['round']) if getattr(self.tool, 'name', '') in BRUSH_TOOLS else [(hx, hy)]
            p.setPen(QPen(QColor(255, 255, 255, 140), 1))
            for x, y in pts:
                if 0 <= x < doc.w and 0 <= y < doc.h:
                    p.drawRect(x * cw, y * chh, cw - 1, chh - 1)
        caret = getattr(self.tool, 'caret', None)
        if caret:
            p.fillRect(caret[0] * cw, caret[1] * chh + chh - 3, cw, 3, QColor('#ffb000'))

    def _paint_dict(self, p, cells):
        cw, chh = self.cw, self.chh
        asc = QFontMetrics(self.font_).ascent()
        for (x, y), (ch, fg, bg) in cells.items():
            if bg is not None:
                p.fillRect(x * cw, y * chh, cw, chh, qcolor(bg, None))
            if ch != ' ':
                p.setPen(qcolor(fg, self.ink))
                p.drawText(QPointF(x * cw, y * chh + asc), ch)

    def _outline(self, p, mask, cols, rows):
        """Tint a mask selection and draw its boundary."""
        W, cw, chh = self.ed.doc.w, self.cw, self.chh
        p.setPen(QPen(QColor('#ffffff'), 1, Qt.DashLine))
        for i in mask:
            x, y = i % W, i // W
            if x not in cols or y not in rows:
                continue
            p.fillRect(x * cw, y * chh, cw, chh, QColor(255, 255, 255, 40))
            for (dx, dy), (ax, ay, bx, by) in (((-1, 0), (0, 0, 0, 1)), ((1, 0), (1, 0, 1, 1)), ((0, -1), (0, 0, 1, 0)), ((0, 1), (0, 1, 1, 1))):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < W and ny * W + nx in mask):
                    p.drawLine((x + ax) * cw, (y + ay) * chh, (x + bx) * cw, (y + by) * chh)

    def _dashed(self, p, x, y, w, h, col):
        p.setPen(QPen(col, 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRect(x * self.cw, y * self.chh, w * self.cw - 1, h * self.chh - 1))

    # ---- input ----
    def event(self, ev):
        if (self.rt or self.pick) and ev.type() == QEvent.ShortcutOverride:  # single-letter tool shortcuts must not eat key rules
            ev.accept()
            return True
        # While the text caret is live, typed letters must reach the tool, not the single-key shortcuts.
        if ev.type() == QEvent.ShortcutOverride and getattr(self.tool, 'caret', None) is not None:
            if ev.text() and ev.text().isprintable() and not ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier) \
                    or ev.key() in (Qt.Key_Backspace, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape,
                                    Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
                ev.accept()
                return True
        return super().event(ev)

    def mousePressEvent(self, ev):
        self.setFocus()
        if self.rt:
            if ev.button() == Qt.LeftButton:
                x, y = self.cell_at(ev.position())
                self.rt_event('click', x=x, y=y)
            return
        if self.pick and ev.button() == Qt.LeftButton and not self.space:
            self.pick['a'] = self.pick['b'] = self.pick_cell(ev.position())
            self.update()
            return
        if ev.button() == Qt.MiddleButton or (ev.button() == Qt.LeftButton and self.space):
            self.pan_from = ev.globalPosition().toPoint()
            return
        if ev.button() != Qt.LeftButton or not self.tool:
            return
        if ev.modifiers() & Qt.AltModifier and self.tool.name not in ('select', 'wand'):  # there Alt subtracts
            self.ed.pick(*self.cell_at(ev.position()))
            return
        x, y = self.tool_cell(ev.position())
        if self.ed.floating and self.tool.name != 'select':
            self.ed.commit_floating()  # painting tools must not merge into the floating paste's stroke
        self.pressed = True
        self.last_cell = (x, y)
        self.tool.press(x, y, ev.modifiers())
        self.update()

    def mouseMoveEvent(self, ev):
        x, y = self.cell_at(ev.position())
        if self.rt:
            self.rt_event('move', x=x, y=y)
            return
        self.hover_cell = self.ed.hover = (x, y)
        self.hovered.emit(x, y)
        self.update()
        if self.pan_from is not None and self.scroll:
            gp = ev.globalPosition().toPoint()
            d = gp - self.pan_from
            self.pan_from = gp
            self.scroll.horizontalScrollBar().setValue(self.scroll.horizontalScrollBar().value() - d.x())
            self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().value() - d.y())
            return
        if self.pick:
            if self.pick['a']:
                self.pick['b'] = self.pick_cell(ev.position())
            return
        tc = self.tool_cell(ev.position())
        if self.pressed and tc != self.last_cell:
            self.last_cell = tc
            self.tool.move(*tc, ev.modifiers())
            self.update()

    def mouseReleaseEvent(self, ev):
        if self.pan_from is not None and ev.button() in (Qt.MiddleButton, Qt.LeftButton):
            self.pan_from = None
            return
        if self.pick:
            if self.pick['a'] and ev.button() == Qt.LeftButton:
                self.pick['b'] = self.pick_cell(ev.position())
                self.end_pick(self.pick_rect())
            return
        if self.pressed and ev.button() == Qt.LeftButton:
            self.pressed = False
            self.tool.release(*self.tool_cell(ev.position()), ev.modifiers())
            self.update()

    def leaveEvent(self, ev):
        if self.rt:  # a fast exit skips any move outside the area, so 'leave' rules need this
            self.rt_event('out')
        self.hover_cell = None
        self.update()

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            step = 1.25 if ev.angleDelta().y() > 0 else 0.8
            self.set_zoom(self.zoom * step, ev.position().toPoint())
            ev.accept()
        else:
            ev.ignore()

    def keyPressEvent(self, ev):
        ed = self.ed
        if self.rt:
            if ev.key() in (Qt.Key_Escape, Qt.Key_F5):
                self.stop_play()
            elif len(ev.text()) == 1 and ev.text().isprintable():
                self.rt_event('key', ch=ev.text())
            return
        if self.pick:
            if ev.key() == Qt.Key_Escape:
                self.end_pick(None)
            return
        if self.tool and self.tool.key_event(ev):
            self.update()
            return
        k = ev.key()
        if k == Qt.Key_Space and not ev.isAutoRepeat():
            self.space = True
            self.setCursor(Qt.OpenHandCursor)
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and (ed.floating or ed.selection):
            if not ed.floating:
                ed.lift_selection()
            if ed.floating:
                dx = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(k, 0)
                dy = {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(k, 0)
                ed.floating['x'] += dx
                ed.floating['y'] += dy
                ed.stateChanged.emit()
        elif k in (Qt.Key_Return, Qt.Key_Enter) and ed.floating:
            ed.commit_floating()
        elif k == Qt.Key_Escape:
            if ed.floating:
                ed.cancel_floating()
            else:
                ed.set_selection(None)
        else:
            super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self.space = False
            self.setCursor(Qt.CrossCursor)
        else:
            super().keyReleaseEvent(ev)


def make_scroll(canvas):
    sa = QScrollArea()
    sa.setWidget(canvas)
    sa.setAlignment(Qt.AlignCenter)
    sa.setFocusPolicy(Qt.NoFocus)
    canvas.scroll = sa
    for bar in (sa.horizontalScrollBar(), sa.verticalScrollBar()):
        bar.valueChanged.connect(canvas.viewChanged)
        bar.rangeChanged.connect(canvas.viewChanged)
    return sa


class Ruler(QWidget):
    """Cell numbers along one canvas edge. Dragging from it makes a guide; dragging a guide off the canvas deletes it."""
    T = 18

    def __init__(self, canvas, horizontal):
        super().__init__()
        self.c, self.horiz = canvas, horizontal
        self.setFixedHeight(self.T) if horizontal else self.setFixedWidth(self.T)
        self.setMouseTracking(True)
        self.drag = None
        for sig in (canvas.viewChanged, canvas.zoomChanged, canvas.hovered, canvas.ed.structureChanged):
            sig.connect(lambda *_: self.update())

    def origin(self):
        p = self.mapFromGlobal(self.c.mapToGlobal(QPoint(0, 0)))
        return p.x() if self.horiz else p.y()

    def paintEvent(self, ev):
        p = QPainter(self)
        ink = QColor(theme.CURRENT['ink'])
        p.fillRect(self.rect(), QColor(theme.CURRENT['paper']).darker(115))
        c, d = self.c, self.c.ed.doc
        step, n, length = (c.cw, d.w, self.width()) if self.horiz else (c.chh, d.h, self.height())
        o = self.origin()
        label = 10 * max(1, -(-34 // (10 * step)))  # skip labels that would collide
        p.setFont(make_font(DEFAULT_FONT, 9))
        p.setPen(ink)
        for i in range(max(0, -o // step), min(n, (length - o) // step + 1)):
            a = o + i * step
            if i % 5 == 0 and step * 5 >= 4:
                tall = i % 10 == 0
                if self.horiz:
                    p.drawLine(a, self.T - (9 if tall else 4), a, self.T)
                else:
                    p.drawLine(self.T - (9 if tall else 4), a, self.T, a)
            if i % label == 0:
                if self.horiz:
                    p.drawText(a + 2, 0, 40, self.T - 7, Qt.AlignLeft | Qt.AlignTop, str(i))
                else:
                    p.drawText(0, a + 1, self.T - 3, 12, Qt.AlignRight | Qt.AlignTop, str(i))
        p.setPen(QPen(QColor(0, 200, 255), 2))
        for g in c.shown_guides():  # markers for the guides this ruler can grab
            if (g['axis'] == 'v') == self.horiz:
                a = o + int((g['pos'] + 0.5) * step)
                p.drawLine(a, 0, a, self.T) if self.horiz else p.drawLine(0, a, self.T, a)
        if c.hover_cell:
            p.setPen(QPen(QColor('#ffb000'), 1))
            a = o + int(((c.hover_cell[0] if self.horiz else c.hover_cell[1]) + 0.5) * step)
            p.drawLine(a, 0, a, self.T) if self.horiz else p.drawLine(0, a, self.T, a)

    def cell(self, ev):
        q = self.c.mapFromGlobal(ev.globalPosition().toPoint())
        return self.c.cell_at(q)

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        cx, cy = self.cell(ev)
        pos = cx if self.horiz else cy
        guides = self.c.ed.doc.guides
        old = next((g for g in guides if (g['axis'] == 'v') == self.horiz and g['pos'] == pos), None)
        axis = old['axis'] if old else 'h' if self.horiz else 'v'
        self.drag = ([g for g in guides if g is not old], axis, pos, bool(old))
        self.mouseMoveEvent(ev)

    def mouseMoveEvent(self, ev):
        if not self.drag:
            return
        base, axis, _, moved = self.drag
        cx, cy = self.cell(ev)
        self.drag = (base, axis, cx if axis == 'v' else cy, moved)
        self.c.guide_drag = self.drag[:3]
        self.c.update()
        self.c.viewChanged.emit()

    def mouseReleaseEvent(self, ev):
        if not self.drag:
            return
        base, axis, pos, moved = self.drag
        self.drag, self.c.guide_drag = None, None
        ed = self.c.ed
        new = list(base)
        if 0 <= pos < (ed.doc.w if axis == 'v' else ed.doc.h) and {'axis': axis, 'pos': pos} not in base and len(base) < 1000:
            new.append({'axis': axis, 'pos': pos})
        if new != ed.doc.guides:
            ed.set_guides(new, 'Move Guide' if moved and len(new) == len(ed.doc.guides) else 'Delete Guide' if len(new) < len(ed.doc.guides) else 'Add Guide')
        self.c.update()
        self.c.viewChanged.emit()


def with_rulers(canvas, sa):
    """The scroll area framed by a top and a left ruler."""
    box = QWidget()
    g = QGridLayout(box)
    g.setContentsMargins(0, 0, 0, 0)
    g.setSpacing(0)
    box.rulers = [Ruler(canvas, True), Ruler(canvas, False)]
    corner = QWidget()
    corner.setFixedSize(Ruler.T, Ruler.T)
    g.addWidget(corner, 0, 0)
    g.addWidget(box.rulers[0], 0, 1)
    g.addWidget(box.rulers[1], 1, 0)
    g.addWidget(sa, 1, 1)
    box.corner = corner
    return box


def export_png(grid, path, family, px, ink, paper=None):
    if not render_image(grid, family, px, ink, paper).save(path, 'PNG'):
        raise OSError(f'could not write {path}')


def _pil_frames(doc, family, px, ink, paper, rng):
    """[(PIL RGBA image, duration)] of the composited frames."""
    out = []
    for f in animate.frames_in(doc, rng):
        img = render_image(composite(doc.layers, f), family, px, ink, paper).convertToFormat(QImage.Format_RGBA8888)
        out.append((Image.frombuffer('RGBA', (img.width(), img.height()), bytes(img.constBits()), 'raw', 'RGBA',
                                     img.bytesPerLine(), 1), f.duration_ms))
    return out


def export_gif(doc, path, family, px, ink, paper, rng=None):
    """Animated GIF: frames rendered with Qt, encoded with Pillow, looping forever."""
    fr = _pil_frames(doc, family, px, ink, paper, rng)
    frames = [im.convert('RGB') for im, _ in fr]
    frames[0].save(path, 'GIF', save_all=True, append_images=frames[1:], duration=[d for _, d in fr], loop=0)


def export_apng(doc, path, family, px, ink, paper, rng=None):
    fr = _pil_frames(doc, family, px, ink, paper, rng)
    fr[0][0].save(path, 'PNG', save_all=True, append_images=[im for im, _ in fr[1:]], duration=[d for _, d in fr], loop=0)


def export_sheet(doc, path, family, px, ink, paper, columns=4, rng=None):
    """All frames tiled into one PNG, `columns` per row."""
    fr = [im for im, _ in _pil_frames(doc, family, px, ink, paper, rng)]
    cols = max(1, min(columns, len(fr)))
    rows = -(-len(fr) // cols)
    w, h = fr[0].size
    if w * cols * h * rows > 100_000_000:
        raise ValueError('sprite sheet would be too large')
    sheet = Image.new('RGBA', (w * cols, h * rows))
    for i, im in enumerate(fr):
        sheet.paste(im, (i % cols * w, i // cols * h))
    sheet.save(path, 'PNG')
