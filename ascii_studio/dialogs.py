"""Dialogs: New/Resize, Text Box, Shortcuts, Transcribe, Banner."""
import os
import re

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFontComboBox, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QKeySequenceEdit, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea,
                               QSpinBox, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import animate, convert, draw, guide, interact, table
from .canvas import GridView
from .model import Grid, Tag

PRESETS = [('80 × 25', 80, 25), ('80 × 24', 80, 24), ('120 × 40', 120, 40), ('160 × 50', 160, 50)]


def ok_cancel(dlg, layout):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    layout.addWidget(bb)
    return bb


def preview_area(view):
    sa = QScrollArea()
    sa.setWidget(view)
    sa.setAlignment(Qt.AlignCenter)
    sa.setMinimumSize(420, 240)
    return sa


class SizeDialog(QDialog):
    """New canvas, or resize with a 3x3 anchor."""

    def __init__(self, parent, w=80, h=25, resize=False):
        super().__init__(parent)
        self.setWindowTitle('Resize Canvas' if resize else 'New Canvas')
        self.old = (w, h)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItems([p[0] for p in PRESETS] + ['Custom'])
        self.w, self.h = QSpinBox(), QSpinBox()
        for s, v in ((self.w, w), (self.h, h)):
            s.setRange(1, 1000)
            s.setValue(v)
        idx = next((i for i, p in enumerate(PRESETS) if (p[1], p[2]) == (w, h)), len(PRESETS))
        self.preset.setCurrentIndex(idx)
        self.preset.currentIndexChanged.connect(self.apply_preset)
        form.addRow('Preset', self.preset)
        form.addRow('Width', self.w)
        form.addRow('Height', self.h)
        self.anchor = None
        if resize:
            box = QWidget()
            g = QGridLayout(box)
            self.anchor = QButtonGroup(self)
            for i in range(9):
                rb = QRadioButton()
                self.anchor.addButton(rb, i)
                g.addWidget(rb, i // 3, i % 3)
            self.anchor.button(0).setChecked(True)
            form.addRow('Anchor', box)
        lay.addLayout(form)
        ok_cancel(self, lay)

    def apply_preset(self, i):
        if i < len(PRESETS):
            self.w.setValue(PRESETS[i][1])
            self.h.setValue(PRESETS[i][2])

    def values(self):
        w, h = self.w.value(), self.h.value()
        if not self.anchor:
            return w, h, 0, 0
        a = self.anchor.checkedId()
        ax, ay = a % 3, a // 3
        return w, h, (w - self.old[0]) * ax // 2, (h - self.old[1]) * ay // 2


def rows_to_grid(rows, fg=None, bg=None):
    w = max(1, max((len(r) for r in rows), default=1))
    g = Grid(w, max(1, len(rows)))
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            if ch != ' ' or bg is not None:
                g.cells[y * w + x] = (ch, fg, bg)
    return g


class TextBoxDialog(QDialog):
    def __init__(self, parent, ed, w=30, h=0):
        super().__init__(parent)
        self.ed = ed
        self.setWindowTitle('Text Box')
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.text = QPlainTextEdit('Type your text here. It wraps to the box width.')
        left.addWidget(self.text, 1)
        form = QFormLayout()
        self.w, self.h, self.pad = QSpinBox(), QSpinBox(), QSpinBox()
        self.w.setRange(3, 1000)
        self.w.setValue(max(3, w))
        self.h.setRange(0, 1000)
        self.h.setValue(h)
        self.h.setSpecialValueText('auto')
        self.pad.setRange(0, 20)
        self.align, self.valign, self.border = QComboBox(), QComboBox(), QComboBox()
        self.align.addItems(['left', 'center', 'right'])
        self.valign.addItems(['top', 'middle', 'bottom'])
        self.border.addItems(['none'] + draw.BOX_STYLES)
        box = ed.opts['box']
        self.border.setCurrentText(box if box != 'none' else 'single')
        for label, wdg in (('Width', self.w), ('Height', self.h), ('Align', self.align), ('Vertical', self.valign),
                           ('Border', self.border), ('Padding', self.pad)):
            form.addRow(label, wdg)
        left.addLayout(form)
        ok_cancel(self, left)
        lay.addLayout(left)
        self.view = GridView()
        lay.addWidget(preview_area(self.view), 1)
        for sig in (self.text.textChanged, self.w.valueChanged, self.h.valueChanged, self.pad.valueChanged,
                    self.align.currentIndexChanged, self.valign.currentIndexChanged, self.border.currentIndexChanged):
            sig.connect(self.refresh)
        self.refresh()

    def grid(self):
        b = self.border.currentText()
        rows = draw.layout_text(self.text.toPlainText(), self.w.value(), self.h.value(), self.align.currentText(),
                                self.valign.currentText(), None if b == 'none' else b, self.pad.value())
        return rows_to_grid(rows, self.ed.fg, self.ed.bg)

    def refresh(self):
        self.view.set_grid(self.grid())


class TableDialog(QDialog):
    """Edit a grid of cell text and see the box-drawn table. `data` pre-fills it (e.g. from CSV)."""

    def __init__(self, parent, ed, data=None):
        super().__init__(parent)
        self.ed = ed
        self.setWindowTitle('Table')
        data = data or [['Name', 'Value'], ['', '']]
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.cells = QTableWidget()
        self.cells.setMinimumWidth(300)
        left.addWidget(self.cells, 1)
        form = QFormLayout()
        self.rows, self.cols, self.width = QSpinBox(), QSpinBox(), QSpinBox()
        self.rows.setRange(1, table.MAX_ROWS)
        self.cols.setRange(1, table.MAX_COLS)
        self.width.setRange(0, 100)
        self.width.setSpecialValueText('auto')
        self.header = QCheckBox('First row is a header')
        self.header.setChecked(True)
        self.style = QComboBox()
        self.style.addItems(draw.BOX_STYLES)
        self.style.setCurrentText(ed.opts['box'] if ed.opts['box'] in draw.BOX_STYLES else 'single')
        for label, wdg in (('Rows', self.rows), ('Columns', self.cols), ('Column width', self.width), ('Style', self.style)):
            form.addRow(label, wdg)
        form.addRow(self.header)
        left.addLayout(form)
        ok_cancel(self, left)
        lay.addLayout(left)
        self.view = GridView()
        lay.addWidget(preview_area(self.view), 1)
        self.cells.setRowCount(len(data))
        self.cells.setColumnCount(max(map(len, data)))
        for y, r in enumerate(data):
            for x, t in enumerate(r):
                self.cells.setItem(y, x, QTableWidgetItem(t))
        self.rows.setValue(self.cells.rowCount())
        self.cols.setValue(self.cells.columnCount())
        self.rows.valueChanged.connect(self.cells.setRowCount)
        self.cols.valueChanged.connect(self.cells.setColumnCount)
        for sig in (self.cells.cellChanged, self.rows.valueChanged, self.cols.valueChanged, self.width.valueChanged,
                    self.header.toggled, self.style.currentIndexChanged):
            sig.connect(self.refresh)
        self.refresh()

    def data(self):
        return [[(self.cells.item(y, x).text() if self.cells.item(y, x) else '') for x in range(self.cells.columnCount())]
                for y in range(self.cells.rowCount())]

    def lines(self):
        n = self.cols.value()
        return table.build(self.data(), self.style.currentText(), self.header.isChecked(),
                           [self.width.value()] * n if self.width.value() else None)

    def grid(self):
        return rows_to_grid(self.lines(), self.ed.fg, self.ed.bg)

    def refresh(self):
        self.view.set_grid(self.grid())


class ShortcutsDialog(QDialog):
    def __init__(self, parent, actions):
        super().__init__(parent)
        self.setWindowTitle('Keyboard Shortcuts')
        self.resize(460, 560)
        lay = QVBoxLayout(self)
        rows = sorted({(a.text().replace('&', ''), a.shortcut().toString()) for a in actions if not a.shortcut().isEmpty()})
        t = QTableWidget(len(rows), 2)
        t.setHorizontalHeaderLabels(['Action', 'Shortcut'])
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for i, (name, key) in enumerate(rows):
            t.setItem(i, 0, QTableWidgetItem(name))
            t.setItem(i, 1, QTableWidgetItem(key))
        lay.addWidget(t)
        extra = 'Alt+click: pick color · Middle-drag / Space-drag: pan · Ctrl+wheel: zoom\n' \
                'Shift: square/circle, shade down · Arrows: nudge selection · Enter: commit · Esc: cancel'
        lay.addWidget(QLabel(extra))
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def plain(text):
    return text.replace('&', '')


class TwoLine(QStyledItemDelegate):
    """Item text over a dimmer description (UserRole + 1)."""

    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), option.fontMetrics.height() * 2 + 6)

    def paint(self, p, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name, opt.text = opt.text, ''
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, p, opt.widget)
        r = style.subElementRect(QStyle.SE_ItemViewItemText, opt, opt.widget).adjusted(2, 2, 0, 0)
        group = QPalette.Normal if opt.state & QStyle.State_Enabled else QPalette.Disabled
        fg = opt.palette.color(group, QPalette.HighlightedText if opt.state & QStyle.State_Selected else QPalette.Text)
        fm = opt.fontMetrics
        p.save()
        p.setPen(fg)
        p.drawText(r.x(), r.y() + fm.ascent(), name)
        fg.setAlpha(150)
        p.setPen(fg)
        small = p.font()
        small.setPointSizeF(small.pointSizeF() * 0.85)
        p.setFont(small)
        p.drawText(r.x(), r.y() + fm.height() + fm.ascent() - 1, fm.elidedText(index.data(Qt.UserRole + 1) or '', Qt.ElideRight, r.width()))
        p.restore()


