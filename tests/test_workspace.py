"""Phase B1: tabs, command palette, preferences, autosave/recovery, shortcut editor, layouts."""
import atexit
import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
_TMP = tempfile.mkdtemp(prefix='ascii-studio-ws-')
atexit.register(shutil.rmtree, _TMP, True)
os.environ['XDG_CONFIG_HOME'] = os.path.join(_TMP, 'config')
os.environ['XDG_STATE_HOME'] = os.path.join(_TMP, 'state')
os.environ['XDG_DATA_HOME'] = os.path.join(_TMP, 'data')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QPushButton

app = QApplication.instance() or QApplication([])

from ascii_studio import fileio, window
from ascii_studio.dialogs import CommandPalette, PreferencesDialog, ShortcutEditor
from ascii_studio.model import Document
from ascii_studio.window import MainWindow, autosave_dir

Q = window.QMessageBox


def wipe():
    shutil.rmtree(autosave_dir(), True)


class Base(unittest.TestCase):
    def setUp(self):
        wipe()
        self.w = MainWindow()
        self.w.show()
        self.w.show_start(False)
        self.ed = self.w.ed

    def tearDown(self):
        for s in self.ed.sessions.values():
            s.undo.setClean()
        self.w.close()
        app.processEvents()
        self.w.settings.clear()
        wipe()

    def draw(self, x=1, y=1, ch='x'):
        self.ed.put(x, y, (ch, None, None))
        self.ed.end('t')


