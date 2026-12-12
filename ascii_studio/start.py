"""Start screen: animated ASCII logo over a particle field, quick actions, recent files, theme picker."""
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from . import convert, particles, theme
from .canvas import DEFAULT_FONT, cell_size, make_font, paint_grid
from .dialogs import PRESETS
from .model import Grid, lerp_color

TAGLINE = 'draw · transcribe · animate · banners · particles · ansi'


def hexint(s):
    return int(s[1:], 16)


class Logo(QWidget):
    """The app name in the built-in banner font, color-graded across, over twinkling stars and digital rain."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.font_ = make_font(DEFAULT_FONT, 14)
        self.cw, self.chh = cell_size(self.font_)
        self.art = convert.render_banner('ASCIIWEAVER', 'shadow')
        self.system = None
        self.timer = QTimer(self, interval=80, timeout=self.tick)

    def start(self):
        self.reset()
        self.timer.start()

    def stop(self):
        self.timer.stop()

    def resizeEvent(self, ev):
        self.reset()

    def reset(self):
        """Rebuild the particle field for the current size and theme."""
        self.cols, self.rows = max(1, self.width() // self.cw), max(1, self.height() // self.chh)
        t = theme.CURRENT
        stars = particles.preset('Starfield', self.cols, self.rows)
        stars.color_start, stars.color_end = hexint(t['accent2']), hexint(t['mid'])
        rain = particles.preset('Matrix rain', self.cols, self.rows)
        rain.rate, rain.color_start, rain.color_end = 6, hexint(t['accent']), hexint(t['mid'])
        self.system = particles.System([stars, rain], seed=7, fps=12)
        for _ in range(30):  # open on a populated sky, not an empty one
            self.system.step()
        self.update()

    def tick(self):
        self.system.step()
        self.update()

    def frame(self):
        """Grid for the current animation frame."""
        t = theme.CURRENT
        g = Grid(self.cols, self.rows)
        for (x, y), c in self.system.cells(self.cols, self.rows).items():
            g.set(x, y, c)
        aw, ah = len(self.art[0]), len(self.art)
        ox, oy = (self.cols - aw) // 2, (self.rows - ah - 2) // 2
        a, b, shade = hexint(t['accent']), hexint(t['accent2']), hexint(t['mid'])
        for y, row in enumerate(self.art):
            for x, ch in enumerate(row):
                if ch != ' ':
                    g.set(ox + x, oy + y, (ch, shade if ch == '░' else lerp_color(a, b, x / max(1, aw - 1)), None))
        tx = (self.cols - len(TAGLINE)) // 2
        for i, ch in enumerate(TAGLINE):
            g.set(tx + i, oy + ah + 1, (ch, hexint(t['text']), None))
        return g

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.CURRENT['paper']))
        if self.system:
            p.setFont(self.font_)
            p.translate((self.width() - self.cols * self.cw) // 2, (self.height() - self.rows * self.chh) // 2)
            paint_grid(p, self.frame(), self.cw, self.chh, QColor(theme.CURRENT['ink']))


def card(title):
    f = QFrame()
    f.setObjectName('card')
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 16)
    h = QLabel(title)
    h.setObjectName('heading')
    lay.addWidget(h)
    return f, lay


def big_button(text, slot):
    b = QPushButton(text)
    b.setObjectName('big')
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda _=False: slot())
    return b


class StartScreen(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 24)
        lay.setSpacing(16)
        self.logo = Logo()
        lay.addWidget(self.logo, 1)
        cards = QHBoxLayout()
        cards.setSpacing(16)
        lay.addLayout(cards)

        self.recover, self.recover_lay = card('Recover')
        self.recover_lay.setSpacing(6)
        self.recover.hide()
        cards.addWidget(self.recover, 1)

        create, cl = card('Create')
        for label, w, h in PRESETS[:1] + PRESETS[2:]:
            cl.addWidget(big_button(f'✚   New canvas  {label}', lambda w=w, h=h: win.from_start(win.start_new, w, h)))
        cl.addWidget(big_button('⚙   Custom size…', lambda: win.from_start(win.new_doc)))
        cl.addStretch()
        cards.addWidget(create, 1)

        tr, tl = card('Open & transcribe')
        tl.addWidget(big_button('⇪   Open file…', lambda: win.from_start(win.open_dialog)))
        tl.addWidget(big_button('▤   Image / GIF → ASCII…', lambda: win.from_start(win.transcribe)))
        tl.addWidget(big_button('A   Banner text…', lambda: win.from_start(win.banner)))
        tl.addWidget(big_button('◉   Interactive eye demo', lambda: win.from_start(win.open_template, 'eye-follows-cursor')))
        tl.addWidget(big_button('?   New here? Open the feature guide', win.feature_guide))
        tl.addWidget(big_button('→   Continue to editor', lambda: win.show_start(False)))
        tl.addStretch()
        cards.addWidget(tr, 1)

        rc, rl = card('Recent files')
        self.recent = QListWidget()
        self.recent.itemClicked.connect(lambda it: win.from_start(win.open_recent, it.data(Qt.UserRole)))
        rl.addWidget(self.recent, 1)
        cards.addWidget(rc, 1)

        lk, ll = card('Look')
        self.theme = QComboBox()
        self.theme.addItems(list(theme.THEMES))
        self.theme.textActivated.connect(win.set_theme)
        ll.addWidget(self.theme)
        tip = QLabel('F1 lists every shortcut.\nHelp → Feature Guide explains every tool.\nCtrl+wheel zooms, Space+drag pans.\nFile → Start Screen comes back here.')
        tip.setObjectName('hint')
        ll.addWidget(tip)
        ll.addStretch()
        cards.addWidget(lk, 1)

    def refresh(self):
        self.theme.setCurrentText(theme.CURRENT['name'])
        self.recent.clear()
        for p in self.win.recent():
            it = QListWidgetItem(os.path.basename(p))
            it.setToolTip(p)
            it.setData(Qt.UserRole, p)
            self.recent.addItem(it)
        if not self.recent.count():
            it = QListWidgetItem('No recent files yet')
            it.setFlags(Qt.ItemIsEnabled)  # a disabled item would be drawn in the dim disabled color
            it.setForeground(QColor(theme.CURRENT['accent2']))
            self.recent.addItem(it)
        self.refresh_recover()

    def refresh_recover(self):
        lay = self.recover_lay
        while lay.count() > 1:  # keep the heading
            w = lay.takeAt(1).widget()
            if w:
                w.deleteLater()
        found = self.win.leftovers()
        self.recover.setVisible(bool(found))
        for sid, mtime in found[:5]:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QLabel('Autosave ' + time.strftime('%b %d %H:%M', time.localtime(mtime))), 1)
            o, d = QPushButton('Open'), QPushButton('Delete')
            o.clicked.connect(lambda _=False, sid=sid: self.win.from_start(self.win.recover, sid))
            d.clicked.connect(lambda _=False, sid=sid: (self.win.drop_autosave(sid), self.refresh_recover()))
            h.addWidget(o)
            h.addWidget(d)
            lay.addWidget(row)
        lay.addStretch()