class CommandPalette(QDialog):
    """Ctrl+K: type words, Enter runs the first match."""

    def __init__(self, parent, actions):
        super().__init__(parent)
        self.setWindowTitle('Command Palette')
        self.resize(520, 420)
        self.chosen = None
        self.actions = [a for a in actions if plain(a.text()).strip()]
        lay = QVBoxLayout(self)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText('Type a command…')
        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.run)
        lay.addWidget(self.edit)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnCount(2)
        self.tree.setItemDelegateForColumn(0, TwoLine(self.tree))
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.itemActivated.connect(lambda it, _c: self.run(it))
        self.tree.itemClicked.connect(lambda it, _c: self.run(it))
        lay.addWidget(self.tree)
        self.edit.setFocus()
        self.filter('')

    def filter(self, text):
        words = text.lower().split()
        self.tree.clear()
        for a in self.actions:
            name = plain(a.text())
            if all(w in name.lower() for w in words):
                it = QTreeWidgetItem([name, a.shortcut().toString(QKeySequence.NativeText)])
                it.setData(0, Qt.UserRole, a)
                it.setData(0, Qt.UserRole + 1, guide.entry(a.objectName())[1])
                it.setDisabled(not a.isEnabled())
                self.tree.addTopLevelItem(it)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def names(self):
        return [self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())]

    def run(self, item=None):
        item = item or self.tree.currentItem()
        if item and not item.isDisabled():
            self.chosen = item.data(0, Qt.UserRole)
            self.accept()

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Up, Qt.Key_Down):
            QApplication.sendEvent(self.tree, ev)
        else:
            super().keyPressEvent(ev)


