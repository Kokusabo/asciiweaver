"""Dialogs: New/Resize, Text Box, Shortcuts, Transcribe, Banner."""
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import convert, draw
from .canvas import GridView
from .model import Grid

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
