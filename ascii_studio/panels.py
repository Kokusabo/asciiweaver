"""Dock panels."""
import os
import unicodedata
from dataclasses import fields

from PySide6.QtCore import QEventLoop, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDockWidget, QDoubleSpinBox, QFormLayout,
                               QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QScrollArea, QSpinBox, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QMessageBox, QVBoxLayout, QWidget)

from . import animate, draw, interact, palettes, particles, stamps
from .canvas import GridView, qcolor, render_image
from .dialogs import PICK, RuleDialog
from .model import ANSI16, XTERM256, Grid, Tag


def dock(title, name, widget):
    d = QDockWidget(title)
    d.setObjectName(name)
    d.setWidget(widget)
    return d


def button(text, slot, tip=None):
    b = QToolButton()
    b.setText(text)
    b.setAutoRaise(True)
    if tip:
        b.setToolTip(tip)
    b.clicked.connect(slot)
    return b


def row(*widgets):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    for x in widgets:
        lay.addWidget(x)
    lay.addStretch()
    return w


# option key -> tools it applies to
OPTION_TOOLS = {
    'size': {'pencil', 'eraser', 'spray', 'shade'},
    'round': {'pencil', 'eraser', 'shade'},
    'fill': {'rect', 'ellipse'},
    'line_mode': {'line'},
    'box': {'line', 'rect', 'connector', 'textbox'},
    'contiguous': {'fill', 'wand'},
    'match': {'fill', 'wand'},
    'fill_mode': {'fill'},
    'dither_ramp': {'fill'},
    'heads': {'connector'},
    'density': {'spray'},
    'ramp': {'shade'},
}