class GuideDialog(QDialog):
    """Help > Feature Guide: search and browse what every action does. Try it runs the action (self.chosen)."""

    def __init__(self, parent, actions, topic=None):
        super().__init__(parent)
        self.setWindowTitle('Feature Guide')
        self.resize(900, 520)
        self.chosen = None
        self.entries = [dict(title=t, cat='Concepts', text=x, action=None, keys='') for t, x in guide.TOPICS.items()]
        for a in actions:
            cat, text = guide.entry(a.objectName())
            if plain(a.text()).strip():
                self.entries.append(dict(title=plain(a.text()), cat=cat, text=text, action=a, keys=a.shortcut().toString(QKeySequence.NativeText)))
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search features…  e.g. "flip", "export", "mouse"')
        self.search.textChanged.connect(self.filter)
        lay.addWidget(self.search)
        body = QHBoxLayout()
        lay.addLayout(body, 1)
        self.cats = QListWidget()
        self.cats.setFixedWidth(160)
        self.cats.addItems(['All'] + list(dict.fromkeys(e['cat'] for e in self.entries)))
        self.cats.currentRowChanged.connect(lambda _: self.filter())
        body.addWidget(self.cats)
        self.results = QListWidget()
        self.results.currentRowChanged.connect(self.show_entry)
        body.addWidget(self.results, 1)
        side = QVBoxLayout()
        body.addLayout(side, 1)
        self.title, self.keys, self.text = QLabel(), QLabel(), QLabel()
        self.title.setObjectName('heading')
        self.title.setWordWrap(True)
        self.keys.setObjectName('hint')
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.try_btn = QPushButton('Try it')
        self.try_btn.clicked.connect(self.try_it)
        for w in (self.title, self.keys):
            side.addWidget(w)
        side.addWidget(self.text, 1)
        side.addWidget(self.try_btn)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.cats.setCurrentRow(0)
        if topic:
            self.select(topic)
        self.search.setFocus()

    def filter(self, _=None):
        words = self.search.text().lower().split()
        cat = self.cats.currentItem().text() if self.cats.currentItem() else 'All'
        hits = [e for e in self.entries if cat in ('All', e['cat']) and all(w in (e['title'] + ' ' + e['text']).lower() for w in words)]
        self.shown = sorted(hits, key=lambda e: not all(w in e['title'].lower() for w in words))  # title matches first
        self.results.clear()
        for e in self.shown:
            self.results.addItem(e['title'])
        self.results.setCurrentRow(0)
        self.show_entry(0 if self.shown else -1)

    def select(self, title):
        self.search.clear()
        self.cats.setCurrentRow(0)
        self.results.setCurrentRow(next((i for i, e in enumerate(self.shown) if e['title'] == title), 0))

    def show_entry(self, i):
        e = self.shown[i] if 0 <= i < len(self.shown) else None
        self.title.setText(e['title'] if e else 'No matches')
        self.keys.setText(('Shortcut: ' + e['keys']) if e and e['keys'] else '')
        self.text.setText(e['text'] if e else 'Try another word.')
        self.try_btn.setVisible(bool(e and e['action']))
        self.try_btn.setEnabled(bool(e and e['action'] and e['action'].isEnabled()))

    def try_it(self):
        e = self.shown[self.results.currentRow()]
        if e['action'] and e['action'].isEnabled():
            self.chosen = e['action']
            self.accept()