class TestTabs(Base):
    def test_open_switch_close_with_prompts(self):
        w, ed = self.w, self.ed
        first = ed.s
        self.assertTrue(w.tabs.count() == 1 and ed.is_blank())
        self.assertTrue(w.start_new(10, 5))
        self.assertEqual(w.tabs.count(), 1)  # untouched Untitled is reused
        self.assertIs(ed.s, first)
        self.assertEqual((ed.doc.w, ed.doc.h), (10, 5))
        self.draw()
        w.start_new(20, 6)
        self.assertEqual(w.tabs.count(), 2)
        self.assertEqual((ed.doc.w, w.canvas.width() // w.canvas.cw), (20, 20))
        self.draw(2, 2, 'y')
        self.assertIn('*', w.tabs.tabText(0))
        self.assertIn('*', w.windowTitle())
        # per-tab undo
        w.tabs.setCurrentIndex(0)
        self.assertEqual((ed.doc.w, ed.grid().get(1, 1)[0]), (10, 'x'))
        self.assertEqual(ed.undo.count(), 1)
        w.undo_act.trigger()
        self.assertEqual(ed.grid().get(1, 1)[0], ' ')
        self.assertTrue(ed.undo.isClean())
        self.assertNotIn('*', w.windowTitle())
        w.tabs.setCurrentIndex(1)
        self.assertEqual(ed.grid().get(2, 2)[0], 'y')
        self.assertTrue(w.undo_act.isEnabled())
        self.assertEqual(w.docks['history'].widget().stack(), ed.undo)
        # closing a dirty tab asks; Cancel keeps it
        with mock.patch.object(Q, 'question', return_value=Q.Cancel) as q:
            self.assertFalse(w.close_tab(1))
            q.assert_called_once()
        self.assertEqual(w.tabs.count(), 2)
        with mock.patch.object(Q, 'question', return_value=Q.Discard):
            self.assertTrue(w.close_tab(1))
        self.assertEqual(w.tabs.count(), 1)
        self.assertEqual(len(ed.sessions), 1)
        self.assertEqual(ed.doc.w, 10)
        # closing the last tab leaves a fresh blank one
        self.assertTrue(w.close_tab(0))
        self.assertTrue(ed.is_blank() and w.tabs.count() == 1)

    def test_same_file_switches_and_save_prompt(self):
        w, ed = self.w, self.ed
        p = os.path.join(_TMP, 'a.astudio')
        fileio.save_astudio(Document(8, 4), p)
        self.draw()
        self.assertTrue(w.open_path(p))
        self.assertEqual(w.tabs.count(), 2)
        self.assertEqual(w.path, p)
        w.tabs.setCurrentIndex(0)
        self.assertTrue(w.open_path(p))  # already open: just switch
        self.assertEqual((w.tabs.count(), w.path), (2, p))
        w.tabs.setCurrentIndex(0)
        with mock.patch.object(Q, 'question', return_value=Q.Save), \
                mock.patch.object(window.QFileDialog, 'getSaveFileName', return_value=(os.path.join(_TMP, 'b.astudio'), '')):
            self.assertTrue(w.close_tab(0))
        self.assertEqual(fileio.load_astudio(os.path.join(_TMP, 'b.astudio')).frames[0].grids[0].get(1, 1)[0], 'x')

    def test_close_event_checks_every_dirty_tab(self):
        w = self.w
        self.draw()
        w.start_new(10, 10)
        self.draw()
        w.tabs.setCurrentIndex(0)
        with mock.patch.object(Q, 'question', side_effect=[Q.Discard, Q.Cancel]) as q:
            w.close()
            self.assertEqual(q.call_count, 2)
        self.assertTrue(w.isVisible())
        with mock.patch.object(Q, 'question', return_value=Q.Discard):
            w.close()
        self.assertFalse(w.isVisible())
        self.w = MainWindow()
        self.ed = self.w.ed


class TestPalette(Base):
    def test_filter_and_trigger(self):
        pal = CommandPalette(self.w, self.w.actions_)
        pal.filter('FLIP horiz')
        self.assertEqual(pal.names(), ['Flip Horizontal'])
        self.assertIn('Ctrl', pal.tree.topLevelItem(0).text(1))
        pal.filter('zzzz')
        self.assertEqual(pal.names(), [])
        pal.filter('')
        self.assertGreater(len(pal.names()), 60)
        pal.filter('add layer')
        n = len(self.ed.doc.layers)
        with mock.patch.object(CommandPalette, 'exec', lambda s: (s.edit.setText('add layer'), s.run(), 1)[2]):
            self.w.by_name['Command Palette…'].trigger()
        self.assertEqual(len(self.ed.doc.layers), n + 1)

    def test_shortcut_opens_palette(self):
        with mock.patch.object(CommandPalette, 'exec', return_value=0) as ex:
            self.w.by_name['Command Palette…'].trigger()
            ex.assert_called_once()
        self.assertEqual(self.w.by_name['Command Palette…'].shortcut().toString(), 'Ctrl+K')


class TestPrefs(Base):
    def test_applied_immediately(self):
        w = self.w
        vals = dict(default_w=33, default_h=11, font='DejaVu Sans Mono', autosave=2, grid=4, show_start=False)
        dlg = PreferencesDialog(w, {k: w.pref(k) for k in window.PREFS})
        dlg.w.setValue(33)
        dlg.h.setValue(11)
        dlg.autosave.setValue(2)
        dlg.grid.setValue(4)
        dlg.show_start.setChecked(False)
        self.assertEqual(dlg.values(), vals)
        with mock.patch.object(PreferencesDialog, 'exec', lambda s: (s.w.setValue(33), s.h.setValue(11), s.autosave.setValue(2),
                                                                      s.grid.setValue(4), s.show_start.setChecked(False), 1)[5]):
            w.by_name['Preferences…'].trigger()
        self.assertEqual(w.canvas.grid_step, 4)
        self.assertTrue(w.autosave_timer.isActive())
        self.assertEqual(w.autosave_timer.interval(), 120_000)
        self.assertEqual((w.pref('default_w'), w.pref('show_start')), (33, False))
        w2 = MainWindow()  # a new window reads them: size, and no start screen
        self.assertEqual((w2.ed.doc.w, w2.ed.doc.h), (33, 11))
        self.assertIsNot(w2.stack.currentWidget(), w2.start)
        w2.close()
        w.settings.setValue('autosave', 0)
        w.apply_prefs()
        self.assertFalse(w.autosave_timer.isActive())


class TestAutosave(Base):
    def test_write_mode_delete_and_recover(self):
        w, ed = self.w, self.ed
        w.autosave_now()
        self.assertEqual(os.listdir(autosave_dir()) if os.path.isdir(autosave_dir()) else [], [])  # clean tabs: nothing
        self.draw()
        sid = ed.s.id
        w.start_new(12, 6)
        self.draw(3, 3, 'z')
        w.autosave_now()
        d = autosave_dir()
        self.assertEqual(sorted(os.listdir(d)), sorted(f'{s}.astudio' for s in ed.sessions))
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        for n in os.listdir(d):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, n)).st_mode), 0o600)
        self.assertEqual(w.leftovers(), [])  # owned by open tabs
        # clean save deletes
        w.path = os.path.join(_TMP, 'saved.astudio')
        self.assertTrue(w.save())
        self.assertFalse(os.path.exists(os.path.join(d, ed.s.id + '.astudio')))
        self.assertTrue(os.path.exists(os.path.join(d, sid + '.astudio')))
        # discarding on close deletes
        w.tabs.setCurrentIndex(0)
        with mock.patch.object(Q, 'question', return_value=Q.Discard):
            w.close_tab(0)
        self.assertEqual(os.listdir(d), [])

    def test_recovery_card(self):
        w = self.w
        self.draw(4, 2, 'r')
        w.autosave_now()
        sid = w.ed.s.id
        keep = os.path.join(_TMP, 'keep.astudio')
        shutil.copy(os.path.join(autosave_dir(), sid + '.astudio'), keep)
        w.ed.undo.setClean()
        w.close()  # a clean close removes it; put it back as after a crash
        shutil.copy(keep, os.path.join(autosave_dir(), sid + '.astudio'))
        self.assertTrue(os.path.exists(os.path.join(autosave_dir(), sid + '.astudio')))
        w2 = MainWindow()
        self.assertIs(w2.stack.currentWidget(), w2.start)
        self.assertFalse(w2.start.recover.isHidden())
        btns = [b.text() for b in w2.start.recover.findChildren(QPushButton)]
        self.assertEqual(btns, ['Open', 'Delete'])
        [b for b in w2.start.recover.findChildren(QPushButton) if b.text() == 'Open'][0].click()
        self.assertEqual(w2.ed.grid().get(4, 2)[0], 'r')
        self.assertFalse(w2.ed.undo.isClean())  # untitled and dirty
        self.assertIsNone(w2.path)
        self.assertIsNot(w2.stack.currentWidget(), w2.start)
        w2.show_start(True)
        self.assertTrue(w2.start.recover.isHidden())  # owned by an open tab now
        with mock.patch.object(Q, 'question', return_value=Q.Discard):
            w2.close()
        self.assertEqual(os.listdir(autosave_dir()), [])
        self.w = MainWindow()
        self.ed = self.w.ed

    def test_delete_button_and_untrusted_files(self):
        w = self.w
        d = autosave_dir()
        os.makedirs(d, exist_ok=True)
        good = 'a' * 32
        for name, data in ((good, b'garbage'), ('../../evil', b'x'), ('notes', b'x')):
            with open(os.path.join(d, name + '.astudio'), 'wb') as f:
                f.write(data)
        self.assertEqual([s for s, _ in w.leftovers()], [good])  # odd names are ignored
        with mock.patch.object(Q, 'warning') as warn:
            self.assertFalse(w.recover(good))  # corrupt: rejected by load_astudio, tab count unchanged
            warn.assert_called_once()
            self.assertFalse(w.recover('../../evil'))
        self.assertEqual(w.tabs.count(), 1)
        w.show_start(True)
        [b for b in w.start.recover.findChildren(QPushButton) if b.text() == 'Delete'][0].click()
        self.assertEqual(w.leftovers(), [])


