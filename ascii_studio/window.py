"""Main window: menus, docks, status bar, file handling, settings."""
import os
import re
import time

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFontDialog, QInputDialog, QLabel, QMainWindow, QMessageBox,
                               QSizePolicy, QStackedWidget, QTabBar, QToolBar, QToolButton, QUndoView, QVBoxLayout, QWidget)

from . import draw, fileio, guide, interact_export, stamps, table, theme
from .canvas import DEFAULT_FONT, CanvasWidget, export_apng, export_gif, export_png, export_sheet, make_scroll, with_rulers
from .dialogs import (BannerDialog, CommandPalette, GuideDialog, PreferencesDialog, ReplaceDialog, ShortcutEditor, ShortcutsDialog, SizeDialog,
                      TableDialog, TextBoxDialog, TranscribeDialog, TweenDialog, plain)
from .editor import Editor
from .model import Document, Frame
from .panels import CharsPanel, NavigatorPanel, ParticlesPanel, RulesPanel, StampsPanel, ColorsPanel, LayersPanel, PreviewPanel, TimelinePanel, ToolOptionsPanel, dock
from .start import StartScreen
from .tools import TOOLS

APP = 'AsciiWeaver'
PREFS = dict(default_w=80, default_h=25, font=DEFAULT_FONT, autosave=5, grid=1, show_start=True)
AUTOSAVE_NAME = re.compile(r'[0-9a-f]{32}\.astudio')  # leftover files are untrusted input: never build a path from anything else


def autosave_dir():
    state = os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state')
    return os.path.join(state, 'ascii-studio', 'autosave')
MAX_IMPORT = 16 * 1024 * 1024
OPEN_FILTER = 'All supported (*.astudio *.txt *.ans *.asc *.nfo *.diz);;AsciiWeaver (*.astudio);;Text / ANSI (*.txt *.ans *.asc *.nfo *.diz);;All files (*)'
TOOL_GLYPHS = {'select': '⬚', 'pencil': '✎', 'eraser': '⌫', 'line': '╱', 'rect': '▭', 'ellipse': '◯',
               'connector': '↳', 'fill': '◍', 'text': 'T', 'textbox': '¶', 'picker': '⊙', 'spray': '⁘',
               'shade': '▒', 'emitter': '✺', 'wand': '✦', 'pixel': '▀'}

TEMPLATES = os.path.join(os.path.dirname(__file__), 'templates')