class PreferencesDialog(QDialog):
    def __init__(self, parent, values):
        super().__init__(parent)
        self.setWindowTitle('Preferences')
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.w, self.h = QSpinBox(), QSpinBox()
        for s, v in ((self.w, values['default_w']), (self.h, values['default_h'])):
            s.setRange(1, 1000)
            s.setValue(v)
        size = QHBoxLayout()
        size.addWidget(self.w)
        size.addWidget(QLabel('×'))
        size.addWidget(self.h)
        form.addRow('Default canvas size', size)
        self.font = QFontComboBox()
        self.font.setFontFilters(QFontComboBox.MonospacedFonts)
        self.font.setCurrentFont(values['font'])
        form.addRow('Canvas font', self.font)
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 120)
        self.autosave.setSpecialValueText('Off')
        self.autosave.setSuffix(' min')
        self.autosave.setValue(values['autosave'])
        form.addRow('Autosave every', self.autosave)
        self.grid = QSpinBox()
        self.grid.setRange(1, 50)
        self.grid.setValue(values['grid'])
        form.addRow('Grid spacing (cells)', self.grid)
        self.show_start = QCheckBox('Show the start screen on launch')
        self.show_start.setChecked(values['show_start'])
        form.addRow(self.show_start)
        lay.addLayout(form)
        ok_cancel(self, lay)

    def values(self):
        return dict(default_w=self.w.value(), default_h=self.h.value(), font=self.font.currentFont().family(),
                    autosave=self.autosave.value(), grid=self.grid.value(), show_start=self.show_start.isChecked())


class ShortcutEditor(QDialog):
    """Rebind every action. Conflicts are flagged and block OK."""

    def __init__(self, parent, rows, defaults):
        """rows: {name: [key strings]} current; defaults: {name: [key strings]}."""
        super().__init__(parent)
        self.setWindowTitle('Edit Shortcuts')
        self.resize(520, 600)
        self.defaults, self.names = defaults, sorted(rows)
        lay = QVBoxLayout(self)
        self.table = QTableWidget(len(self.names), 2)
        self.table.setHorizontalHeaderLabels(['Action', 'Shortcut'])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 190)
        self.edits, self.orig = [], rows
        for i, n in enumerate(self.names):
            self.table.setItem(i, 0, QTableWidgetItem(n))
            e = QKeySequenceEdit()
            e.setMaximumSequenceLength(1)
            e.setClearButtonEnabled(True)
            e.setKeySequence(QKeySequence(rows[n][0] if rows[n] else ''))
            e.keySequenceChanged.connect(self.check)
            self.table.setCellWidget(i, 1, e)
            self.edits.append(e)
        lay.addWidget(self.table)
        self.note = QLabel()
        lay.addWidget(self.note)
        row = QHBoxLayout()
        reset = QPushButton('Reset to defaults')
        reset.clicked.connect(self.reset)
        row.addWidget(reset)
        row.addStretch()
        lay.addLayout(row)
        self.bb = ok_cancel(self, lay)
        self.check()

    def reset(self):
        for n, e in zip(self.names, self.edits):
            d = self.defaults[n]
            e.setKeySequence(QKeySequence(d[0] if d else ''))
        self.orig = self.defaults

    def current(self):
        """{name: [keys]}; an untouched edit keeps the action's extra bindings (e.g. Redo's Ctrl+Y)."""
        out = {}
        for n, e in zip(self.names, self.edits):
            k = e.keySequence().toString()
            old = self.orig[n]
            out[n] = old if old and k == old[0] else [k] if k else []
        return out

    def conflicts(self):
        seen = {}
        for n, keys in self.current().items():
            for k in keys:
                seen.setdefault(k, []).append(n)
        return {k: ns for k, ns in seen.items() if len(ns) > 1}

    def check(self, *_):
        bad = self.conflicts()
        flagged = {n for ns in bad.values() for n in ns}
        for i, n in enumerate(self.names):
            self.table.item(i, 0).setBackground(Qt.darkRed if n in flagged else Qt.transparent)
        self.note.setText('Conflict: ' + '; '.join(f'{k} ({" / ".join(ns)})' for k, ns in bad.items()) if bad else '')
        self.bb.button(QDialogButtonBox.Ok).setEnabled(not bad)


