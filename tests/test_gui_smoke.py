"""Offscreen GUI smoke test. Set ASCII_STUDIO_SHOTS=<dir> to also save window screenshots there."""
import atexit
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
_TMP = tempfile.mkdtemp(prefix='ascii-studio-test-')
atexit.register(shutil.rmtree, _TMP, True)
os.environ['XDG_CONFIG_HOME'] = os.path.join(_TMP, 'config')  # keep QSettings away from the real profile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidget

app = QApplication.instance() or QApplication([])

from ascii_studio import fileio
from ascii_studio.canvas import cell_size, make_font
from ascii_studio.dialogs import BannerDialog, ShortcutsDialog, TextBoxDialog, TranscribeDialog
from ascii_studio.window import MainWindow

SHOTS = os.environ.get('ASCII_STUDIO_SHOTS')


def shot(widget, name):
    app.processEvents()
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        widget.grab().save(os.path.join(SHOTS, name))


class GuiSmoke(unittest.TestCase):
    def setUp(self):
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        self.w.show_start(False)
        self.w.activateWindow()
        QTest.qWaitForWindowExposed(self.w)
        self.ed, self.c = self.w.ed, self.w.canvas
        self.c.setFocus()

    def tearDown(self):
        for s in self.ed.sessions.values():
            s.undo.setClean()
        self.w.close()
        app.processEvents()

    def pt(self, x, y):
        return QPoint(x * self.c.cw + self.c.cw // 2, y * self.c.chh + self.c.chh // 2)

    def drag(self, tool, *cells, mods=Qt.NoModifier):
        self.w.set_tool(tool)
        QTest.mousePress(self.c, Qt.LeftButton, mods, self.pt(*cells[0]))
        for p in cells[1:]:
            QTest.mouseMove(self.c, self.pt(*p))
        QTest.mouseRelease(self.c, Qt.LeftButton, mods, self.pt(*cells[-1]))

    def ch(self, x, y):
        return self.ed.grid().get(x, y)[0]

    def test_drawing_tools_and_undo(self):
        ed = self.ed
        ed.set_char('#')
        self.drag('pencil', (2, 2), (10, 2))
        self.assertEqual(''.join(self.ch(x, 2) for x in range(2, 11)), '#' * 9)
        self.assertEqual(ed.undo.count(), 1)
        self.w.undo_act.trigger()
        self.assertEqual(self.ch(5, 2), ' ')
        self.w.redo_act.trigger()
        self.assertEqual(self.ch(5, 2), '#')
        self.w.undo_act.trigger()
        self.w.undo_act.trigger()  # nothing more to undo: must not break
        self.w.redo_act.trigger()
        self.assertEqual(self.ch(2, 2), '#')

        ed.opts['box'] = 'single'
        self.drag('rect', (20, 2), (30, 8))
        self.drag('rect', (25, 5), (35, 10))
        self.assertEqual(self.ch(20, 2), '┌')
        self.assertEqual(self.ch(30, 5), '┼')
        ed.opts['box'] = 'none'
        ed.opts['fill'] = True
        self.drag('ellipse', (40, 2), (50, 8))
        self.assertEqual(self.ch(45, 5), '#')
        ed.opts['fill'] = False
        ed.set_char('.')
        self.drag('fill', (60, 20))
        self.assertEqual(self.ch(79, 24), '.')
        self.assertEqual(self.ch(45, 5), '#')
        ed.opts['line_mode'] = 'auto'
        self.drag('line', (0, 12), (10, 12))
        self.assertEqual(self.ch(5, 12), '-')
        self.drag('connector', (0, 14), (6, 18))
        self.assertEqual(self.ch(6, 18), '▼')
        self.assertEqual(self.ch(6, 14), '┐')
        self.drag('spray', (70, 5), (72, 6))
        self.drag('shade', (60, 15))
        self.assertEqual(self.ch(60, 15), '░')
        self.drag('picker', (2, 2))
        self.assertEqual(ed.ch, '#')
        self.drag('eraser', (2, 2))
        self.assertEqual(self.ch(2, 2), ' ')

        # symmetry mirrors and flips chars
        ed.sym_x = True
        ed.set_char('/')
        self.drag('pencil', (1, 20))
        self.assertEqual(self.ch(78, 20), '\\')
        ed.sym_x = False
        # apply mask: color only keeps the char
        ed.mask['ch'] = False
        ed.set_colors(fg=0xff0000)
        self.drag('pencil', (78, 20))
        self.assertEqual(ed.grid().get(78, 20), ('\\', 0xff0000, None))
        ed.mask['ch'] = True

    def test_text_tool_beats_shortcuts(self):
        self.drag('text', (3, 3))
        QTest.keyClicks(self.c, 'Hello ME')  # H, E, M are tool shortcuts
        self.assertEqual(''.join(self.ch(x, 3) for x in range(3, 11)), 'Hello ME')
        self.assertEqual(self.ed.tool.name, 'text')
        QTest.keyClick(self.c, Qt.Key_Escape)
        self.assertEqual(self.ed.undo.count(), 1)
        QTest.keyClick(self.c, Qt.Key_B)  # caret gone: shortcut works again
        self.assertEqual(self.ed.tool.name, 'pencil')

    def test_selection_floating_clipboard(self):
        ed = self.ed
        for x, c in enumerate('ab/'):
            ed.put(x, 0, (c, None, None))
        ed.end('x')
        self.drag('select', (0, 0), (2, 0))
        self.assertEqual(ed.selection, (0, 0, 3, 1))
        self.w.copy()
        self.assertEqual(QApplication.clipboard().text(), 'ab/')
        self.w.paste()
        self.assertIsNotNone(ed.floating)
        self.drag('pencil', (40, 20))          # painting commits the paste first
        self.assertIsNone(ed.floating)
        self.assertEqual(self.ch(0, 0), 'a')
        self.w.undo_act.trigger()
        self.w.undo_act.trigger()
        self.w.paste()
        self.drag('select', (1, 0), (11, 5))   # drag the floating paste
        QTest.keyClick(self.c, Qt.Key_Right)
        QTest.keyClick(self.c, Qt.Key_Return)
        self.assertIsNone(ed.floating)
        self.assertEqual(''.join(self.ch(x, 5) for x in range(11, 14)), 'ab/')
        n = ed.undo.count()
        ed.set_selection((11, 5, 3, 1))
        ed.flip(True)
        self.assertEqual(''.join(self.ch(x, 5) for x in range(11, 14)), '\\da')
        self.assertEqual(ed.undo.count(), n + 1)
        # move selection, then cancel restores
        self.drag('select', (12, 5), (12, 8))
        QTest.keyClick(self.c, Qt.Key_Escape)
        self.assertEqual(self.ch(11, 5), '\\')
        ed.set_selection(None)
        ed.delete()
        self.assertEqual(self.ch(11, 5), '\\')
        ed.set_selection((0, 0, 3, 1))
        self.w.cut()
        self.assertEqual(self.ch(0, 0), ' ')
        ed.set_selection((11, 5, 3, 1))
        ed.crop_to_selection()
        self.assertEqual((ed.doc.w, ed.doc.h), (3, 1))
        self.w.undo_act.trigger()
        self.assertEqual((ed.doc.w, ed.doc.h), (80, 25))

    def test_layers_frames_particles_exports(self):
        ed = self.ed
        ed.set_char('@')
        self.drag('pencil', (5, 5), (15, 5))
        ed.add_layer()
        self.assertEqual(len(ed.doc.layers), 2)
        lp = self.w.docks['layers'].widget()
        lp.item_clicked(lp.tree.topLevelItem(0), 0)
        app.processEvents()
        self.assertFalse(ed.doc.layers[1].visible)
        lp.item_clicked(lp.tree.topLevelItem(0), 0)
        app.processEvents()
        self.assertTrue(ed.doc.layers[1].visible)
        ed.set_colors(fg=0x00ff00)
        ed.set_char('#')
        self.drag('rect', (2, 2), (20, 10))
        ed.set_layer_attr(0, locked=True)
        ed.set_layer(0)
        self.drag('pencil', (40, 20))
        self.assertEqual(ed.grid().get(40, 20)[0], ' ')  # locked
        ed.set_layer(1)
        ed.add_frame(duplicate=True)
        ed.add_frame(duplicate=True)
        self.assertEqual(len(ed.doc.frames), 3)
        ed.set_frame(0)
        self.w.particles.preset.setCurrentText('Fountain')
        self.w.particles.add()
        self.w.particles.preset.setCurrentText('Snow')
        self.w.particles.add()
        self.w.particles.frames.setValue(8)
        self.w.particles.bake()
        self.assertEqual(len(ed.doc.frames), 8)
        self.assertEqual(ed.doc.layers[-1].name, 'Particles')
        self.assertTrue(any(c[0] != ' ' for c in ed.doc.frames[5].grids[-1].cells))
        self.assertEqual(ed.doc.frames[7].grids[1].get(2, 2)[0], '#')  # background persisted
        self.w.undo_act.trigger()
        self.assertEqual(len(ed.doc.frames), 3)
        self.w.redo_act.trigger()
        self.assertEqual(len(ed.doc.frames), 8)
        ed.set_frame(4)
        self.w.timeline.onion.setChecked(True)
        self.w.docks['layers'].raise_()
        shot(self.w, 'main_window.png')
        self.w.docks['particles'].raise_()
        self.w.particles.toggle_preview()
        for _ in range(12):
            self.w.particles.step()
        shot(self.w, 'particles_panel.png')
        self.w.particles.toggle_preview()

        d = tempfile.mkdtemp(dir=_TMP)
        outs = {}
        for kind, name, opt in (('txt', 'a.txt', {}), ('ans', 'a.ans', {'mode': '256'}), ('html', 'a.html', {}),
                                ('png', 'a.png', {'px': 12, 'transparent': True}), ('gif', 'a.gif', {'px': 8}),
                                ('player.html', 'p.html', {}), ('py', 'p.py', {'mode': 'truecolor'})):
            outs[kind] = self.w.export(kind, os.path.join(d, name), **opt)
            self.assertTrue(os.path.getsize(outs[kind]) > 0, kind)
        fd = os.path.join(d, 'frames')
        os.mkdir(fd)
        self.w.export('frames', fd)
        self.assertEqual(len(os.listdir(fd)), 8)
        with Image.open(outs['gif']) as gif:
            self.assertEqual(gif.n_frames, 8)
        with Image.open(outs['png']) as png:
            cw, chh = cell_size(make_font(self.c.family, 12))
            self.assertEqual(png.size, (80 * cw, 25 * chh))
            self.assertEqual(png.mode, 'RGBA')

        path = os.path.join(d, 'doc.astudio')
        self.w.path = path
        self.assertTrue(self.w.save())
        self.assertTrue(ed.undo.isClean())
        self.assertNotIn('*', self.w.windowTitle())
        w2 = MainWindow(path)
        self.assertEqual(w2.recent()[0], os.path.abspath(path))
        self.assertEqual(len(w2.ed.doc.frames), 8)
        self.assertEqual(w2.ed.doc.frames[3].grids[1].cells, ed.doc.frames[3].grids[1].cells)
        w2.close()
        # ANSI import through the normal open path
        self.assertTrue(self.w.open_path(outs['ans']))
        self.assertEqual(self.ed.doc.frames[0].grids[0].get(2, 2)[0], '#')

    def test_unsaved_prompt_and_bad_files(self):
        ed = self.ed
        ed.put(1, 1, ('x', None, None))
        ed.end('x')
        self.assertIn('*', self.w.windowTitle())
        answers, warnings = [], []
        orig_q, orig_w = QMessageBox.question, QMessageBox.warning
        QMessageBox.question = staticmethod(lambda *a, **k: answers.pop(0))
        QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2]))
        try:
            answers.append(QMessageBox.Cancel)
            self.w.close()
            self.assertTrue(self.w.isVisible())             # cancel keeps the window and the data
            self.assertEqual(self.ch(1, 1), 'x')
            with mock.patch('ascii_studio.window.SizeDialog.exec', return_value=0):
                self.assertFalse(self.w.new_doc())
            self.assertEqual(self.ch(1, 1), 'x')
            d = tempfile.mkdtemp(dir=_TMP)
            for name, data in (('bad.astudio', b'garbage'), ('bad.ans', b'\x1b[5000Cx'), ('huge.txt', b'x' * 2000)):
                p = os.path.join(d, name)
                with open(p, 'wb') as f:
                    f.write(data)
                ed.undo.setClean()
                self.assertFalse(self.w.open_path(p))
            self.assertEqual(len(warnings), 3)
            self.assertEqual(self.ch(1, 1), 'x')            # document untouched by failed opens
            ed.put(2, 2, ('y', None, None))
            ed.end('y')
            answers.append(QMessageBox.Discard)
            self.assertTrue(self.w.maybe_save())
        finally:
            QMessageBox.question, QMessageBox.warning = orig_q, orig_w

    def test_dialogs(self):
        d = tempfile.mkdtemp(dir=_TMP)
        img = Image.new('RGB', (160, 100))
        img.putdata([((x * 255) // 159, (y * 255) // 99, 128) for y in range(100) for x in range(160)])
        p = os.path.join(d, 'g.png')
        img.save(p)
        dlg = TranscribeDialog(self.w)
        self.assertTrue(dlg.load(p))
        dlg.show()
        shot(dlg, 'transcribe_dialog.png')
        self.assertEqual(dlg.frames()[0][1].w, 80)
        dlg.mode.setCurrentIndex(1)
        dlg.refresh()
        self.assertEqual(dlg.view.grid.cells[0][0], '▀')
        dlg.close()
        b = BannerDialog(self.w, self.ed)
        b.text.setPlainText('HI')
        b.style.setCurrentText('shadow')
        self.assertEqual(b.grid().h, 8)
        b.show()
        shot(b, 'banner_dialog.png')
        b.close()
        sd = ShortcutsDialog(self.w, self.w.actions_)
        self.assertGreater(sd.findChild(QTableWidget).rowCount(), 40)
        self.w.set_theme('Paper')
        self.assertEqual(self.c.paper.name(), '#fffdf7')
        self.w.set_theme('Midnight')
        t = TextBoxDialog(self.w, self.ed, 20)
        t.text.setPlainText('hello world')
        g = t.grid()
        self.assertEqual(g.w, 20)
        self.ed.float_cells(g.w, g.h, g.cells, 1, 1, 'Text Box')
        self.ed.commit_floating()
        self.assertEqual(self.ch(1, 1), '┌')
        self.assertEqual(fileio.export_txt(self.ed.grid()).split('\n')[2][2:13], 'hello world')


if __name__ == '__main__':
    unittest.main()