class TestShortcuts(Base):
    def test_object_names_unique(self):
        names = [a.objectName() for a in self.w.actions_]
        self.assertTrue(all(names))
        self.assertEqual(len(names), len(set(names)))
        self.assertNotIn('&', ''.join(names))
        self.assertNotIn('…', ''.join(names))

    def test_default_conflicts_are_none(self):
        seen = {}
        for n, keys in self.w.default_keys.items():
            for k in keys:
                seen.setdefault(k, []).append(n)
        self.assertEqual({k: v for k, v in seen.items() if len(v) > 1}, {})

    def rows(self):
        return {a.objectName(): [k.toString() for k in a.shortcuts()] for a in self.w.actions_}

    def test_conflict_blocks_save_then_override_applies_everywhere(self):
        w = self.w
        w2 = MainWindow()
        dlg = ShortcutEditor(w, self.rows(), w.default_keys)
        ok = dlg.bb.button(dlg.bb.StandardButton.Ok)
        self.assertTrue(ok.isEnabled())
        i, j = dlg.names.index('Flip Horizontal'), dlg.names.index('Flip Vertical')
        dlg.edits[i].setKeySequence(QKeySequence('Ctrl+Shift+J'))  # Flip Vertical's key
        self.assertEqual(dlg.conflicts(), {'Ctrl+Shift+J': ['Flip Horizontal', 'Flip Vertical']})
        self.assertFalse(ok.isEnabled())
        self.assertIn('Conflict', dlg.note.text())
        dlg.edits[i].setKeySequence(QKeySequence('Ctrl+Alt+H'))
        self.assertTrue(ok.isEnabled())
        with mock.patch.object(ShortcutEditor, 'exec', lambda s: (s.edits[i].setKeySequence(QKeySequence('Ctrl+Alt+H')), 1)[1]):
            w.by_name['Keyboard Shortcuts Editor…'].trigger()
        self.assertEqual(w.settings.value('shortcuts/Flip Horizontal'), 'Ctrl+Alt+H')
        for win in (w, w2):
            self.assertEqual(win.by_name['Flip &Horizontal'.replace('&', '')].shortcut().toString(), 'Ctrl+Alt+H')
        self.assertFalse(w.settings.contains('shortcuts/Flip Vertical'))  # untouched rows store nothing
        w3 = MainWindow()  # applied at startup
        self.assertEqual(w3.by_name['Flip Horizontal'].shortcut().toString(), 'Ctrl+Alt+H')
        self.assertEqual(w3.by_name['Redo'].shortcuts()[1].toString(), 'Ctrl+Y')  # extra bindings survive
        w3.close()
        # reset to defaults
        dlg = ShortcutEditor(w, self.rows(), w.default_keys)
        dlg.reset()
        self.assertEqual(dlg.current(), w.default_keys)
        with mock.patch.object(ShortcutEditor, 'exec', lambda s: (s.reset(), 1)[1]):
            w.by_name['Keyboard Shortcuts Editor…'].trigger()
        self.assertFalse(w.settings.contains('shortcuts/Flip Horizontal'))
        self.assertEqual(w2.by_name['Flip Horizontal'].shortcut().toString(), 'Ctrl+Shift+H')
        w2.close()

    def test_punctuation_keys_survive_settings(self):
        w = self.w
        w.settings.setValue('shortcuts/Next Frame', ';')
        w.settings.setValue('shortcuts/Previous Frame', ',')
        w.settings.sync()
        w.apply_shortcuts()
        self.assertEqual(w.by_name['Next Frame'].shortcut().toString(), ';')
        self.assertEqual(w.by_name['Previous Frame'].shortcut().toString(), ',')

    def test_cleared_shortcut(self):
        w = self.w
        w.settings.setValue('shortcuts/Swap Colors', '')
        w.apply_shortcuts()
        self.assertTrue(w.by_name['Swap Colors'].shortcut().isEmpty())


class TestLayouts(Base):
    def test_save_load_delete(self):
        w = self.w
        w.docks['colors'].show()
        with mock.patch.object(window.QInputDialog, 'getText', return_value=('my/layout', True)):
            w.by_name['Save Layout As…'].trigger()
        self.assertEqual(w.layout_names(), ['my_layout'])
        w.docks['colors'].hide()
        w.layouts_menu.aboutToShow.emit()
        acts = [a.text() for a in w.layouts_menu.actions()]
        self.assertIn('my_layout', acts)
        [a for a in w.layouts_menu.actions() if a.text() == 'my_layout'][0].trigger()
        self.assertFalse(w.docks['colors'].isHidden())
        with mock.patch.object(window.QInputDialog, 'getItem', return_value=('my_layout', True)):
            w.by_name['Delete Layout…'].trigger()
        self.assertEqual(w.layout_names(), [])


if __name__ == '__main__':
    unittest.main()