class TranscribeDialog(QDialog):
    """Image / animated GIF to ASCII with live preview. result: 'new' (new document) or 'layer' (floating paste)."""

    def __init__(self, parent, start_dir=''):
        super().__init__(parent)
        self.setWindowTitle('Transcribe Image / GIF → ASCII')
        self.img = None
        self.path = ''
        self.start_dir = start_dir
        self.result_kind = None
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.file_label = QLabel('No image loaded')
        self.file_label.setWordWrap(True)
        left.addWidget(QPushButton('Open Image…', clicked=self.browse))
        left.addWidget(self.file_label)
        form = QFormLayout()
        self.mode = QComboBox()
        for label, m in (('Density ramp', 'ramp'), ('Half-block ▀ (true color)', 'halfblock'),
                         ('Braille 2×4', 'braille'), ('Edges (Sobel)', 'edges')):
            self.mode.addItem(label, m)
        self.width = QSpinBox()
        self.width.setRange(4, 500)  # braille at 1000 cols freezes the UI
        self.width.setValue(80)
        self.ramp = QComboBox()
        self.ramp.addItems(list(convert.RAMPS) + ['Custom'])
        self.custom = QLineEdit(convert.RAMPS['Standard'])
        self.custom.setPlaceholderText('light → dense')
        self.invert, self.dither, self.color = QCheckBox('Invert'), QCheckBox('Floyd–Steinberg dither'), QCheckBox('Color')
        self.color.setChecked(True)
        self.bright = QSpinBox()
        self.bright.setRange(-128, 128)
        self.contrast = QDoubleSpinBox()
        self.contrast.setRange(0.1, 4.0)
        self.contrast.setSingleStep(0.1)
        self.contrast.setValue(1.0)
        for label, w in (('Mode', self.mode), ('Width (cols)', self.width), ('Charset', self.ramp),
                         ('Custom chars', self.custom), ('Brightness', self.bright), ('Contrast', self.contrast)):
            form.addRow(label, w)
        left.addLayout(form)
        for w in (self.invert, self.dither, self.color):
            left.addWidget(w)
        self.info = QLabel()
        left.addWidget(self.info)
        left.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.new_btn = bb.addButton('New Document', QDialogButtonBox.AcceptRole)
        self.layer_btn = bb.addButton('Paste into Layer', QDialogButtonBox.AcceptRole)
        self.new_btn.clicked.connect(lambda: self.finish('new'))
        self.layer_btn.clicked.connect(lambda: self.finish('layer'))
        bb.rejected.connect(self.reject)
        left.addWidget(bb)
        lay.addLayout(left)
        self.view = GridView(8)
        lay.addWidget(preview_area(self.view), 1)
        self.resize(1100, 640)
        self.timer = QTimer(self, singleShot=True, interval=150, timeout=self.refresh)
        for sig in (self.mode.currentIndexChanged, self.width.valueChanged, self.ramp.currentIndexChanged,
                    self.custom.textChanged, self.invert.toggled, self.dither.toggled, self.color.toggled,
                    self.bright.valueChanged, self.contrast.valueChanged):
            sig.connect(lambda *_: self.timer.start())
        self.set_buttons()

    def set_buttons(self):
        self.new_btn.setEnabled(self.img is not None)
        self.layer_btn.setEnabled(self.img is not None)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open Image', self.start_dir,
                                              'Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff);;All files (*)')
        if path:
            self.load(path)

    def load(self, path):
        try:
            self.img = convert.load_image(path)
        except ValueError as e:
            QMessageBox.warning(self, 'Transcribe', f'Could not open image:\n{e}')
            return False
        self.path = path
        n = getattr(self.img, 'n_frames', 1)
        self.file_label.setText(f'{path}\n{self.img.width}×{self.img.height}, {n} frame(s)')
        self.set_buttons()
        self.refresh()
        return True

    def opts(self):
        name = self.ramp.currentText()
        ramp = self.custom.text() if name == 'Custom' else convert.RAMPS[name]
        return dict(width=self.width.value(), mode=self.mode.currentData(), ramp=ramp, invert=self.invert.isChecked(),
                    brightness=self.bright.value(), contrast=self.contrast.value(), dither=self.dither.isChecked(),
                    color=self.color.isChecked())

    def refresh(self):
        if self.img is None:
            return
        self.img.seek(0)
        g = convert.image_to_grid(self.img, **self.opts())
        self.view.set_grid(g)
        self.info.setText(f'Result: {g.w}×{g.h} cells')

    def frames(self):
        return convert.gif_to_frames(self.img, **self.opts())

    def finish(self, kind):
        self.result_kind = kind
        if kind == 'layer':
            self.timer.stop()
            self.refresh()  # the preview may be stale (debounced); paste exactly what it shows
        self.accept()

    def preview_grid(self):
        return self.view.grid


class BannerDialog(QDialog):
    def __init__(self, parent, ed, start_dir=''):
        super().__init__(parent)
        self.ed = ed
        self.start_dir = start_dir
        self.fonts = {}
        self.setWindowTitle('Banner Text')
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.text = QPlainTextEdit('HELLO')
        self.text.setMaximumHeight(90)
        left.addWidget(self.text)
        form = QFormLayout()
        self.style = QComboBox()
        self.style.addItems(convert.STYLES)
        form.addRow('Style', self.style)
        left.addLayout(form)
        left.addWidget(QPushButton('Load FIGlet font (.flf)…', clicked=self.load_font))
        left.addStretch()
        ok_cancel(self, left)
        lay.addLayout(left)
        self.view = GridView()
        lay.addWidget(preview_area(self.view), 1)
        self.resize(900, 400)
        self.text.textChanged.connect(self.refresh)
        self.style.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def load_font(self):
        path, _ = QFileDialog.getOpenFileName(self, 'FIGlet Font', self.start_dir, 'FIGlet fonts (*.flf);;All files (*)')
        if path:
            self.add_font(path)

    def add_font(self, path):
        try:
            with open(path, 'rb') as f:
                data = f.read(8 * 1024 * 1024 + 1)
            if len(data) > 8 * 1024 * 1024:
                raise ValueError('font file too large')
            font = convert.parse_flf(data.decode('utf-8', 'replace'))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, 'Banner', f'Could not load font:\n{e}')
            return
        name = 'FIGlet: ' + os.path.basename(path)
        self.fonts[name] = font
        if self.style.findText(name) < 0:
            self.style.addItem(name)
        self.style.setCurrentText(name)

    def grid(self):
        text = self.text.toPlainText()[:500]
        s = self.style.currentText()
        rows = convert.render_figlet(self.fonts[s], text) if s in self.fonts else convert.render_banner(text, s)
        rows = [r[:1000] for r in rows[:1000]] or ['']
        return rows_to_grid(rows, self.ed.fg, self.ed.bg)

    def refresh(self):
        self.view.set_grid(self.grid())