class MainWindow(QMainWindow):
    windows = []

    def __init__(self, path=None):
        super().__init__()
        MainWindow.windows.append(self)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.settings = QSettings('ascii-studio', 'ascii-studio')
        self.ed = ed = Editor(Document(self.pref('default_w'), self.pref('default_h')))
        ed.setParent(self)
        self.canvas = CanvasWidget(ed)
        self.tabs = QTabBar(movable=True, expanding=False, documentMode=True)
        self.editor_page = QWidget()
        lay = QVBoxLayout(self.editor_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tabs)
        self.rulers_box = with_rulers(self.canvas, make_scroll(self.canvas))
        lay.addWidget(self.rulers_box, 1)
        self.stack = QStackedWidget()
        self.start = StartScreen(self)
        self.start.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)  # its cards must not set the window's minimum width
        self.stack.addWidget(self.start)
        self.stack.addWidget(self.editor_page)
        self.autosave_timer = QTimer(self, timeout=self.autosave_now)
        self.add_tab(ed.s)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.stack.setCurrentIndex(1)  # the editor is 'current' until show_start(True) switches
        self.setCentralWidget(self.stack)
        self.editor_state = None  # dock/toolbar layout saved while the start screen hides them
        self.tools = {cls.name: cls(ed) for cls in TOOLS}
        ed.finishers.append(self.tools['text'].finish)
        self.actions_ = []
        self.glyphs = {}  # action -> glyph, so icons can be redrawn in a new theme's colors
        self.by_name = {}  # menu text (no &) -> action, for the toolbars
        self.build_actions()
        self.build_docks()
        self.build_menus()
        self.build_toolbars()
        self.build_status()
        self.apply_guide()
        ed.undo_group.cleanChanged.connect(self.update_title)
        ed.message.connect(lambda m: self.statusBar().showMessage(m, 4000))
        ed.textBoxRequested.connect(self.text_box)
        ed.stateChanged.connect(self.update_status)
        ed.structureChanged.connect(self.update_status)
        self.canvas.playChanged.connect(self.set_playing)
        self.canvas.hovered.connect(lambda x, y: self.pos_label.setText(f'{x},{y}'))
        self.canvas.zoomChanged.connect(lambda z: self.update_status())
        self.default_keys = {a.objectName(): [k.toString() for k in a.shortcuts()] for a in self.actions_}
        self.apply_prefs()
        self.apply_shortcuts()
        self.set_tool('pencil')
        saved = self.settings.value('theme', theme.DEFAULT)
        self.set_theme({'light': 'Paper', 'dark': theme.DEFAULT}.get(saved, saved), save=False)  # pre-theme-picker values
        geo = self.settings.value('geometry')
        if geo is None or not self.restoreGeometry(geo):
            self.resize(1400, 900)
        state = self.settings.value('state')
        if state is None or not self.restoreState(state):
            self.resizeDocks([self.docks['chars'], self.docks['layers']], [250, 470], Qt.Vertical)
            self.resizeDocks([self.docks['rules']], [380], Qt.Horizontal)
        self.update_title()
        if not (path and self.open_path(path)) and self.pref('show_start'):
            self.show_start(True)
        self.canvas.setFocus()

    path = property(lambda self: self.ed.path, lambda self, v: setattr(self.ed.s, 'path', v))

    # ---- preferences ----
    def pref(self, name):
        d = PREFS[name]
        return self.settings.value(name, d, type=type(d))

    def apply_prefs(self):
        self.canvas.family = self.pref('font')
        self.canvas.grid_step = self.pref('grid')
        self.canvas.update_metrics()
        self.autosave_timer.stop()
        if self.pref('autosave'):
            self.autosave_timer.start(self.pref('autosave') * 60_000)

    def preferences(self):
        dlg = PreferencesDialog(self, {k: self.pref(k) for k in PREFS})
        if dlg.exec():
            for k, v in dlg.values().items():
                self.settings.setValue(k, v)
            for w in MainWindow.windows:
                w.apply_prefs()

    # ---- tabs ----
    def add_tab(self, s):
        i = self.tabs.addTab('')
        self.tabs.setTabData(i, s.id)
        x = QToolButton(text='✕', autoRaise=True, toolTip='Close tab')  # the stock close icon ignores the theme
        x.clicked.connect(lambda: self.close_tab(next(j for j in range(self.tabs.count()) if self.tabs.tabData(j) == s.id)))
        self.tabs.setTabButton(i, QTabBar.RightSide, x)
        self.tabs.setCurrentIndex(i)
        self.update_title()

    def session_at(self, i):
        return self.ed.sessions[self.tabs.tabData(i)]

    def tab_changed(self, i):
        if i >= 0:
            self.ed.switch(self.session_at(i))
            self.update_title()

    def adopt(self, doc, path=None, sid=None):
        """Show a document in a new tab, or in the current one when that is an untouched Untitled."""
        ed = self.ed
        ed.flush()
        if ed.is_blank():
            s = ed.s
            ed.set_document(doc)
            s.path = path
            if sid:
                del ed.sessions[s.id]
                s.id = sid
                ed.sessions[sid] = s
                self.tabs.setTabData(self.tabs.currentIndex(), sid)
            self.update_title()
        else:
            self.add_tab(ed.add_session(doc, path, sid))
        return True

    def close_tab(self, i):
        s = self.session_at(i)
        self.tabs.setCurrentIndex(i)  # maybe_save and save work on the active tab
        if not self.maybe_save():
            return False
        if self.tabs.count() == 1:
            self.add_tab(self.ed.add_session(Document(self.pref('default_w'), self.pref('default_h'))))
        self.tabs.removeTab(i)  # the neighbour becomes active
        self.ed.remove_session(s)
        return True

    # ---- autosave ----
    def autosave_now(self):
        d = autosave_dir()
        try:
            os.makedirs(d, mode=0o700, exist_ok=True)
            os.chmod(d, 0o700)
            for s in self.ed.sessions.values():
                if not s.undo.isClean():
                    fileio.save_astudio(s.doc, os.path.join(d, s.id + '.astudio'), 0o600)
        except OSError as e:
            self.statusBar().showMessage(f'Autosave failed: {e}', 4000)

    def drop_autosave(self, sid):
        if AUTOSAVE_NAME.fullmatch(sid + '.astudio'):
            try:
                os.unlink(os.path.join(autosave_dir(), sid + '.astudio'))
            except OSError:
                pass

    def leftovers(self):
        """[(id, mtime)] of autosave files no open tab owns, newest first."""
        live = {sid for w in MainWindow.windows for sid in w.ed.sessions}
        d, out = autosave_dir(), []
        try:
            for n in os.listdir(d):
                if AUTOSAVE_NAME.fullmatch(n) and n[:-8] not in live:
                    out.append((n[:-8], os.stat(os.path.join(d, n)).st_mtime))
        except OSError:
            pass
        return sorted(out, key=lambda t: -t[1])

    def recover(self, sid):
        if not AUTOSAVE_NAME.fullmatch(sid + '.astudio'):
            return False
        try:
            doc = fileio.load_astudio(os.path.join(autosave_dir(), sid + '.astudio'))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP, f'Could not recover this file:\n{e}')
            return False
        self.adopt(doc, None, sid)
        self.ed.undo.resetClean()  # it holds unsaved work: stay dirty until saved
        self.update_title()
        return True

    # ---- command palette / shortcuts / layouts ----
    def palette(self):
        dlg = CommandPalette(self, self.actions_)
        if dlg.exec() and dlg.chosen:
            dlg.chosen.trigger()

    def apply_guide(self):
        for a in self.actions_:
            text = guide.entry(a.objectName())[1]
            a.setToolTip(f'{plain(a.text())} — {text}' if text else plain(a.text()))
            a.setStatusTip(text)
        for d in self.docks.values():
            d.toggleViewAction().setStatusTip(f'Show or hide the {d.windowTitle()} panel.')

    def feature_guide(self, topic=None):
        dlg = GuideDialog(self, self.actions_, topic)
        if dlg.exec() and dlg.chosen:
            self.show_start(False)
            dlg.chosen.trigger()

    def apply_shortcuts(self):
        for a in self.actions_:
            n = a.objectName()
            keys = self.settings.value('shortcuts/' + n, type=str).split('|') if self.settings.contains('shortcuts/' + n) \
                else self.default_keys[n]
            a.setShortcuts([QKeySequence(k) for k in keys if k])

    def edit_shortcuts(self):
        rows = {a.objectName(): [k.toString() for k in a.shortcuts()] for a in self.actions_}
        dlg = ShortcutEditor(self, rows, self.default_keys)
        if dlg.exec():
            for n, keys in dlg.current().items():
                if keys == self.default_keys[n]:
                    self.settings.remove('shortcuts/' + n)
                else:
                    self.settings.setValue('shortcuts/' + n, '|'.join(keys))
            for w in MainWindow.windows:
                w.apply_shortcuts()

    def layout_names(self):
        self.settings.beginGroup('layouts')
        names = sorted(self.settings.childKeys())
        self.settings.endGroup()
        return names

    def save_layout(self, name=None):
        if name is None:
            name, ok = QInputDialog.getText(self, 'Save Layout', 'Layout name:')
            if not ok:
                return
        name = re.sub(r'[/\\]', '_', name.strip())  # '/' would nest the QSettings key
        if name:
            self.settings.setValue('layouts/' + name, self.editor_state if self.stack.currentWidget() is self.start else self.saveState())

    def load_layout(self, name):
        state = self.settings.value('layouts/' + name)
        if state is not None:
            self.show_start(False)
            self.restoreState(state)

    def delete_layout(self, name=None):
        names = self.layout_names()
        name = name or (self.ask('Delete Layout', 'Layout:', names) if names else None)
        if name:
            self.settings.remove('layouts/' + name)

    def fill_layouts(self):
        self.layouts_menu.clear()
        self.layouts_menu.addAction(self.by_name['Save Layout As…'])
        self.layouts_menu.addAction(self.by_name['Delete Layout…'])
        names = self.layout_names()
        if names:
            self.layouts_menu.addSeparator()
        for n in names:
            self.layouts_menu.addAction(n, lambda n=n: self.load_layout(n))

    # ---- toolbars / start screen ----
    def build_toolbars(self):
        def bar(name, area, style):
            tb = QToolBar(name.title(), self)
            tb.setObjectName(name)
            tb.setToolButtonStyle(style)
            tb.setIconSize(QSize(22, 22))
            self.addToolBar(area, tb)
            return tb

        tools = bar('tools', Qt.LeftToolBarArea, Qt.ToolButtonIconOnly)
        tools.setMovable(False)
        tools.addActions(list(self.tool_actions.values()))
        main = bar('main', Qt.TopToolBarArea, Qt.ToolButtonTextBesideIcon)
        short = {'Start Screen': 'Start', 'Image / GIF → ASCII…': 'Image→ASCII', 'Banner Text…': 'Banner',
                 'Particles Panel': 'Particles', 'Play / Pause': 'Play', 'Zoom In': 'Zoom +', 'Zoom Out': 'Zoom −',
                 'Onion Skin': 'Onion'}
        for group in (['Start Screen', 'New…', 'Open…', 'Save'], ['Undo', 'Redo'], ['Zoom In', 'Zoom Out', 'Grid', 'Onion Skin'],
                      ['Play / Pause'], ['Image / GIF → ASCII…', 'Banner Text…', 'Particles Panel']):
            for n in group:
                a = self.by_name[n]
                a.setIconText(short.get(n, n.rstrip('…')))
                main.addAction(a)
            main.addSeparator()
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(theme.THEMES))
        self.theme_combo.setToolTip('Theme')
        self.theme_combo.textActivated.connect(self.set_theme)
        main.addWidget(self.theme_combo)
        self.toolbars = [tools, main]

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, 'toolbars'):  # labels only when they fit; below that the toolbar shows icons
            self.toolbars[1].setToolButtonStyle(Qt.ToolButtonTextBesideIcon if self.width() >= 1500 else Qt.ToolButtonIconOnly)

    def show_start(self, on):
        if on == (self.stack.currentWidget() is self.start):
            return
        if on:
            self.ed.flush()
            self.editor_state = self.saveState()
            for w in (*self.docks.values(), *self.toolbars):
                w.hide()
            self.stack.setCurrentWidget(self.start)
            self.start.refresh()
            self.start.logo.start()
        else:
            self.start.logo.stop()
            self.stack.setCurrentWidget(self.editor_page)
            if self.editor_state is not None:
                self.restoreState(self.editor_state)
            self.canvas.setFocus()

    def from_start(self, fn, *a):
        """Run a start-screen action; leave the start screen if it produced a document."""
        if fn(*a):
            self.show_start(False)

    def start_new(self, w, h):
        return self.adopt(Document(w, h))

    def open_recent(self, path):
        return self.open_path(path)

    def float_in(self, w, h, cells, x, y, label):
        self.ed.float_cells(w, h, cells, x, y, label)
        self.set_tool('select')
        self.canvas.setFocus()  # so Enter commits

    # ---- actions ----
    def act(self, text, slot, key=None, checkable=False, checked=False, glyph=None):
        a = QAction(text, self)
        a.setObjectName(plain(text).replace('…', ''))
        if glyph:
            self.glyphs[a] = glyph
            a.setIcon(theme.glyph_icon(glyph))
        if key:
            a.setShortcut(QKeySequence(key))
        if checkable:
            a.setCheckable(True)
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _=False: slot())
        self.addAction(a)
        self.actions_.append(a)
        self.by_name[text.replace('&', '')] = a
        return a

    def build_actions(self):
        ed = self.ed
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        for name, t in self.tools.items():
            a = self.act(f'{t.label} ({t.key})', lambda n=name: self.set_tool(n), t.key, glyph=TOOL_GLYPHS[name])
            a.setCheckable(True)
            a.setToolTip(f'{t.label} — {t.key}')
            self.tool_group.addAction(a)
            self.tool_actions[name] = a
        self.act('Swap Colors', lambda: ed.set_colors(fg=ed.bg, bg=ed.fg), 'X')
        self.act('Default Colors', lambda: ed.set_colors(fg=None, bg=None), 'D')
        self.act('Brush Smaller', lambda: self.brush_size(-1), '[')
        self.act('Brush Bigger', lambda: self.brush_size(1), ']')

    def brush_size(self, d):
        self.ed.opts['size'] = max(1, min(30, self.ed.opts['size'] + d))
        self.ed.stateChanged.emit()

    def set_tool(self, name):
        self.tools['text'].finish()
        t = self.tools[name]
        self.ed.tool = self.canvas.tool = t
        self.tool_actions[name].setChecked(True)
        self.ed.stateChanged.emit()

    def build_docks(self):
        ed = self.ed
        self.docks = {}

        def add(area, title, name, widget):
            d = dock(title, name, widget)
            self.addDockWidget(area, d)
            self.docks[name] = d
            return d

        add(Qt.LeftDockWidgetArea, 'Tool Options', 'options', ToolOptionsPanel(ed))
        add(Qt.LeftDockWidgetArea, 'Colors', 'colors', ColorsPanel(ed))
        add(Qt.RightDockWidgetArea, 'Characters', 'chars', CharsPanel(ed, self.canvas.family))
        layers = add(Qt.RightDockWidgetArea, 'Layers', 'layers', LayersPanel(ed))
        self.timeline = TimelinePanel(ed, self.canvas)
        add(Qt.BottomDockWidgetArea, 'Timeline', 'timeline', self.timeline)
        hist = add(Qt.RightDockWidgetArea, 'History', 'history', QUndoView(group=ed.undo_group))
        self.tabifyDockWidget(layers, hist)
        layers.raise_()
        self.add_particles_dock(layers)
        add(Qt.LeftDockWidgetArea, 'Navigator', 'navigator', NavigatorPanel(ed, self.canvas))
        self.stamps = StampsPanel(ed, self.save_stamp)
        self.stamps.chosen.connect(lambda w, h, cells: self.float_in(w, h, cells, *ed.anchor(), 'Stamp'))
        st = add(Qt.RightDockWidgetArea, 'Stamps', 'stamps', self.stamps)
        self.tabifyDockWidget(layers, st)
        layers.raise_()
        rl = add(Qt.RightDockWidgetArea, 'Rules', 'rules', RulesPanel(ed, lambda: self.feature_guide('How rules work'), lambda: self.by_name['Interactive Play'].trigger()))
        self.tabifyDockWidget(layers, rl)
        layers.raise_()
        pv = add(Qt.RightDockWidgetArea, 'Preview', 'preview', PreviewPanel(ed))
        pv.setFloating(True)
        pv.hide()

    def add_particles_dock(self, layers):
        self.particles = ParticlesPanel(self.ed, self.canvas, lambda: self.set_tool('emitter'))
        d = dock('Particles', 'particles', self.particles)
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        self.docks['particles'] = d
        self.tabifyDockWidget(layers, d)
        layers.raise_()

    def build_menus(self):
        ed, mb, a = self.ed, self.menuBar(), self.act
        m = mb.addMenu('&File')
        m.addAction(a('&New…', lambda: self.from_start(self.new_doc), QKeySequence.New, glyph='✚'))
        m.addAction(a('New from &Template…', self.new_from_template))
        m.addAction(a('New &Window', lambda: MainWindow().show(), 'Ctrl+Shift+N'))
        m.addAction(a('&Open…', lambda: self.from_start(self.open_dialog), QKeySequence.Open, glyph='⇪'))
        self.recent_menu = m.addMenu('Open &Recent')
        self.recent_menu.aboutToShow.connect(self.fill_recent)
        m.addAction(a('&Save', self.save, QKeySequence.Save, glyph='▣'))
        m.addAction(a('Save &As…', self.save_as, 'Ctrl+Shift+S'))
        self.export_menu = m.addMenu('&Export')
        self.build_export_menu(self.export_menu)
        m.addSeparator()
        m.addAction(a('S&tart Screen', lambda: self.show_start(True), glyph='⌂'))
        m.addAction(a('&Quit', self.close, QKeySequence.Quit))

        m = mb.addMenu('&Edit')
        self.undo_act = a('&Undo', lambda: (ed.flush(), ed.undo.undo()), QKeySequence.Undo, glyph='↶')
        self.redo_act = a('&Redo', lambda: (ed.flush(), ed.undo.redo()), 'Ctrl+Shift+Z', glyph='↷')
        self.redo_act.setShortcuts([QKeySequence('Ctrl+Shift+Z'), QKeySequence('Ctrl+Y')])
        ed.undo_group.canUndoChanged.connect(self.undo_act.setEnabled)
        ed.undo_group.canRedoChanged.connect(self.redo_act.setEnabled)
        self.undo_act.setEnabled(False)
        self.redo_act.setEnabled(False)
        m.addActions([self.undo_act, self.redo_act])
        m.addSeparator()
        m.addAction(a('Cu&t', self.cut, QKeySequence.Cut))
        m.addAction(a('&Copy', self.copy, QKeySequence.Copy))
        m.addAction(a('&Paste', self.paste, QKeySequence.Paste))
        m.addAction(a('&Delete', ed.delete, QKeySequence.Delete))
        m.addSeparator()
        m.addAction(a('Select &All', lambda: (ed.flush(), ed.set_selection((0, 0, ed.doc.w, ed.doc.h))), QKeySequence.SelectAll))
        m.addAction(a('Dese&lect', lambda: (ed.flush(), ed.set_selection(None)), 'Ctrl+Shift+A'))
        m.addAction(a('Flip &Horizontal', lambda: ed.flip(True), 'Ctrl+Shift+H'))
        m.addAction(a('Flip &Vertical', lambda: ed.flip(False), 'Ctrl+Shift+J'))
        m.addAction(a('&Fill Selection', ed.fill_selection, 'Ctrl+Shift+F'))
        m.addAction(a('Pattern Fill', ed.pattern_fill))
        m.addAction(a('&Replace…', self.replace, 'Ctrl+H'))
        m.addAction(a('Replace &Color…', self.replace_color))
        m.addAction(a('Colori&ze Selection…', self.colorize))
        m.addSeparator()
        m.addAction(a('Select Same Char', lambda: ed.select_same('char')))
        m.addAction(a('Select Same Color', lambda: ed.select_same('color')))
        tm = m.addMenu('&Transform Selection')
        tm.addAction(a('Rotate 90° CW', lambda: ed.rotate(True)))
        tm.addAction(a('Rotate 90° CCW', lambda: ed.rotate(False)))
        tm.addAction(a('Scale…', self.scale))
        m.addAction(a('Use Selection as Brush', ed.use_as_brush))
        m.addAction(a('Clear Brush', ed.clear_brush))
        m.addAction(a('Save Selection as Stamp…', self.save_stamp))
        m.addSeparator()
        m.addAction(a('&Command Palette…', self.palette, 'Ctrl+K'))
        m.addAction(a('Pre&ferences…', self.preferences, QKeySequence.Preferences))
        m.addAction(a('Keyboard Shortcuts &Editor…', self.edit_shortcuts))
        m.addSeparator()
        m.addAction(a('Symmetry &X', lambda v: self.set_sym('sym_x', v), 'Ctrl+Shift+X', True))
        m.addAction(a('Symmetry &Y', lambda v: self.set_sym('sym_y', v), 'Ctrl+Shift+Y', True))

        m = mb.addMenu('&View')
        zin = a('Zoom &In', lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25), QKeySequence.ZoomIn, glyph='＋')
        zin.setShortcuts([QKeySequence(QKeySequence.ZoomIn), QKeySequence('Ctrl+=')])  # '+' needs Shift on most layouts
        m.addAction(zin)
        m.addAction(a('Zoom &Out', lambda: self.canvas.set_zoom(self.canvas.zoom * 0.8), QKeySequence.ZoomOut, glyph='－'))
        m.addAction(a('&Actual Size', lambda: self.canvas.set_zoom(1.0), 'Ctrl+0'))
        m.addAction(a('Zoom to &Fit', self.canvas.zoom_fit, 'Ctrl+1'))
        m.addAction(a('&Rulers', self.show_rulers, None, True, True))
        m.addAction(a('&Grid', lambda v: (setattr(self.canvas, 'show_grid', v), self.canvas.update()), 'Ctrl+G', True, glyph='▦'))
        self.onion_act = a('Onion &Skin', self.timeline.onion.setChecked, 'Ctrl+Shift+O', True, glyph='◐')
        self.timeline.onion.toggled.connect(self.onion_act.setChecked)  # keep menu, toolbar and checkbox in step
        m.addAction(self.onion_act)
        m.addAction(a('Canvas &Font…', self.choose_font))
        tm = m.addMenu('&Theme')
        self.theme_group = QActionGroup(self)
        self.theme_acts = {}
        for name in theme.THEMES:
            x = self.theme_acts[name] = a(name, lambda v, n=name: v and theme.CURRENT['name'] != n and self.set_theme(n), checkable=True)
            self.theme_group.addAction(x)
            tm.addAction(x)
        pm = m.addMenu('&Panels')
        for d in self.docks.values():
            pm.addAction(d.toggleViewAction())
        self.panels_menu = pm
        self.layouts_menu = m.addMenu('&Workspace')
        a('Save Layout As…', self.save_layout)
        a('Delete Layout…', self.delete_layout)
        self.layouts_menu.aboutToShow.connect(self.fill_layouts)

        m = mb.addMenu('&Canvas')
        m.addAction(a('&Resize…', self.resize_dialog, 'Ctrl+Alt+R'))
        m.addAction(a('&Crop to Selection', ed.crop_to_selection, 'Ctrl+Alt+C'))
        m.addAction(a('C&lear Layer', ed.clear_layer, 'Ctrl+Backspace'))

        m = mb.addMenu('&Layer')
        m.addAction(a('&Add Layer', ed.add_layer, 'Ctrl+Shift+L'))
        m.addAction(a('&Duplicate Layer', ed.duplicate_layer))
        m.addAction(a('De&lete Layer', ed.delete_layer))
        m.addAction(a('&Merge Down', ed.merge_down, 'Ctrl+E'))
        m.addAction(a('Move &Up', lambda: ed.move_layer(1)))
        m.addAction(a('Move Do&wn', lambda: ed.move_layer(-1)))
        m.addAction(a('&Rename…', self.docks['layers'].widget().rename))

        m = mb.addMenu('&Animation')
        m.addAction(a('&Add Frame', ed.add_frame, 'Ctrl+Shift+M'))
        m.addAction(a('&Duplicate Frame', lambda: ed.add_frame(True), 'Ctrl+D'))
        m.addAction(a('De&lete Frame', ed.delete_frame))
        m.addAction(a('Move Frame &Left', lambda: ed.move_frame(-1)))
        m.addAction(a('Move Frame &Right', lambda: ed.move_frame(1)))
        m.addAction(a('&Previous Frame', lambda: ed.set_frame(ed.frame - 1), ','))
        m.addAction(a('&Next Frame', lambda: ed.set_frame(ed.frame + 1), '.'))
        m.addAction(a('&Play / Pause', self.timeline.toggle_play, 'P', glyph='▶'))
        m.addAction(a('&Tween…', self.tween))
        m.addAction(a('&Interactive Play', self.toggle_interactive, 'F5', glyph='◉'))
        m.addAction(a('Pre&view Window', lambda: (self.docks['preview'].show(), self.docks['preview'].raise_())))

        self.transcribe_menu = m = mb.addMenu('&Transcribe')
        m.addAction(a('&Text Box…', lambda: self.text_box(*(ed.selection or (0, 0, 30, 0)))))
        self.build_transcribe_menu(m)

        self.particles_menu = mb.addMenu('Pa&rticles')
        self.build_particles_menu(self.particles_menu)

        m = mb.addMenu('&Help')
        m.addAction(a('&Keyboard Shortcuts', lambda: ShortcutsDialog(self, self.actions_).exec(), 'F1'))
        m.addAction(a('Feature &Guide…', lambda: self.feature_guide()))
        m.addAction(a('&About', lambda: QMessageBox.about(
            self, APP, f'<b>{APP}</b><br>ASCII / ANSI art, diagrams, banners, particles and animation.')))

    def tween(self):
        dlg = TweenDialog(self, self.ed)
        if dlg.exec():
            p = dlg.params()
            self.ed.tween(p.pop('layer'), p.pop('start'), p.pop('n'), p.pop('effect'),
                          ink=self.canvas.ink.rgb() & 0xFFFFFF, paper=self.canvas.paper.rgb() & 0xFFFFFF, **p)

    def build_export_menu(self, m):
        a = self.act
        m.addAction(a('Plain &Text…', lambda: self.export('txt')))
        m.addAction(a('&ANSI…', lambda: self.export('ans')))
        m.addAction(a('&HTML…', lambda: self.export('html')))
        m.addAction(a('&PNG Image…', lambda: self.export('png'), 'Ctrl+Shift+E'))
        m.addSeparator()
        m.addAction(a('Animated &GIF…', lambda: self.export('gif')))
        m.addAction(a('Animated PN&G (APNG)…', lambda: self.export('apng')))
        m.addAction(a('&Sprite Sheet…', lambda: self.export('sheet')))
        m.addAction(a('HTML &Player…', lambda: self.export('player.html')))
        m.addAction(a('Terminal Pla&yer (.py)…', lambda: self.export('py')))
        m.addAction(a('&Frames as TXT…', lambda: self.export('frames')))
        sub = m.addMenu('&Interactive')
        sub.addAction(a('&HTML / JavaScript…', lambda: self.export('i.html')))
        sub.addAction(a('&Python (curses)…', lambda: self.export('i.py')))
        sub.addAction(a('&C# console…', lambda: self.export('i.cs')))

    def ask(self, title, label, items):
        item, ok = QInputDialog.getItem(self, title, label, items, 0, False)
        return item if ok else None

    def export(self, kind, path=None, **opt):
        """Export the document. path/opt are given by tests; otherwise the user is asked."""
        ed = self.ed
        ed.flush()
        base = os.path.splitext(self.path)[0] if self.path else os.path.join(self.last_dir(), 'untitled')
        ink, paper = self.canvas.ink.name(), self.canvas.paper.name()
        if kind == 'ans' and 'mode' not in opt:
            m = self.ask('ANSI Export', 'Colors:', ['truecolor', '256', '16'])
            if not m:
                return
            opt['mode'] = m
        if kind == 'py' and 'mode' not in opt:
            m = self.ask('Terminal Player', 'Colors:', ['truecolor', '256', '16'])
            if not m:
                return
            opt['mode'] = m
        if kind in ('gif', 'apng', 'sheet', 'player.html', 'py') and 'tag' not in opt and ed.doc.tags:
            t = self.ask('Export', 'Frames:', ['All frames'] + [t.name for t in ed.doc.tags])
            if not t:
                return
            opt['tag'] = None if t == 'All frames' else t
        tag = next((t for t in ed.doc.tags if t.name == opt.get('tag')), None)
        rng = (tag.start, tag.end) if tag else None
        if kind == 'sheet' and 'columns' not in opt:
            n, ok = QInputDialog.getInt(self, 'Sprite Sheet', 'Columns:', 4, 1, 1000)
            if not ok:
                return
            opt['columns'] = n
        if kind in ('png', 'gif', 'apng', 'sheet') and 'px' not in opt:
            px, ok = QInputDialog.getInt(self, 'Image Export', 'Font size (px):', 16, 4, 128)
            if not ok:
                return
            opt['px'] = px
            if kind == 'png':
                bg = self.ask('PNG Export', 'Background:', ['Opaque', 'Transparent'])
                if not bg:
                    return
                opt['transparent'] = bg == 'Transparent'
        if path is None:
            if kind == 'frames':
                path = QFileDialog.getExistingDirectory(self, 'Export Frames To', self.last_dir())
            else:
                ext = {'player.html': 'html', 'apng': 'png', 'sheet': 'png', 'i.html': 'html', 'i.py': 'py',
                       'i.cs': 'cs'}.get(kind, kind)
                name = {'player.html': f'{base}.player.html', 'i.cs': os.path.join(os.path.dirname(base), 'Program.cs')}.get(
                    kind, f'{base}.{ext}')
                path, _ = QFileDialog.getSaveFileName(self, 'Export', name, f'*.{ext}')
            if not path:
                return
        frame = ed.composite()
        try:
            if kind == 'frames':
                n = len(fileio.export_frames_txt(ed.doc, path, os.path.basename(base)))
                self.statusBar().showMessage(f'Wrote {n} frames to {path}', 4000)
                return path
            if kind == 'png':
                export_png(frame, path, self.canvas.family, opt['px'], self.canvas.ink,
                           None if opt.get('transparent') else self.canvas.paper)
            elif kind == 'gif':
                export_gif(ed.doc, path, self.canvas.family, opt['px'], self.canvas.ink, self.canvas.paper, rng)
            elif kind == 'apng':
                export_apng(ed.doc, path, self.canvas.family, opt['px'], self.canvas.ink, self.canvas.paper, rng)
            elif kind == 'sheet':
                export_sheet(ed.doc, path, self.canvas.family, opt['px'], self.canvas.ink, self.canvas.paper,
                             opt['columns'], rng)
            else:
                text = {'txt': lambda: fileio.export_txt(frame),
                        'ans': lambda: fileio.export_ansi(frame, opt['mode']),
                        'html': lambda: fileio.export_html(frame, ink, paper),
                        'player.html': lambda: fileio.export_html_player(ed.doc, ink, paper, rng=rng),
                        'py': lambda: fileio.export_player_py(ed.doc, opt['mode'], rng),
                        'i.html': lambda: interact_export.export_interactive_html(ed.doc, ink, paper),
                        'i.py': lambda: interact_export.export_interactive_py(ed.doc),
                        'i.cs': lambda: interact_export.export_interactive_cs(ed.doc)}[kind]()
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
                if kind in ('py', 'i.py'):
                    os.chmod(path, 0o755)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP, f'Export failed:\n{e}')
            return None
        self.statusBar().showMessage(f'Exported {path}', 4000)
        return path

    def build_transcribe_menu(self, m):
        m.addAction(self.act('&Image / GIF → ASCII…', lambda: self.from_start(self.transcribe), 'Ctrl+I', glyph='▤'))
        m.addAction(self.act('&Banner Text…', lambda: self.from_start(self.banner), 'Ctrl+B', glyph='A'))
        m.addAction(self.act('Ta&ble…', self.table))
        m.addAction(self.act('Paste &CSV/TSV as Table…', lambda: self.table(True)))

    def transcribe(self):
        dlg = TranscribeDialog(self, self.last_dir())
        if not dlg.exec():
            return False
        if dlg.result_kind == 'layer':
            g = dlg.preview_grid()
            self.float_in(g.w, g.h, g.cells, *self.ed.anchor(), 'Paste Image')
            return True
        try:
            frames = dlg.frames()
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, APP, f'Transcribe failed:\n{e}')
            return False
        g0 = frames[0][1]
        doc = Document(g0.w, g0.h)
        doc.frames = [Frame(d, [g]) for d, g in frames]
        return self.adopt(doc)

    def banner(self):
        dlg = BannerDialog(self, self.ed, self.last_dir())
        if not dlg.exec():
            return False
        g = dlg.grid()
        self.float_in(g.w, g.h, g.cells, *self.ed.anchor(), 'Banner')
        return True

    def build_particles_menu(self, m):
        def show():
            self.docks['particles'].show()
            self.docks['particles'].raise_()
        m.addAction(self.act('&Particles Panel', show, glyph='✺'))
        m.addAction(self.act('&Add Emitter', lambda: (show(), self.particles.add())))
        m.addAction(self.act('Place &Emitter', lambda: self.set_tool('emitter')))
        m.addAction(self.act('&Preview Play / Stop', self.particles.toggle_preview, 'Ctrl+Shift+P'))
        m.addAction(self.act('&Bake', self.particles.bake))

    def set_sym(self, attr, v):
        setattr(self.ed, attr, v)
        self.ed.stateChanged.emit()

    def build_status(self):
        sb = self.statusBar()
        self.pos_label, self.info_label = QLabel(), QLabel()
        sb.addPermanentWidget(self.pos_label)
        sb.addPermanentWidget(self.info_label)

    def update_status(self):
        ed = self.ed
        self.info_label.setText(
            f'  {ed.doc.w}×{ed.doc.h}  |  {ed.tool.label if ed.tool else ""}  |  {round(self.canvas.zoom * 100)}%  |  '
            f'frame {ed.frame + 1}/{len(ed.doc.frames)}  |  layer: {ed.doc.layers[ed.layer].name}  ')

    def update_title(self):
        def label(s):
            return f'{os.path.basename(s.path) if s.path else "Untitled"}{"" if s.undo.isClean() else " *"}'
        for i in range(self.tabs.count()):
            self.tabs.setTabText(i, label(self.session_at(i)))
        self.setWindowTitle(f'{label(self.ed.s)} — {APP}')

    # ---- theme / font ----
    def set_theme(self, name, save=True):
        t = theme.apply(name)
        for w in MainWindow.windows:
            w.canvas.ink, w.canvas.paper = QColor(t['ink']), QColor(t['paper'])
            w.canvas.update()
            for a, g in w.glyphs.items():
                a.setIcon(theme.glyph_icon(g))
            w.theme_combo.setCurrentText(t['name'])
            w.start.theme.setCurrentText(t['name'])
            w.theme_acts[t['name']].setChecked(True)  # no signal blocking: the action group must see the change
            w.timeline.rebuild()
            w.start.logo.reset()
        if save:
            self.settings.setValue('theme', t['name'])

    def choose_font(self):
        ok, font = QFontDialog.getFont(QFont(self.canvas.family, 12), self, 'Canvas Font', QFontDialog.MonospacedFonts)
        if ok:
            self.canvas.family = font.family()
            self.canvas.update_metrics()
            self.settings.setValue('font', font.family())

    # ---- file handling ----
    def maybe_save(self):
        """True if it is OK to close the current tab; its autosave goes away with it."""
        self.ed.flush()
        ok = self.ed.undo.isClean()
        if not ok:
            r = QMessageBox.question(self, APP, 'The document has unsaved changes. Save them?',
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
            ok = self.save() if r == QMessageBox.Save else r == QMessageBox.Discard
        if ok:
            self.drop_autosave(self.ed.s.id)
        return ok

    def new_doc(self):
        dlg = SizeDialog(self, self.pref('default_w'), self.pref('default_h'))
        return bool(dlg.exec()) and self.adopt(Document(*dlg.values()[:2]))

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open', self.last_dir(), OPEN_FILTER)
        return bool(path) and self.open_path(path)

    def last_dir(self):
        return self.settings.value('lastDir', os.path.expanduser('~'))

    def open_path(self, path):
        for i in range(self.tabs.count()):  # already open: show that tab
            if self.session_at(i).path == path:
                self.tabs.setCurrentIndex(i)
                return True
        try:
            doc = self.load_any(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP, f'Could not open {os.path.basename(path)}:\n{e}')
            return False
        self.adopt(doc, path if path.endswith('.astudio') else None)
        self.add_recent(path)
        return True

    @staticmethod
    def load_any(path):
        if path.endswith('.astudio'):
            return fileio.load_astudio(path)
        with open(path, 'rb') as f:
            data = f.read(MAX_IMPORT + 1)
        if len(data) > MAX_IMPORT:
            raise ValueError('file too large')
        g = fileio.import_ansi(data) if b'\x1b[' in data else fileio.import_txt(data)
        doc = Document(g.w, g.h)
        doc.frames[0].grids[0] = g
        return doc

    def save(self):
        if not self.path:
            return self.save_as()
        self.ed.flush()
        try:
            fileio.save_astudio(self.ed.doc, self.path)
        except OSError as e:
            QMessageBox.warning(self, APP, f'Could not save:\n{e}')
            return False
        self.ed.undo.setClean()
        self.drop_autosave(self.ed.s.id)
        self.add_recent(self.path)
        self.statusBar().showMessage(f'Saved {self.path}', 3000)
        return True

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save As', self.path or self.last_dir(), 'AsciiWeaver (*.astudio)')
        if not path:
            return False
        if not path.endswith('.astudio'):
            path += '.astudio'
        self.path = path
        ok = self.save()
        self.update_title()
        return ok

    def add_recent(self, path):
        path = os.path.abspath(path)
        self.settings.setValue('lastDir', os.path.dirname(path))
        rec = [p for p in self.recent() if p != path]
        self.settings.setValue('recent', [path] + rec[:9])

    def recent(self):
        rec = self.settings.value('recent') or []
        return [rec] if isinstance(rec, str) else list(rec)  # QSettings returns a bare str for 1-item lists

    def fill_recent(self):
        self.recent_menu.clear()
        rec = self.recent()
        for p in rec:
            self.recent_menu.addAction(p, lambda p=p: self.from_start(self.open_recent, p))
        if not rec:
            self.recent_menu.addAction('(none)').setEnabled(False)

    def closeEvent(self, ev):
        for i in range(self.tabs.count()):
            self.tabs.setCurrentIndex(i)
            if not self.maybe_save():
                ev.ignore()
                return
        self.autosave_timer.stop()
        self.timeline.timer.stop()
        self.start.logo.stop()
        self.settings.setValue('geometry', self.saveGeometry())
        # while the start screen hides the docks, saveState() would store them hidden
        self.settings.setValue('state', self.editor_state if self.stack.currentWidget() is self.start else self.saveState())
        if self in MainWindow.windows:
            MainWindow.windows.remove(self)
        self.ed.undo_group.cleanChanged.disconnect(self.update_title)  # the stack may emit while being destroyed
        ev.accept()

    # ---- edit helpers ----
    def copy(self):
        self.copied_text = self.ed.copy()
        QGuiApplication.clipboard().setText(self.copied_text)

    def cut(self):
        self.copy()
        self.ed.delete()

    def paste(self):
        # Our own copy keeps its colors; anything else on the system clipboard pastes as plain text.
        t = QGuiApplication.clipboard().text()
        if t and t != getattr(self, 'copied_text', None):
            self.ed.paste(t)
        else:
            self.ed.paste()
        self.canvas.setFocus()  # so Enter commits

    def show_rulers(self, on):
        for w in (*self.rulers_box.rulers, self.rulers_box.corner):
            w.setVisible(on)

    def replace(self):
        ed = self.ed
        x, y = ed.anchor()
        c = ed.grid().get(x, y)
        dlg = ReplaceDialog(self, c[0] if c[0] != ' ' else '')
        if dlg.exec():
            n = ed.replace(*dlg.values())
            ed.message.emit(f'Replaced {n} cells' if n else 'Nothing to replace')

    def replace_color(self):
        ed = self.ed
        hexc = lambda c: '' if c is None else f'#{c:06x}'
        dlg = ReplaceDialog(self, '', hexc(ed.fg), '', hexc(ed.bg) or 'none')
        dlg.setWindowTitle('Replace Color')
        if dlg.exec():
            n = ed.replace(*dlg.values())
            ed.message.emit(f'Replaced {n} cells' if n else 'Nothing to replace')

    def colorize(self):
        mode, ok = QInputDialog.getItem(self, 'Colorize Selection', 'Effect:', draw.COLORIZE_MODES, 0, False)
        if ok:  # gradients run from the foreground to the background color
            self.ed.colorize(mode, self.ed.fg if self.ed.fg is not None else 0xffffff,
                             self.ed.bg if self.ed.bg is not None else 0x000000)

    def table(self, from_clipboard=False):
        data = None
        if from_clipboard:
            try:
                data = table.parse_csv(QGuiApplication.clipboard().text())
            except ValueError as e:
                QMessageBox.warning(self, APP, f'Paste as table failed:\n{e}')
                return
        dlg = TableDialog(self, self.ed, data)
        if dlg.exec():
            try:
                g = dlg.grid()
            except ValueError as e:
                QMessageBox.warning(self, APP, f'Table failed:\n{e}')
                return
            self.float_in(g.w, g.h, g.cells, *self.ed.anchor(), 'Table')

    def new_from_template(self):
        names = sorted(n[:-8] for n in os.listdir(TEMPLATES) if n.endswith('.astudio'))
        name, ok = QInputDialog.getItem(self, 'New from Template', 'Template:', names, 0, False)
        if ok:
            self.open_template(name)

    def open_template(self, name):
        if name not in (n[:-8] for n in os.listdir(TEMPLATES)):  # the name only ever picks a file we shipped
            return False
        try:
            doc = fileio.load_astudio(os.path.join(TEMPLATES, name + '.astudio'))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP, f'Could not open template:\n{e}')
            return False
        self.add_tab(self.ed.add_session(doc))
        if doc.rules:
            self.statusBar().showMessage('Press F5 to play', 15000)
        return True

    def toggle_interactive(self):
        if self.canvas.rt:
            self.canvas.stop_play()
        else:
            self.canvas.start_play()

    def set_playing(self, on):
        """Interactive Play locks everything that could edit the document."""
        if on:
            self.locked = {a: a.isEnabled() for a in self.actions_ if a is not self.by_name['Interactive Play']}
        for a, was in self.locked.items():
            a.setEnabled(was and not on)
        for w in (*(d.widget() for d in self.docks.values()), self.tabs):  # not the dock: a disabled title bar loses its text
            w.setEnabled(not on)
        self.statusBar().showMessage('Interactive Play: move, click and type. Esc stops.' if on else 'Stopped', 3000)

    def scale(self):
        pct, ok = QInputDialog.getInt(self, 'Scale Selection', 'Percent:', 200, 50, 400, 25)
        if ok:
            self.ed.scale(pct)

    def save_stamp(self):
        ed = self.ed
        if not (ed.selection or ed.floating):
            ed.message.emit('Select something first')
            return
        name, ok = QInputDialog.getText(self, 'Save Stamp', 'Stamp name:')
        if ok and name.strip():
            try:
                stamps.save_user(name, *ed.selected_cells())
            except (OSError, ValueError) as e:
                QMessageBox.warning(self, APP, f'Could not save the stamp:\n{e}')
                return
            self.stamps.refresh()

    def resize_dialog(self):
        dlg = SizeDialog(self, self.ed.doc.w, self.ed.doc.h, resize=True)
        if dlg.exec():
            self.ed.resize(*dlg.values())

    def text_box(self, x, y, w, h):
        dlg = TextBoxDialog(self, self.ed, max(w, 10), h if h > 2 else 0)
        if dlg.exec():
            g = dlg.grid()
            self.ed.float_cells(g.w, g.h, g.cells, x, y, 'Text Box')
            self.set_tool('select')