class ToolOptionsPanel(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        o = ed.opts
        self.form = QFormLayout(self)
        self.widgets = {}

        def spin(key, lo, hi):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setValue(o[key])
            s.valueChanged.connect(lambda v: o.__setitem__(key, v))
            return s

        def combo(key, items):
            c = QComboBox()
            for label, val in items:
                c.addItem(label, val)
            c.setCurrentIndex([v for _, v in items].index(o[key]))
            c.currentIndexChanged.connect(lambda i: o.__setitem__(key, c.itemData(i)))
            return c

        self.add('size', 'Size', spin('size', 1, 30))
        self.add('round', 'Shape', combo('round', [('Square', False), ('Round', True)]))
        fill = QCheckBox('Filled')
        fill.toggled.connect(lambda v: o.__setitem__('fill', v))
        self.add('fill', 'Fill', fill)
        self.add('line_mode', 'Line chars', combo('line_mode', [('Brush char', 'char'), ('Auto - | / \\', 'auto'),
                                                                ('Box lines', 'box')]))
        self.add('box', 'Box style', combo('box', [('None (brush char)', 'none')] + [(s.title(), s) for s in draw.BOX_STYLES]))
        self.add('fill_mode', 'Fill with', combo('fill_mode', [('Solid', 'solid'), ('Gradient (drag)', 'gradient'), ('Dither (drag)', 'dither')]))
        dr = QLineEdit(o['dither_ramp'])
        dr.setPlaceholderText('empty: fg / bg')
        dr.textChanged.connect(lambda t: o.__setitem__('dither_ramp', t))
        self.add('dither_ramp', 'Dither ramp', dr)
        self.add('contiguous', 'Fill mode', combo('contiguous', [('Contiguous', True), ('Global', False)]))
        self.add('match', 'Match', combo('match', [('Char + colors', 'both'), ('Char', 'char'), ('Colors', 'color')]))
        self.add('heads', 'Arrowheads', combo('heads', [('End', 'end'), ('Both', 'both'), ('None', 'none')]))
        self.add('density', 'Density', spin('density', 1, 50))
        ramp = QLineEdit(o['ramp'])
        ramp.textChanged.connect(lambda t: o.__setitem__('ramp', t or draw.SHADE_RAMP))
        self.add('ramp', 'Shade ramp', ramp)
        self.none = QLabel('No options for this tool')
        self.form.addRow(self.none)
        ed.stateChanged.connect(self.sync)
        self.sync()

    def add(self, key, label, w):
        self.widgets[key] = w
        self.form.addRow(label, w)

    def sync(self):
        name = self.ed.tool.name if self.ed.tool else ''
        any_ = False
        for key, w in self.widgets.items():
            vis = name in OPTION_TOOLS[key]
            any_ |= vis
            self.form.setRowVisible(w, vis)
        self.form.setRowVisible(self.none, not any_)
        size = self.widgets['size']
        if size.value() != self.ed.opts['size']:
            size.setValue(self.ed.opts['size'])


CHAR_SETS = {
    'ASCII': ''.join(chr(c) for c in range(33, 127)),
    'Box': '─│┌┐└┘├┤┬┴┼═║╔╗╚╝╠╣╦╩╬━┃┏┓┗┛┣┫┳┻╋╭╮╰╯╱╲╳╴╵╶╷',
    'Blocks/Shades': '█▀▄▌▐░▒▓▖▗▘▝▙▚▛▜▞▟▁▂▃▄▅▆▇▉▊▋▍▎▏',
    'Geometric': '■□▪▫▲△▶▷▼▽◀◁◆◇○●◎◐◑◒◓◢◣◤◥★☆♦♥♠♣',
    'Arrows': '←↑→↓↔↕↖↗↘↙⇐⇑⇒⇓⇔⇕',
    'Symbols': '·•°±×÷¤§¶©®™µ¢£¥€‰♪♫☺☻☼♀♂✓✗∞≈≠≤≥∑√∫∆Ωπαβγδθλσφψω',
    'Braille': ''.join(chr(c) for c in range(0x2801, 0x2900)),
    'Recent': '',
    'Favorites': '',
}
# (first, last) code points searched by Unicode name: Latin-1, arrows, math, box, blocks, geometric, symbols, dingbats, braille
SEARCH_RANGES = [(0xA0, 0xFF), (0x2190, 0x21FF), (0x2200, 0x22FF), (0x2500, 0x257F), (0x2580, 0x259F), (0x25A0, 0x25FF),
                 (0x2600, 0x26FF), (0x2700, 0x27BF), (0x2800, 0x28FF)]
_NAMED = None


def search_chars(query, limit=500):
    global _NAMED
    if _NAMED is None:
        _NAMED = [(c, unicodedata.name(c)) for a, b in SEARCH_RANGES for c in map(chr, range(a, b + 1))
                  if c.isprintable() and c.strip() and unicodedata.name(c, '')]
    q = query.strip().upper()
    return ''.join(c for c, n in _NAMED if q in n)[:limit]


class CharsPanel(QWidget):
    def __init__(self, ed, family):
        super().__init__()
        self.ed = ed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.cur = QLabel()
        self.cur.setMinimumWidth(36)
        self.cur.setAlignment(Qt.AlignCenter)
        self.cur.setStyleSheet('font-size: 22px; border: 1px solid palette(mid);')
        self.cat = QComboBox()
        self.cat.addItems(list(CHAR_SETS))
        self.entry = QLineEdit()
        self.entry.setPlaceholderText('char or U+2588')
        self.entry.returnPressed.connect(self.enter)
        top.addWidget(self.cur)
        top.addWidget(self.cat, 1)
        top.addWidget(self.entry, 1)
        lay.addLayout(top)
        self.search = QLineEdit()
        self.search.setPlaceholderText('search by name: arrow, heart, block…')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        lay.addWidget(self.search)
        self.settings = QSettings('ascii-studio', 'ascii-studio')
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setFlow(QListView.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setGridSize(QSize(26, 26))
        self.list.setUniformItemSizes(True)
        f = QFont(family)
        f.setPixelSize(16)
        self.list.setFont(f)
        self.list.itemClicked.connect(lambda it: ed.set_char(it.text()))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        lay.addWidget(self.list, 1)
        self.cat.currentTextChanged.connect(self.fill)
        ed.stateChanged.connect(self.sync)
        self.fill()
        self.sync()

    def fill(self):
        self.list.clear()
        name = self.cat.currentText()
        chars = ''.join(self.ed.recent) if name == 'Recent' else self.favorites() if name == 'Favorites' else CHAR_SETS[name]
        if self.search.text().strip():
            chars = search_chars(self.search.text())
        for ch in chars:
            it = QListWidgetItem(ch)
            it.setTextAlignment(Qt.AlignCenter)
            it.setToolTip(f'U+{ord(ch):04X}')
            self.list.addItem(it)

    def favorites(self):
        v = self.settings.value('favChars', '', type=str)
        return ''.join(dict.fromkeys(c for c in v if c.isprintable()))[:500]  # settings are user-editable: re-validate

    def menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        fav = it.text() in self.favorites()
        m = QMenu(self)
        act = m.addAction('Remove from Favorites' if fav else 'Add to Favorites')
        if m.exec(self.list.mapToGlobal(pos)) is act:
            self.toggle_favorite(it.text())

    def toggle_favorite(self, ch):
        favs = self.favorites()
        self.settings.setValue('favChars', favs.replace(ch, '') if ch in favs else favs + ch)
        if self.cat.currentText() == 'Favorites':
            self.fill()

    def enter(self):
        t = self.entry.text().strip()
        if t.upper().startswith('U+'):
            try:
                cp = int(t[2:], 16)
                t = chr(cp) if cp >= 32 and chr(cp).isprintable() else ''
            except (ValueError, OverflowError):
                t = ''
        if t and t[0].isprintable():
            self.ed.set_char(t[0])
        else:
            self.ed.message.emit('Not a printable character')

    def sync(self):
        self.cur.setText(self.ed.ch)
        if self.cat.currentText() == 'Recent' and self.list.count() != len(self.ed.recent):
            self.fill()


class PaletteGrid(QWidget):
    CELL = 14

    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.set_palette(ANSI16)

    def set_palette(self, colors):
        self.colors = colors
        self.cols = 8 if len(colors) == 16 else 16
        self.setFixedSize(self.cols * self.CELL, -(-len(colors) // self.cols) * self.CELL)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        for i, c in enumerate(self.colors):
            p.fillRect((i % self.cols) * self.CELL, (i // self.cols) * self.CELL, self.CELL - 1, self.CELL - 1,
                       qcolor(c, None))

    def mousePressEvent(self, ev):
        i = int(ev.position().y()) // self.CELL * self.cols + int(ev.position().x()) // self.CELL
        if 0 <= i < len(self.colors):
            if ev.button() == Qt.RightButton:
                self.ed.set_colors(bg=self.colors[i])
            else:
                self.ed.set_colors(fg=self.colors[i])


class ColorsPanel(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.fg_btn = QPushButton()
        self.bg_btn = QPushButton()
        self.fg_btn.clicked.connect(lambda: self.choose('fg'))
        self.bg_btn.clicked.connect(lambda: self.choose('bg'))
        g = QGridLayout()
        g.addWidget(QLabel('FG'), 0, 0)
        g.addWidget(self.fg_btn, 0, 1)
        g.addWidget(button('none', lambda: ed.set_colors(fg=None), 'Default foreground'), 0, 2)
        g.addWidget(QLabel('BG'), 1, 0)
        g.addWidget(self.bg_btn, 1, 1)
        g.addWidget(button('none', lambda: ed.set_colors(bg=None), 'Transparent background'), 1, 2)
        g.addWidget(button('⇅ swap', lambda: ed.set_colors(fg=ed.bg, bg=ed.fg), 'Swap colors (X)'), 0, 3, 2, 1)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        self.settings = QSettings('ascii-studio', 'ascii-studio')
        self.loaded = {}  # palettes read from .gpl files this session
        self.pal = QComboBox()
        self.pal.addItems([*palettes.PRESETS, 'Custom'])
        self.grid = PaletteGrid(ed)
        self.pal.currentTextChanged.connect(self.show_palette)
        lay.addWidget(self.pal)
        lay.addWidget(row(button('Add FG', self.add_fg, 'Add the foreground color to the Custom palette'),
                          button('Load…', self.load_gpl, 'Load a GIMP .gpl palette'),
                          button('Save…', self.save_gpl, 'Save this palette as a GIMP .gpl file')))
        lay.addWidget(self.grid, 0, Qt.AlignHCenter)
        lay.addWidget(QLabel('Left click: FG · Right click: BG'))
        self.masks = {}
        boxes = []
        for key, label in (('ch', 'Char'), ('fg', 'FG'), ('bg', 'BG')):
            cb = QCheckBox(label)
            cb.setChecked(ed.mask[key])
            cb.toggled.connect(lambda v, k=key: ed.mask.__setitem__(k, v))
            self.masks[key] = cb
            boxes.append(cb)
        lay.addWidget(QLabel('Apply:'))
        lay.addWidget(row(*boxes))
        lay.addStretch()
        ed.stateChanged.connect(self.sync)
        self.sync()

    def custom(self):
        v = self.settings.value('customPalette', '', type=str)
        try:
            return [int(h, 16) & 0xffffff for h in v.split(',')[:palettes.MAX_COLORS] if h]
        except ValueError:
            return []

    def palette(self, name):
        return self.custom() if name == 'Custom' else self.loaded.get(name) or palettes.PRESETS.get(name, [])

    def show_palette(self, name):
        self.grid.set_palette(self.palette(name))

    def add_fg(self):
        if self.ed.fg is None:
            self.ed.message.emit('Default foreground has no color to add')
            return
        c = self.custom()
        if self.ed.fg not in c and len(c) < palettes.MAX_COLORS:
            self.settings.setValue('customPalette', ','.join(f'{x:06x}' for x in [*c, self.ed.fg]))
        self.pal.setCurrentText('Custom')
        self.show_palette('Custom')

    def load_gpl(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Load palette', '', 'GIMP palette (*.gpl)')
        if not path:
            return
        try:
            with open(path, 'rb') as f:
                name, colors = palettes.parse_gpl(f.read(palettes.MAX_BYTES + 1))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, 'Load palette', f'Could not load palette:\n{e}')
            return
        if self.pal.findText(name) < 0:
            self.pal.insertItem(self.pal.count() - 1, name)
        self.loaded[name] = colors
        self.pal.setCurrentText(name)
        self.show_palette(name)

    def save_gpl(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save palette', '', 'GIMP palette (*.gpl)')
        if path:
            try:
                with open(path, 'wb') as f:
                    f.write(palettes.to_gpl(self.pal.currentText(), self.grid.colors))
            except OSError as e:
                QMessageBox.warning(self, 'Save palette', f'Could not save palette:\n{e}')

    def choose(self, which):
        cur = getattr(self.ed, which)
        c = QColorDialog.getColor(qcolor(cur, QColor('white')), self, 'Foreground' if which == 'fg' else 'Background')
        if c.isValid():
            self.ed.set_colors(**{which: (c.red() << 16) | (c.green() << 8) | c.blue()})

    def sync(self):
        for b, c in ((self.fg_btn, self.ed.fg), (self.bg_btn, self.ed.bg)):
            if c is None:
                b.setText('default' if b is self.fg_btn else 'transparent')
                b.setStyleSheet('')
            else:
                b.setText(f'#{c:06x}')
                lum = ((c >> 16) * 3 + ((c >> 8) & 255) * 6 + (c & 255)) / 10
                b.setStyleSheet(f'background:#{c:06x}; color:{"black" if lum > 128 else "white"};')


class LayersPanel(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Show', 'Lock', 'Name'])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 44)
        self.tree.setColumnWidth(1, 40)
        self.tree.itemClicked.connect(self.item_clicked)
        self.tree.currentItemChanged.connect(lambda it, _: it and ed.set_layer(it.data(2, Qt.UserRole)))
        self.tree.itemDoubleClicked.connect(lambda it, col: col == 2 and self.rename())
        lay.addWidget(self.tree, 1)
        lay.addWidget(row(button('+', ed.add_layer, 'Add layer'), button('Dup', ed.duplicate_layer, 'Duplicate layer'),
                          button('Del', ed.delete_layer, 'Delete layer'), button('Merge↓', ed.merge_down, 'Merge down'),
                          button('▲', lambda: ed.move_layer(1), 'Move up'),
                          button('▼', lambda: ed.move_layer(-1), 'Move down'),
                          button('Rename', self.rename)))
        ed.structureChanged.connect(self.rebuild)
        ed.stateChanged.connect(self.select_current)
        self.rebuild()

    def rebuild(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for i in reversed(range(len(self.ed.doc.layers))):  # top layer first
            l = self.ed.doc.layers[i]
            it = QTreeWidgetItem(['●' if l.visible else '○', '■' if l.locked else '□', l.name])
            it.setTextAlignment(0, Qt.AlignCenter)
            it.setTextAlignment(1, Qt.AlignCenter)
            it.setToolTip(0, 'Click to show/hide')
            it.setToolTip(1, 'Click to lock/unlock')
            it.setData(2, Qt.UserRole, i)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self.select_current()

    def select_current(self):
        self.tree.blockSignals(True)
        n = len(self.ed.doc.layers)
        it = self.tree.topLevelItem(n - 1 - self.ed.layer)
        if it:
            self.tree.setCurrentItem(it)
        self.tree.blockSignals(False)

    def item_clicked(self, it, col):
        i = it.data(2, Qt.UserRole)
        l = self.ed.doc.layers[i]
        # deferred: the command rebuilds this tree, which must not happen inside its own click signal
        if col == 0:
            QTimer.singleShot(0, lambda: self.ed.set_layer_attr(i, visible=not l.visible))
        elif col == 1:
            QTimer.singleShot(0, lambda: self.ed.set_layer_attr(i, locked=not l.locked))

    def rename(self):
        l = self.ed.doc.layers[self.ed.layer]
        name, ok = QInputDialog.getText(self, 'Rename Layer', 'Name:', text=l.name)
        if ok and name.strip():
            self.ed.set_layer_attr(self.ed.layer, name=name.strip()[:200])


TAG_COLORS = [0x3a7bd5, 0xd5733a, 0x3aa86b, 0xb03ad5, 0xd5c13a, 0xd53a63]


def tag_color(i):
    return QColor(TAG_COLORS[i % len(TAG_COLORS)])


class TagCombo(QComboBox):
    """'All frames' plus the document's tags; keeps its selection across refreshes."""

    def __init__(self, ed):
        super().__init__()
        self.ed = ed

    def refresh(self):
        cur = self.name()
        self.blockSignals(True)
        self.clear()
        self.addItem('All frames', None)
        for i, t in enumerate(self.ed.doc.tags):
            self.addItem(f'{t.name} ({t.start + 1}-{t.end + 1})', t.name)
            self.setItemData(self.count() - 1, tag_color(i), Qt.DecorationRole)
        self.setCurrentIndex(max(0, self.findData(cur)))
        self.blockSignals(False)

    def name(self):
        return self.currentData()


class TimelinePanel(QWidget):
    def __init__(self, ed, canvas):
        super().__init__()
        self.ed, self.canvas = ed, canvas
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setFlow(QListView.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QListView.Static)
        self.list.setIconSize(QSize(96, 48))
        self.list.setFixedHeight(96)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.currentRowChanged.connect(lambda r: r >= 0 and ed.set_frame(r))
        lay.addWidget(self.list)
        self.play_btn = button('▶ Play', self.toggle_play, 'Play/pause (P)')
        self.loop = QCheckBox('Loop')
        self.loop.setChecked(True)
        self.fps = QSpinBox()
        self.fps.setRange(1, 60)
        self.fps.setValue(10)
        self.fps.setSuffix(' fps')
        self.dur = QSpinBox()
        self.dur.setRange(10, 60000)
        self.dur.setSuffix(' ms')
        self.dur.editingFinished.connect(lambda: ed.set_duration(self.dur.value()))
        self.onion = QCheckBox('Onion skin')
        self.onion.toggled.connect(self.set_onion)
        self.label = QLabel()
        self.tag = TagCombo(ed)
        self.tag.setToolTip('Play only this tag')
        self.tag.currentIndexChanged.connect(lambda _: self.pos is not None and self.stop())
        lay.addWidget(row(QLabel('Tags:'), self.tag, button('+ Tag', self.add_tag, 'Tag the current frame'),
                          button('Edit', self.edit_tag), button('Del', self.del_tag, 'Delete the selected tag')))
        lay.addWidget(row(button('+', ed.add_frame, 'Add frame'),
                          button('Dup', lambda: ed.add_frame(True), 'Duplicate frame'),
                          button('Del', ed.delete_frame, 'Delete frame'),
                          button('◀', lambda: ed.move_frame(-1), 'Move frame left'),
                          button('▶', lambda: ed.move_frame(1), 'Move frame right'),
                          self.play_btn, self.loop, self.fps,
                          button('Set all', lambda: ed.set_duration(round(1000 / self.fps.value()), True),
                                 'Set every frame duration from FPS'),
                          QLabel('Frame:'), self.dur, self.onion, self.label))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        self.pos = None  # index into the play sequence while playing
        self.thumb_timer = QTimer(self)
        self.thumb_timer.setSingleShot(True)
        self.thumb_timer.setInterval(300)
        self.thumb_timer.timeout.connect(self.update_current_thumb)
        ed.structureChanged.connect(self.rebuild)
        ed.changed.connect(self.thumb_timer.start)
        ed.stateChanged.connect(self.sync)
        self.rebuild()

    def set_onion(self, v):
        self.canvas.onion = v
        self.canvas.update()

    def thumb(self, i):
        img = render_image(self.ed.composite(i), self.canvas.family, 6, self.canvas.ink, self.canvas.paper)
        pm = QPixmap.fromImage(img).scaled(96, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QIcon(pm)

    def rebuild(self):
        self.list.blockSignals(True)
        self.list.clear()
        for i in range(len(self.ed.doc.frames)):
            it = QListWidgetItem(self.thumb(i), str(i + 1))
            for ti, t in enumerate(self.ed.doc.tags):  # a colored bar per tag: tint the frames it covers
                if t.start <= i <= t.end:
                    c = tag_color(ti)
                    it.setBackground(c)
                    it.setToolTip(t.name)
                    it.setText(f'{i + 1} {t.name}' if i == t.start else str(i + 1))
                    break
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.tag.refresh()
        self.sync()

    def update_current_thumb(self):
        it = self.list.item(self.ed.frame)
        if it:
            it.setIcon(self.thumb(self.ed.frame))

    def sync(self):
        n = len(self.ed.doc.frames)
        if self.list.count() != n:
            self.rebuild()
            return
        self.list.blockSignals(True)
        self.list.setCurrentRow(self.ed.frame)
        self.list.blockSignals(False)
        self.dur.setValue(self.ed.doc.frames[self.ed.frame].duration_ms)
        self.label.setText(f'{self.ed.frame + 1}/{n}')

    # ---- tags ----
    def current_tag(self):
        return next((t for t in self.ed.doc.tags if t.name == self.tag.name()), None)

    def _tag_dialog(self, t=None):
        from .dialogs import TagDialog
        dlg = TagDialog(self, len(self.ed.doc.frames), t or Tag('Tag', self.ed.frame, self.ed.frame))
        if not dlg.exec():
            return None
        new = dlg.tag()
        if any(o.name == new.name and o is not t for o in self.ed.doc.tags):
            self.ed.message.emit(f'A tag named {new.name!r} already exists')
            return None
        return new

    def add_tag(self):
        new = self._tag_dialog()
        if new:
            self.ed.tag_op('Add Tag', lambda tags: tags.append(new))
            self.tag.setCurrentIndex(self.tag.findData(new.name))

    def edit_tag(self):
        t = self.current_tag()
        i = self.ed.doc.tags.index(t) if t else -1
        new = self._tag_dialog(t) if t else None
        if new:
            self.ed.tag_op('Edit Tag', lambda tags: tags.__setitem__(i, new))
            self.tag.setCurrentIndex(self.tag.findData(new.name))

    def del_tag(self):
        t = self.current_tag()
        if t:
            i = self.ed.doc.tags.index(t)
            self.ed.tag_op('Delete Tag', lambda tags: tags.pop(i))

    # ---- playback ----
    def stop(self):
        self.timer.stop()
        self.pos = None
        self.play_btn.setText('▶ Play')

    def toggle_play(self):
        if self.pos is not None:
            self.stop()
            return
        self.ed.flush()
        seq = animate.tag_sequence(self.ed.doc, self.tag.name())
        self.pos = seq.index(self.ed.frame) if self.ed.frame in seq else 0
        self.ed.set_frame(seq[self.pos])
        self.play_btn.setText('⏸ Pause')
        self.timer.start(self.ed.doc.frames[self.ed.frame].duration_ms)

    def tick(self):
        seq = animate.tag_sequence(self.ed.doc, self.tag.name())
        if seq[min(self.pos, len(seq) - 1)] != self.ed.frame and self.ed.frame in seq:
            self.pos = seq.index(self.ed.frame)  # the user moved to another frame
        self.pos += 1
        if self.pos >= len(seq):
            if not self.loop.isChecked():
                self.stop()
                return
            self.pos = 0
        self.ed.set_frame(seq[self.pos])
        self.timer.start(self.ed.doc.frames[self.ed.frame].duration_ms)


class PreviewPanel(QWidget):
    """Plays the composited frames on its own clock; follows edits through `changed`."""

    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.pos = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.view = GridView(8)
        sa = QScrollArea()
        sa.setWidget(self.view)
        sa.setAlignment(Qt.AlignCenter)
        sa.setMinimumSize(280, 180)
        lay.addWidget(sa, 1)
        self.play_btn = button('⏸ Pause', self.toggle, 'Play/pause the preview')
        self.tag = TagCombo(ed)
        self.pingpong = QCheckBox('Ping-pong')
        for sig in (self.tag.currentIndexChanged, self.pingpong.toggled):
            sig.connect(lambda *_: self.restart())
        lay.addWidget(row(self.play_btn, self.tag, self.pingpong))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        ed.structureChanged.connect(self.structure)
        ed.changed.connect(self.show_frame)
        self.structure()
        self.timer.start(self.dur())

    def seq(self):
        return animate.tag_sequence(self.ed.doc, self.tag.name(), self.pingpong.isChecked())

    def dur(self):
        f = self.seq()[min(self.pos, len(self.seq()) - 1)]
        return self.ed.doc.frames[f].duration_ms

    def structure(self):
        self.tag.refresh()
        self.show_frame()

    def restart(self):
        self.pos = 0
        self.show_frame()

    def showEvent(self, ev):
        self.show_frame()

    def show_frame(self):
        if not self.isVisible():  # a hidden dock should not re-render on every stroke
            return
        seq = self.seq()
        self.pos = min(self.pos, len(seq) - 1)
        self.view.set_grid(self.ed.composite(seq[self.pos]))

    def toggle(self):
        playing = self.timer.isActive()
        self.timer.stop() if playing else self.timer.start(self.dur())
        self.play_btn.setText('▶ Play' if playing else '⏸ Pause')

    def tick(self):
        self.pos = (self.pos + 1) % len(self.seq())
        self.show_frame()
        self.timer.start(self.dur())


class ParticlesPanel(QWidget):
    def __init__(self, ed, canvas, place):
        super().__init__()
        self.ed, self.canvas = ed, canvas
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.preset = QComboBox()
        self.preset.addItems(particles.PRESETS)
        lay.addWidget(row(self.preset, button('Add', self.add, 'Add emitter from preset'),
                          button('Remove', self.remove), button('Place (K)', place, 'Place/drag the emitter on the canvas')))
        self.list = QListWidget()
        self.list.setMaximumHeight(90)
        self.list.currentRowChanged.connect(self.select)
        lay.addWidget(self.list)
        form = QFormLayout()
        form.setVerticalSpacing(2)
        self.widgets = {}
        for f in fields(particles.Emitter):
            if f.name == 'shape':
                w = QComboBox()
                w.addItems(['point', 'line', 'area'])
                w.currentTextChanged.connect(lambda v, k=f.name: self.set(k, v))
            elif f.name == 'char_mode':
                w = QComboBox()
                w.addItems(['age', 'random'])
                w.currentTextChanged.connect(lambda v, k=f.name: self.set(k, v))
            elif f.name.startswith('color'):
                w = QPushButton()
                w.clicked.connect(lambda _=False, k=f.name: self.pick_color(k))
            elif f.type in (str, 'str'):
                w = QLineEdit()
                w.textEdited.connect(lambda v, k=f.name: self.set(k, v))
            elif f.type in (int, 'int'):
                w = QSpinBox()
                w.setRange(-1000 if f.name in ('x', 'y') else 0, 1000)
                w.valueChanged.connect(lambda v, k=f.name: self.set(k, v))
            else:
                w = QDoubleSpinBox()
                w.setRange(-1000, 1000)
                w.setDecimals(2)
                w.valueChanged.connect(lambda v, k=f.name: self.set(k, v))
            self.widgets[f.name] = w
            form.addRow(f.name.replace('_', ' ').capitalize(), w)
        holder = QWidget()
        holder.setLayout(form)
        sa = QScrollArea()
        sa.setWidget(holder)
        sa.setWidgetResizable(True)
        lay.addWidget(sa, 1)
        self.seed, self.fps, self.frames = QSpinBox(), QSpinBox(), QSpinBox()
        self.seed.setRange(0, 999999)
        self.fps.setRange(1, 60)
        self.fps.setValue(12)
        self.frames.setRange(1, 1000)
        self.frames.setValue(24)
        self.target = QComboBox()
        self.target.addItems(['New "Particles" layer', 'Current layer'])
        self.play_btn = button('▶ Preview', self.toggle_preview)
        lay.addWidget(row(QLabel('Seed'), self.seed, QLabel('FPS'), self.fps, self.play_btn))
        lay.addWidget(row(QLabel('Bake'), self.frames, QLabel('frames to'), self.target))
        lay.addWidget(row(button('Bake', self.bake, 'Bake frames into the animation')))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)
        ed.emittersChanged.connect(self.refresh)
        self.refresh()

    def current(self):
        i = self.ed.emitter_index
        return self.ed.emitters[i] if 0 <= i < len(self.ed.emitters) else None

    def add(self):
        self.ed.emitters.append(particles.preset(self.preset.currentText(), self.ed.doc.w, self.ed.doc.h))
        self.ed.emitter_index = len(self.ed.emitters) - 1
        self.ed.emittersChanged.emit()

    def remove(self):
        if self.current():
            del self.ed.emitters[self.ed.emitter_index]
            self.ed.emitter_index = min(self.ed.emitter_index, len(self.ed.emitters) - 1)
            self.ed.emittersChanged.emit()

    def select(self, i):
        self.ed.emitter_index = i
        self.load_form()
        self.canvas.update()

    def set(self, key, v):
        e = self.current()
        if e and getattr(e, key) != v:
            setattr(e, key, v)
            if key == 'name':
                self.list.currentItem().setText(v)
            self.canvas.update()

    def pick_color(self, key):
        e = self.current()
        if e:
            c = QColorDialog.getColor(qcolor(getattr(e, key), None), self, key)
            if c.isValid():
                self.set(key, (c.red() << 16) | (c.green() << 8) | c.blue())
                self.load_form()

    def refresh(self):
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.ed.emitters:
            self.list.addItem(e.name)
        self.list.setCurrentRow(self.ed.emitter_index)
        self.list.blockSignals(False)
        self.load_form()

    def load_form(self):
        e = self.current()
        for k, w in self.widgets.items():
            w.setEnabled(e is not None)
            if e is None:
                continue
            v = getattr(e, k)
            w.blockSignals(True)
            if isinstance(w, QComboBox):
                w.setCurrentText(v)
            elif isinstance(w, QPushButton):
                w.setText(f'#{v:06x}')
                w.setStyleSheet(f'background:#{v:06x}; color:{"black" if (v >> 8 & 255) > 128 else "white"};')
            elif isinstance(w, QLineEdit):
                w.setText(v)
            else:
                w.setValue(v)
            w.blockSignals(False)

    def toggle_preview(self):
        if self.timer.isActive():
            self.timer.stop()
            self.play_btn.setText('▶ Preview')
            self.canvas.particle_cells = {}
            self.canvas.update()
        else:
            self.system = particles.System(self.ed.emitters, self.seed.value(), self.fps.value())
            self.timer.start(round(1000 / self.fps.value()))
            self.play_btn.setText('■ Stop')

    def step(self):
        self.system.step()
        self.canvas.particle_cells = self.system.cells(self.ed.doc.w, self.ed.doc.h)
        self.canvas.update()

    def bake(self):
        if self.timer.isActive():
            self.toggle_preview()
        self.ed.bake_particles(self.frames.value(), self.seed.value(), self.fps.value(), self.target.currentIndex() == 0)


class StampsPanel(QWidget):
    """Built-in and user stamps; clicking one asks the window to paste it as a floating selection."""
    chosen = Signal(int, int, object)

    def __init__(self, ed, save):
        super().__init__()
        self.ed = ed
        self.items = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget()
        self.list.itemClicked.connect(self.click)
        self.list.currentRowChanged.connect(self.show_preview)
        lay.addWidget(self.list, 1)
        self.view = GridView(10)
        sa = QScrollArea()
        sa.setWidget(self.view)
        sa.setMinimumHeight(110)
        lay.addWidget(sa)
        lay.addWidget(row(button('Save selection…', save, 'Save the selection as a user stamp'),
                          button('Delete', self.delete, 'Delete the highlighted user stamp')))
        self.refresh()

    def refresh(self):
        self.items = stamps.all_stamps()
        self.list.clear()
        for s in self.items:
            self.list.addItem(f"{s['name']}{' (mine)' if s['user'] else ''}   {s['w']}×{s['h']}")
        self.show_preview(-1)

    def show_preview(self, i):
        s = self.items[i] if 0 <= i < len(self.items) else None
        self.view.set_grid(Grid(s['w'], s['h'], s['cells']) if s else None)

    def click(self, it):
        s = self.items[self.list.row(it)]
        self.chosen.emit(s['w'], s['h'], s['cells'])

    def delete(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.items) and self.items[i]['user']:
            try:
                os.unlink(self.items[i]['path'])
            except OSError:
                pass
            self.refresh()


class NavigatorPanel(QWidget):
    """Minimap of the composited frame with the visible part outlined; click or drag to scroll there."""

    def __init__(self, ed, canvas):
        super().__init__()
        self.ed, self.canvas = ed, canvas
        self.img = None
        self.setMinimumSize(160, 110)
        self.timer = QTimer(self, singleShot=True, interval=80)  # edits arrive in bursts
        self.timer.timeout.connect(self.refresh)
        ed.changed.connect(self.timer.start)
        ed.structureChanged.connect(self.refresh)  # tab switches and new documents must not wait for the debounce
        for sig in (canvas.zoomChanged, canvas.viewChanged):
            sig.connect(lambda *_: self.update())
        self.refresh()

    def refresh(self):
        c = self.canvas
        self.img = render_image(self.ed.composite(), c.family, 6, c.ink, c.paper)
        self.update()

    def target(self):
        """Rectangle the minimap is drawn in: the image scaled to fit, centred."""
        s = min(self.width() / self.img.width(), self.height() / self.img.height())
        w, h = self.img.width() * s, self.img.height() * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def view_rect(self):
        c, t = self.canvas, self.target()
        sa = c.scroll
        vw, vh = sa.viewport().width(), sa.viewport().height()
        fx, fy = sa.horizontalScrollBar().value() / c.width(), sa.verticalScrollBar().value() / c.height()
        return QRectF(t.x() + fx * t.width(), t.y() + fy * t.height(),
                      min(1, vw / c.width()) * t.width(), min(1, vh / c.height()) * t.height())

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.canvas.paper).darker(120))
        if self.img is None or self.canvas.scroll is None:
            return
        t = self.target()
        p.drawImage(t, self.img)
        r = self.view_rect()
        p.fillRect(r, QColor(255, 176, 0, 40))
        p.setPen(QPen(QColor('#ffb000'), 1.5))
        p.drawRect(r)

    def scroll_to(self, pos):
        c, t, sa = self.canvas, self.target(), self.canvas.scroll
        fx = (pos.x() - t.x()) / t.width()
        fy = (pos.y() - t.y()) / t.height()
        sa.horizontalScrollBar().setValue(round(fx * c.width() - sa.viewport().width() / 2))
        sa.verticalScrollBar().setValue(round(fy * c.height() - sa.viewport().height() / 2))

    def mousePressEvent(self, ev):
        if self.img:
            self.scroll_to(ev.position())

    mouseMoveEvent = mousePressEvent


class RulesPanel(QWidget):
    """The document's When/Do rules. Every change goes through doc_op, so it is undoable."""

    def __init__(self, ed, help=None, play=None):
        super().__init__()
        self.ed = ed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        intro = QLabel('When something happens (mouse, click, timer, key), do something to a layer.')
        intro.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(intro, 1)
        if help:
            top.addWidget(button('?', help, 'How rules work'))
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setStyleSheet('QListWidget { font-size: 15px; } QListWidget::item { padding: 8px 6px; }')
        self.list.setToolTip('Double-click a rule to edit it')
        self.list.itemDoubleClicked.connect(lambda _: self.edit())
        lay.addWidget(self.list, 1)
        if play:
            lay.addWidget(button('▶ Play Interactive (F5)', play, 'Try the rules: move the mouse over the canvas'))
        lay.addWidget(row(button('Add', self.add), button('Edit', self.edit), button('Delete', self.delete),
                          button('Up', lambda: self.move(-1)), button('Down', lambda: self.move(1))))
        ed.structureChanged.connect(self.refresh)
        self.refresh()

    def sizeHint(self):
        return QSize(380, 400)

    def refresh(self):
        i = self.list.currentRow()
        self.list.clear()
        for r in self.ed.doc.rules:
            self.list.addItem(interact.explain(r))
        self.list.setCurrentRow(min(i, self.list.count() - 1))

    def ask(self, rule=None):
        dlg = RuleDialog(self.window(), self.ed.doc, rule, None if rule else self.ed.selection)
        while (res := dlg.exec()) == PICK:
            loop = QEventLoop()

            def got(r, keys=dlg.pick_keys):
                for k, v in zip(keys, r or ()):
                    dlg.w[k].setValue(v)
                loop.quit()
            dlg.canvas.start_pick(len(dlg.pick_keys) == 2, got)
            loop.exec()
        return dlg.rules() if res else None

    def add(self):
        if len(self.ed.doc.rules) >= interact.MAX_RULES:
            self.ed.message.emit('Too many rules')
            return
        rs = self.ask()
        if rs:
            self.ed.doc_op('Add Rule', lambda d: d.rules.extend(rs[:interact.MAX_RULES - len(d.rules)]))
            self.list.setCurrentRow(self.list.count() - 1)

    def edit(self):
        i = self.list.currentRow()
        rs = self.ask(self.ed.doc.rules[i]) if i >= 0 else None
        if rs:
            self.ed.doc_op('Edit Rule', lambda d: d.rules.__setitem__(i, rs[0]))

    def delete(self):
        i = self.list.currentRow()
        if i >= 0:
            self.ed.doc_op('Delete Rule', lambda d: d.rules.pop(i))

    def move(self, dy):
        i, j = self.list.currentRow(), self.list.currentRow() + dy
        if 0 <= i < self.list.count() and 0 <= j < self.list.count():
            self.ed.doc_op('Move Rule', lambda d: d.rules.insert(j, d.rules.pop(i)))
            self.list.setCurrentRow(j)