class TagDialog(QDialog):
    """Name, 1-based frame range and mode of one frame tag."""

    def __init__(self, parent, nframes, tag):
        super().__init__(parent)
        self.setWindowTitle('Frame Tag')
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(tag.name)
        self.name.setMaxLength(100)
        self.start, self.end = QSpinBox(), QSpinBox()
        for sp, v in ((self.start, tag.start), (self.end, tag.end)):
            sp.setRange(1, nframes)
            sp.setValue(v + 1)
        self.mode = QComboBox()
        self.mode.addItems(['loop', 'pingpong'])
        self.mode.setCurrentText(tag.mode)
        for label, w in (('Name', self.name), ('From frame', self.start), ('To frame', self.end), ('Mode', self.mode)):
            form.addRow(label, w)
        lay.addLayout(form)
        ok_cancel(self, lay)

    def tag(self):
        a, b = sorted((self.start.value(), self.end.value()))
        return Tag(self.name.text().strip() or 'Tag', a - 1, b - 1, self.mode.currentText())


class TweenDialog(QDialog):
    """Generate or overwrite frames of one layer with a movement or fade."""

    def __init__(self, parent, ed):
        super().__init__(parent)
        self.setWindowTitle('Tween')
        d = ed.doc
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.layer = QComboBox()
        self.layer.addItems([l.name for l in d.layers])
        self.layer.setCurrentIndex(ed.layer)
        self.start = QSpinBox()
        self.start.setRange(1, len(d.frames))
        self.start.setValue(ed.frame + 1)
        self.count = QSpinBox()
        self.count.setRange(2, 500)
        self.count.setValue(10)
        self.effect = QComboBox()
        self.effect.addItems(animate.EFFECTS)
        self.edge = QComboBox()
        self.edge.addItems(animate.EDGES)
        self.dx, self.dy = QSpinBox(), QSpinBox()
        for sp in (self.dx, self.dy):
            sp.setRange(-1000, 1000)
        self.dx.setValue(10)
        self.rows = {}
        for key, label, w in (('layer', 'Layer', self.layer), ('start', 'Start frame', self.start),
                              ('count', 'Frames', self.count), ('effect', 'Effect', self.effect),
                              ('dx', 'Move X', self.dx), ('dy', 'Move Y', self.dy), ('edge', 'Edge', self.edge)):
            form.addRow(label, w)
            self.rows[key] = (form.labelForField(w), w)
        lay.addLayout(form)
        ok_cancel(self, lay)
        self.effect.currentTextChanged.connect(self.sync)
        self.sync()

    def sync(self):
        e = self.effect.currentText()
        for k, on in (('dx', e == 'move'), ('dy', e == 'move'), ('edge', e.startswith('slide'))):
            for w in self.rows[k]:
                w.setVisible(on)

    def params(self):
        return dict(layer=self.layer.currentIndex(), start=self.start.value() - 1, n=self.count.value(),
                    effect=self.effect.currentText(), dx=self.dx.value(), dy=self.dy.value(), edge=self.edge.currentText())


def parse_color(t, blank=...):
    """'' -> blank, 'none' -> None (default color), '#rrggbb' -> int."""
    t = t.strip().lower()
    if not t:
        return blank
    if t == 'none':
        return None
    if re.fullmatch(r'#[0-9a-f]{6}', t):
        return int(t[1:], 16)
    raise ValueError(f'bad color {t!r}: use #rrggbb or none')


class ReplaceDialog(QDialog):
    """Find a char and/or colors and replace them. Blank find fields match anything, blank replacements change nothing."""

    def __init__(self, parent, ch='', fg='', bg='', rfg=''):
        super().__init__(parent)
        self.setWindowTitle('Replace')
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.f = [QLineEdit(ch), QLineEdit(fg), QLineEdit(bg)]
        self.r = [QLineEdit(), QLineEdit(rfg), QLineEdit()]
        for e in (self.f[0], self.r[0]):
            e.setMaxLength(1)
        for e in self.f[1:] + self.r[1:]:
            e.setPlaceholderText('#rrggbb or none')
        for label, a, b in (('Char', self.f[0], self.r[0]), ('Foreground', self.f[1], self.r[1]), ('Background', self.f[2], self.r[2])):
            form.addRow(label, row_of(a, QLabel('→'), b))
        self.scope = QComboBox()
        for label, v in (('This layer', 'layer'), ('All layers (this frame)', 'layers'), ('All frames', 'frames')):
            self.scope.addItem(label, v)
        form.addRow('In', self.scope)
        lay.addLayout(form)
        self.err = QLabel()
        lay.addWidget(self.err)
        ok_cancel(self, lay)

    def accept(self):
        try:
            self.values()
        except ValueError as e:
            self.err.setText(str(e))
            return
        super().accept()

    def values(self):
        """(find, repl, scope) as draw.replace_cells wants them."""
        find = (self.f[0].text() or ..., parse_color(self.f[1].text()), parse_color(self.f[2].text()))
        repl = (self.r[0].text() or ..., parse_color(self.r[1].text()), parse_color(self.r[2].text()))
        return find, repl, self.scope.currentData()


