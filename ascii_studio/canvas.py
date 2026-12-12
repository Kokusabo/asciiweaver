"""Grid rendering (shared by canvas, thumbnails, previews and PNG/GIF export) and the canvas widget."""
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import QScrollArea, QWidget

from PIL import Image

from . import animate, draw, theme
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
        if ed.selection:
            self._dashed(p, *ed.selection, QColor('#ffffff'))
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

    def _dashed(self, p, x, y, w, h, col):
        p.setPen(QPen(col, 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRect(x * self.cw, y * self.chh, w * self.cw - 1, h * self.chh - 1))

    # ---- input ----
    def event(self, ev):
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
        if ev.button() == Qt.MiddleButton or (ev.button() == Qt.LeftButton and self.space):
            self.pan_from = ev.globalPosition().toPoint()
            return
        if ev.button() != Qt.LeftButton or not self.tool:
            return
        x, y = self.cell_at(ev.position())
        if ev.modifiers() & Qt.AltModifier:
            self.ed.pick(x, y)
            return
        if self.ed.floating and self.tool.name != 'select':
            self.ed.commit_floating()  # painting tools must not merge into the floating paste's stroke
        self.pressed = True
        self.last_cell = (x, y)
        self.tool.press(x, y, ev.modifiers())
        self.update()

    def mouseMoveEvent(self, ev):
        x, y = self.cell_at(ev.position())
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
        if self.pressed and (x, y) != self.last_cell:
            self.last_cell = (x, y)
            self.tool.move(x, y, ev.modifiers())
            self.update()

    def mouseReleaseEvent(self, ev):
        if self.pan_from is not None and ev.button() in (Qt.MiddleButton, Qt.LeftButton):
            self.pan_from = None
            return
        if self.pressed and ev.button() == Qt.LeftButton:
            self.pressed = False
            x, y = self.cell_at(ev.position())
            self.tool.release(x, y, ev.modifiers())
            self.update()

    def leaveEvent(self, ev):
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
    return sa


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
