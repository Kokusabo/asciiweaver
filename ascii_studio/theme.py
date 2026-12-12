"""Built-in themes: palette + stylesheet for the UI, ink/paper for the canvas, and glyph icons."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

THEMES = {
    'Midnight': dict(window='#1c1e26', base='#14161c', text='#d6d9e2', mid='#2b2f3b', accent='#7aa2f7',
                     accent2='#bb9af7', ink='#d6d9e2', paper='#101217', dark=True, font=''),
    'Phosphor': dict(window='#07110a', base='#030904', text='#8cffa6', mid='#143a1d', accent='#33ff66',
                     accent2='#c6ff4d', ink='#33ff66', paper='#010401', dark=True, font='DejaVu Sans Mono'),
    'Synthwave': dict(window='#1b1033', base='#120a25', text='#f4e9ff', mid='#34205c', accent='#ff3ec8',
                      accent2='#2de2e6', ink='#f4e9ff', paper='#0c0619', dark=True, font=''),
    'Paper': dict(window='#ece6d8', base='#faf7f0', text='#2b2a26', mid='#d3cab6', accent='#c2410c',
                  accent2='#0f766e', ink='#2b2a26', paper='#fffdf7', dark=False, font=''),
}
DEFAULT = 'Midnight'
CURRENT = dict(THEMES[DEFAULT], name=DEFAULT)

_QSS = '''
* {{ {font} }}
QMainWindow::separator {{ background: {mid}; width: 2px; height: 2px; }}
QDockWidget::title {{ background: {mid}; color: {accent}; padding: 5px 8px; font-weight: bold; }}
QToolBar {{ background: {window}; border: none; padding: 3px; spacing: 3px; }}
QToolBar#tools {{ border-right: 1px solid {mid}; }}
QToolBar#main {{ border-bottom: 1px solid {mid}; }}
QToolButton {{ border: 1px solid transparent; border-radius: 6px; padding: 4px; }}
QToolButton:hover {{ background: {mid}; }}
QToolButton:checked {{ background: {accent}; color: {base}; }}
QPushButton {{ background: {mid}; border: 1px solid {mid}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:pressed {{ background: {accent}; color: {base}; }}
QPushButton:disabled {{ background: {base}; color: {mid}; }}
QLineEdit, QPlainTextEdit {{ background: {base}; border: 1px solid {mid};
    border-radius: 5px; padding: 2px 4px; selection-background-color: {accent}; selection-color: {base}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {accent}; }}
QListWidget, QTreeWidget, QTableWidget, QUndoView {{ background: {base}; border: 1px solid {mid}; border-radius: 6px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {accent}; color: {base}; }}
QMenuBar {{ background: {window}; }}
QMenuBar::item:selected {{ background: {mid}; color: {accent}; border-radius: 4px; }}
QMenu {{ background: {base}; border: 1px solid {mid}; padding: 4px; }}
QMenu::item {{ padding: 4px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {accent}; color: {base}; }}
QStatusBar {{ background: {base}; border-top: 1px solid {mid}; }}
QTabBar::tab {{ background: {window}; border: 1px solid {mid}; padding: 4px 12px; border-top-left-radius: 6px;
    border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background: {mid}; color: {accent}; }}
QScrollArea {{ border: none; }}
QFrame#card {{ background: {base}; border: 1px solid {mid}; border-radius: 0; }}
QLabel#heading {{ color: {accent}; font-size: 20px; font-family: "3270 Nerd Font", "IBM 3270", "DejaVu Sans Mono", monospace; }}
QLabel#hint {{ color: {accent2}; }}
QPushButton#big {{ text-align: left; padding: 9px 14px; font-size: 18px; border-radius: 0; font-family: "3270 Nerd Font", "IBM 3270", "DejaVu Sans Mono", monospace; }}
QFrame#card QListWidget, QFrame#card QComboBox {{ border-radius: 0; }}
QPushButton#big:hover {{ background: {accent}; color: {base}; border-color: {accent}; }}
'''


def apply(name):
    """Apply a theme to the whole application. Unknown names fall back to the default."""
    t = THEMES.get(name) or THEMES[DEFAULT]
    CURRENT.clear()
    CURRENT.update(t, name=name if name in THEMES else DEFAULT)
    app = QApplication.instance()
    app.setStyle('Fusion')
    p = QPalette()
    c = {k: QColor(v) for k, v in t.items() if isinstance(v, str) and v.startswith('#')}
    for role, key in ((QPalette.Window, 'window'), (QPalette.WindowText, 'text'), (QPalette.Base, 'base'),
                      (QPalette.AlternateBase, 'window'), (QPalette.ToolTipBase, 'base'), (QPalette.ToolTipText, 'text'),
                      (QPalette.Text, 'text'), (QPalette.Button, 'mid'), (QPalette.ButtonText, 'text'),
                      (QPalette.Highlight, 'accent'), (QPalette.HighlightedText, 'base'), (QPalette.Link, 'accent'),
                      (QPalette.Mid, 'mid'), (QPalette.Midlight, 'mid')):
        p.setColor(role, c[key])
    p.setColor(QPalette.PlaceholderText, QColor(*(round((a + b) / 2) for a, b in zip(c['text'].getRgb()[:3], c['base'].getRgb()[:3]))))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        p.setColor(QPalette.Disabled, role, c['mid'])
    app.setPalette(p)
    font = f'font-family: "{t["font"]}";' if t['font'] else ''
    app.setStyleSheet(_QSS.format(font=font, **{k: v for k, v in t.items() if k != 'font'}))
    return CURRENT


def glyph_icon(ch, size=22):
    """Icon drawn from a character in the current theme's colors (checked state uses the base color)."""
    icon = QIcon()
    for color, state in ((CURRENT['text'], QIcon.Off), (CURRENT['base'], QIcon.On)):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        f = QFont('DejaVu Sans')
        f.setPixelSize(round(size * 0.8))
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(pm.rect(), Qt.AlignCenter, ch)
        p.end()
        icon.addPixmap(pm, QIcon.Normal, state)
    return icon