def row_of(*widgets):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        lay.addWidget(x)
    return w


PICK = 2  # RuleDialog result: the user pressed a Pick button


class RuleDialog(QDialog):
    """Pick a trigger, an action and a target. Only the settings that apply are shown; coordinates can be dragged on the canvas."""
    RECT = ['x', 'y', 'w', 'h']
    SHOWN = {'timer': ['ms'], 'hover': RECT, 'leave': RECT, 'click': RECT, 'key': ['key'], 'look_at': ['radius', 'tag'],
             'follow': ['lag'], 'play_tag': ['tag'], 'set_text': ['tx', 'ty', 'text'], 'goto_frame': ['frame']}
    NEEDS_TARGET = {'look_at', 'follow', 'show_layer', 'hide_layer', 'toggle_layer', 'set_text'}
    LABELS = {'ms': 'Every (ms)', 'x': 'Region X', 'y': 'Region Y', 'w': 'Region width', 'h': 'Region height', 'key': 'Key',
              'radius': 'Max radius (cells)', 'tag': 'Frame tag', 'lag': 'Lag (0-1)', 'tx': 'Text X', 'ty': 'Text Y',
              'text': 'Text', 'frame': 'Frame'}
    TRIGGER_NAMES = {'start': '▶  Play starts', 'timer': '⏱  Every few seconds', 'mouse_move': '↗  Mouse moves',
                     'hover': '◎  Mouse enters an area', 'leave': '◌  Mouse leaves an area', 'click': '⊹  You click an area', 'key': '⌨  You press a key'}
    ACTION_NAMES = {'look_at': '◉  Look at the cursor', 'follow': '➤  Follow the cursor', 'play_tag': '▶  Play a frame tag',
                    'show_layer': '☀  Show a layer', 'hide_layer': '☾  Hide a layer', 'toggle_layer': '⇄  Toggle a layer',
                    'set_text': 'T  Show some text', 'goto_frame': '⏭  Jump to a frame'}
    PICK = {'x': RECT, 'y': RECT, 'w': RECT, 'h': RECT, 'tx': ['tx', 'ty'], 'ty': ['tx', 'ty']}

    def __init__(self, parent, doc, rule=None, sel=None):
        super().__init__(parent)
        self.canvas = getattr(parent, 'canvas', None)
        self.setWindowTitle('Edit Rule' if rule else 'Add Rule')
        self.setMinimumSize(640, 520)
        f = self.font()
        f.setPointSize(f.pointSize() + 2)
        self.setFont(f)
        self.new = rule is None
        rule = rule or {'trigger': 'mouse_move', 'action': 'look_at', 'target': '', 'params': {}}
        p = dict(zip(self.RECT, sel)) if sel else {}  # the selection pre-fills the region
        p.update(rule.get('params', {}))
        lay = QVBoxLayout(self)
        self.preview = QLabel()
        pf = self.preview.font()
        pf.setPointSize(pf.pointSize() + 4)
        pf.setBold(True)
        self.preview.setFont(pf)
        self.preview.setWordWrap(True)
        lay.addWidget(self.preview)
        self.trigger, self.action, self.target = QComboBox(), QComboBox(), QComboBox()
        for combo, names, cur in ((self.trigger, self.TRIGGER_NAMES, rule['trigger']), (self.action, self.ACTION_NAMES, rule['action'])):
            for k, label in names.items():
                combo.addItem(label, k)
            combo.setCurrentIndex(combo.findData(cur))
        names = [l.name for l in doc.layers]
        self.target.addItems(names + ([rule['target']] if rule.get('target') and rule['target'] not in names else []))
        self.target.setCurrentText(rule.get('target', ''))
        self.w = {}
        for k in ('ms', 'x', 'y', 'w', 'h', 'radius', 'tx', 'ty', 'frame'):
            self.w[k] = sp = QSpinBox()
            sp.setRange(*{'ms': (10, 600000), 'w': (1, 1000), 'h': (1, 1000), 'frame': (1, len(doc.frames))}.get(k, (0, 1000)))
            sp.setValue({'ms': 1000, 'w': 4, 'h': 3, 'radius': 2}.get(k, 0) if k not in p else p[k] + (k == 'frame'))
        self.w['lag'] = QDoubleSpinBox()
        self.w['lag'].setRange(0, 1)
        self.w['lag'].setSingleStep(0.05)
        self.w['lag'].setValue(p.get('lag', 0.5))
        self.w['key'] = QLineEdit(p.get('key', ''))
        self.w['key'].setMaxLength(1)
        self.w['text'] = QLineEdit(p.get('text', ''))
        self.w['text'].setMaxLength(200)
        self.w['tag'] = QComboBox()
        self.w['tag'].addItems(['(none)'] + [t.name for t in doc.tags])
        if p.get('tag') in [t.name for t in doc.tags]:
            self.w['tag'].setCurrentText(p['tag'])
        when, do, on = QFormLayout(), QFormLayout(), QFormLayout()
        self.sections = []
        for title, hint, form, head in (
                ('When', 'What sets the rule off. Use ⌖ to drag an area on the canvas.', when, ('Trigger', self.trigger)),
                ('Do', 'What happens when it does.', do, ('Action', self.action)),
                ('On', 'The layer or frame tag it affects.', on, None)):
            h = QLabel(title)
            h.setObjectName('heading')
            t = QLabel(hint)
            t.setObjectName('hint')
            t.setWordWrap(True)
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(h)
            bl.addWidget(t)
            bl.addLayout(form)
            lay.addWidget(box)
            self.sections.append(box)
            if head:
                form.addRow(*head)
        self.target_row = (QLabel('Layer'), self.target)
        on.addRow(*self.target_row)
        self.rows = {}
        for k, w in self.w.items():
            lab = QLabel(self.LABELS[k])
            cell = w
            if k in self.PICK:
                b = QPushButton('⌖ Pick on canvas')
                b.setToolTip('Hides this dialog; drag on the canvas' if len(self.PICK[k]) == 4 else 'Hides this dialog; click a cell on the canvas')
                b.setStyleSheet('padding: 2px 10px')
                b.setEnabled(self.canvas is not None)
                b.clicked.connect(lambda _=False, ks=self.PICK[k]: self.pick(ks))
                cell = row_of(w, b)
            (when if k in ('ms', 'key', *self.RECT) else on if k == 'tag' else do).addRow(lab, cell)
            self.rows[k] = (lab, cell)
        self.warn = QLabel()
        self.warn.setObjectName('hint')
        self.warn.setWordWrap(True)
        lay.addWidget(self.warn)
        self.pair_box = QCheckBox('Also add the matching "mouse leaves" rule that undoes it')
        self.pair_box.setChecked(True)
        self.pair_box.setVisible(False)
        lay.addWidget(self.pair_box)
        self.vis = {l.name: l.visible for l in doc.layers}
        lay.addStretch()
        ok_cancel(self, lay)
        self.trigger.currentIndexChanged.connect(self.sync)
        self.action.currentIndexChanged.connect(self.sync)
        for w in (self.target, *self.w.values()):
            for sig in ('currentTextChanged', 'valueChanged', 'textChanged'):
                if hasattr(w, sig):
                    getattr(w, sig).connect(self.sync)
        self.finished.connect(lambda res: res == PICK or self.highlight([]))
        self.sync()

    def shown(self):
        return self.SHOWN.get(self.trigger.currentData(), []) + self.SHOWN.get(self.action.currentData(), [])

    def sync(self):
        shown = self.shown()
        for k, ws in self.rows.items():
            for w in ws:
                w.setVisible(k in shown)
        needs = self.action.currentData() in self.NEEDS_TARGET
        for w in self.target_row:
            w.setVisible(needs)
        self.sections[2].setVisible(needs or 'tag' in shown)
        r = self.rule()
        self.preview.setText(interact.explain(r))
        v = self.vis.get(r['target'])
        a = r['action']
        self.warn.setText('This layer is already visible, so showing it changes nothing. Hide it first (eye icon in Layers) or use Toggle.'
                          if a == 'show_layer' and v else
                          'This layer is already hidden, so hiding it changes nothing. Show it first (eye icon in Layers) or use Toggle.'
                          if a == 'hide_layer' and v is False else '')
        self.pair_box.setVisible(self.new and r['trigger'] == 'hover' and a in ('show_layer', 'hide_layer'))
        p = r['params']
        self.highlight(([(p['x'], p['y'], p['w'], p['h'])] if 'x' in p else []) +
                       ([(p['tx'], p['ty'], max(1, len(p.get('text', ''))), 1)] if 'tx' in p else []))

    def highlight(self, rects):
        if self.canvas:
            self.canvas.rule_hl = rects
            self.canvas.update()

    def pick(self, keys):
        """Close with PICK; RulesPanel.ask() runs the canvas pick, then exec()s this same dialog again with fields kept.
        Hiding a modal dialog instead ends its exec() on X11, which lost the rule."""
        self.pick_keys = keys
        self.done(PICK)

    def rules(self):
        """The rule, plus its matching 'leave' rule when the pair box is ticked."""
        r = self.rule()
        if self.pair_box.isHidden() or not self.pair_box.isChecked():
            return [r]
        return [r, dict(r, trigger='leave', action='hide_layer' if r['action'] == 'show_layer' else 'show_layer', params=dict(r['params']))]

    def rule(self):
        params = {}
        for k in self.shown():
            w = self.w[k]
            v = w.currentText() if k == 'tag' else w.text() if k in ('key', 'text') else w.value()
            if k == 'frame':
                v -= 1
            if v not in ('', '(none)'):
                params[k] = v
        a = self.action.currentData()
        return {'trigger': self.trigger.currentData(), 'target': self.target.currentText() if a in self.NEEDS_TARGET else '',
                'action': a, 'params': params}
