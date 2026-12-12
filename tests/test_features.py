"""One focused test per v1 feature (offscreen GUI), plus fuzz tests for every loader."""
import atexit
import contextlib
import gzip
import json
import os
import random
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
_TMP = tempfile.mkdtemp(prefix='ascii-studio-feat-')
atexit.register(shutil.rmtree, _TMP, True)
os.environ['XDG_CONFIG_HOME'] = os.path.join(_TMP, 'config')
os.environ['XDG_STATE_HOME'] = os.path.join(_TMP, 'state')
os.environ['XDG_DATA_HOME'] = os.path.join(_TMP, 'data')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from PIL import Image
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QFont, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFontDialog, QInputDialog, QPushButton, QTableWidgetItem

app = QApplication.instance() or QApplication([])

from ascii_studio import convert, draw, fileio, guide, interact, palettes, panels, particles, theme, window
from ascii_studio.canvas import GridView
from ascii_studio.dialogs import CommandPalette
from ascii_studio.dialogs import BannerDialog, TranscribeDialog
from ascii_studio.model import EMPTY, Document, Grid, Tag, composite
from ascii_studio.window import MainWindow

SHIFT = Qt.ShiftModifier


def tmp():
    return tempfile.mkdtemp(dir=_TMP)


def sample_image(path, size=(160, 100)):
    img = Image.new('RGB', size)
    img.putdata([((x * 255) // size[0], (y * 255) // size[1], 128) for y in range(size[1]) for x in range(size[0])])
    img.save(path)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        self.w.show_start(False)
        QTest.qWaitForWindowExposed(self.w)
        self.ed, self.c = self.w.ed, self.w.canvas
        self.c.setFocus()

    def tearDown(self):
        self.ed.flush()  # a pending paste would make close() ask to save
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

    def row(self, y, x0=0, x1=80):
        return ''.join(self.ch(x, y) for x in range(x0, x1))

    def put(self, x, y, c='x', fg=None, bg=None):
        self.ed.put(x, y, (c, fg, bg))
        self.ed.end('t')


class TestTools(Base):
    def check(self, tool, *cells, mods=Qt.NoModifier):
        """Drag a tool: it must change the layer in exactly one undo step, and undo/redo must restore it."""
        ed = self.ed
        before, n = list(ed.grid().cells), ed.undo.count()
        self.drag(tool, *cells, mods=mods)
        after = list(ed.grid().cells)
        self.assertNotEqual(before, after, tool)
        self.assertEqual(ed.undo.count(), n + 1, tool)
        ed.undo.undo()
        self.assertEqual(ed.grid().cells, before, tool)
        ed.undo.redo()
        self.assertEqual(ed.grid().cells, after, tool)
        return after

    def test_pencil_sizes_and_round(self):
        for size, rnd in ((1, False), (3, False), (5, True)):
            self.ed.opts.update(size=size, round=rnd)
            self.check('pencil', (10, 10), (14, 12))
            self.ed.undo.clear()
            self.ed.doc.frames[0].grids[0] = Grid(80, 25)

    def test_eraser(self):
        self.ed.opts['fill'] = True
        self.drag('rect', (5, 5), (15, 10))
        self.check('eraser', (6, 6), (12, 6))
        self.assertEqual(self.row(6, 6, 13), '       ')
        self.assertEqual(self.ch(8, 8), '#')

    def test_line_modes(self):
        for mode in ('char', 'auto', 'box'):
            self.ed.opts['line_mode'] = mode
            self.check('line', (3, 3), (20, 3))
            self.check('line', (3, 6), (12, 12))
        self.ed.opts['line_mode'] = 'auto'
        self.drag('line', (30, 3), (40, 3))
        self.drag('line', (30, 5), (30, 9))
        self.assertEqual((self.ch(35, 3), self.ch(30, 7)), ('-', '|'))

    def test_rect_and_ellipse_modes(self):
        for box in ('none', 'single', 'double', 'heavy', 'rounded'):
            self.ed.opts['box'] = box
            self.check('rect', (2, 2), (12, 8))
        for fill in (False, True):
            self.ed.opts.update(fill=fill, box='none')
            self.check('rect', (20, 2), (30, 8))
            self.check('ellipse', (40, 2), (50, 8))
        self.check('rect', (2, 15), (12, 20), mods=SHIFT)
        self.check('ellipse', (40, 15), (50, 20), mods=SHIFT)

    def test_connector_heads(self):
        self.ed.opts['box'] = 'single'
        for heads in ('end', 'both', 'none'):
            self.ed.opts['heads'] = heads
            self.check('connector', (5, 5), (20, 12))

    def test_fill_modes(self):
        self.ed.opts['box'] = 'single'
        self.drag('rect', (5, 5), (20, 10))
        self.ed.set_char('.')
        for contiguous in (True, False):
            for match in ('both', 'char', 'color'):
                self.ed.opts.update(contiguous=contiguous, match=match)
                self.check('fill', (10, 7))
                self.ed.set_char('o' if self.ed.ch == '.' else '.')
        self.ed.opts.update(contiguous=True, match='both')
        self.ed.clear_layer()
        self.drag('rect', (5, 5), (20, 10))
        self.ed.set_char('#')
        self.drag('fill', (10, 7))
        self.assertEqual(self.ch(6, 6), '#')
        self.assertEqual(self.ch(40, 20), ' ')  # contiguous fill stopped at the box

    def test_spray_shade_picker_text_textbox_emitter(self):
        self.ed.opts.update(density=50, size=3)
        self.check('spray', (30, 10), (34, 12))
        self.ed.opts['size'] = 1
        self.put(5, 5, '▒')
        self.check('shade', (5, 5))
        self.assertEqual(self.ch(5, 5), '▓')
        self.check('shade', (5, 5), mods=SHIFT)
        self.assertEqual(self.ch(5, 5), '▒')
        self.put(7, 7, 'Q', fg=0xff0000)
        self.drag('picker', (7, 7))
        self.assertEqual((self.ed.ch, self.ed.fg), ('Q', 0xff0000))
        self.drag('text', (3, 3))
        QTest.keyClicks(self.c, 'Hi')
        QTest.keyClick(self.c, Qt.Key_Return)
        QTest.keyClicks(self.c, 'yo')
        QTest.keyClick(self.c, Qt.Key_Backspace)
        QTest.keyClick(self.c, Qt.Key_Escape)
        self.assertEqual((self.row(3, 3, 5), self.row(4, 3, 5)), ('Hi', 'y '))
        got = []
        self.ed.textBoxRequested.connect(lambda *a: got.append(a))
        with mock.patch.object(window.TextBoxDialog, 'exec', lambda s: 0):  # the window opens a modal dialog on this signal
            self.drag('textbox', (10, 10), (20, 14))
        self.assertEqual(got, [(10, 10, 11, 5)])
        self.w.set_tool('emitter')
        QTest.mouseClick(self.c, Qt.LeftButton, Qt.NoModifier, self.pt(5, 5))  # no emitters: message, no crash
        self.w.particles.add()
        self.drag('emitter', (12, 9))
        self.assertEqual((self.ed.emitters[0].x, self.ed.emitters[0].y), (12, 9))
        self.ed.emitters[0].shape = 'area'
        self.drag('emitter', (2, 2), (6, 5))
        e = self.ed.emitters[0]
        self.assertEqual((e.x, e.y, e.w, e.h), (2, 2, 5, 4))

    def test_locked_layer_blocks_every_painting_tool(self):
        self.ed.set_layer_attr(0, locked=True)
        for tool in ('pencil', 'line', 'rect', 'ellipse', 'fill', 'spray', 'connector'):
            self.drag(tool, (3, 3), (9, 8))
        self.assertTrue(all(c == EMPTY for c in self.ed.grid().cells))


class TestSelection(Base):
    def test_move_nudge_commit_cancel(self):
        ed = self.ed
        for x, c in enumerate('abc'):
            self.put(x + 2, 2, c)
        self.drag('select', (2, 2), (4, 2))
        self.assertEqual(ed.selection, (2, 2, 3, 1))
        self.drag('select', (3, 2), (3, 6))            # drag moves the content
        self.assertIsNotNone(ed.floating)
        self.assertEqual(self.row(2, 2, 5), '   ')
        QTest.keyClick(self.c, Qt.Key_Right)           # nudge
        QTest.keyClick(self.c, Qt.Key_Return)          # commit
        self.assertIsNone(ed.floating)
        self.assertEqual(self.row(6, 3, 6), 'abc')
        ed.undo.undo()
        self.assertEqual(self.row(2, 2, 5), 'abc')
        ed.undo.redo()
        self.assertEqual(self.row(6, 3, 6), 'abc')
        ed.set_selection((3, 6, 3, 1))
        QTest.keyClick(self.c, Qt.Key_Down)            # arrows lift a selection
        QTest.keyClick(self.c, Qt.Key_Escape)          # cancel restores
        self.assertEqual(self.row(6, 3, 6), 'abc')
        self.assertIsNone(ed.floating)
        QTest.keyClick(self.c, Qt.Key_Escape)
        self.assertIsNone(ed.selection)

    def test_select_all_deselect_and_clamp(self):
        self.drag('select', (70, 20), (200, 100))      # dragging outside clamps to the canvas
        self.assertEqual(self.ed.selection, (70, 20, 10, 5))
        self.ed.set_selection(None)
        self.ed.set_selection((0, 0, self.ed.doc.w, self.ed.doc.h))
        self.assertEqual(self.ed.selection[2:], (80, 25))


class TestEditing(Base):
    def test_clipboard_internal_and_external(self):
        ed = self.ed
        self.put(1, 1, 'R', fg=0xff0000)
        ed.set_selection((1, 1, 1, 1))
        self.w.copy()
        self.assertEqual(QApplication.clipboard().text(), 'R')
        self.w.paste()
        self.assertEqual(ed.floating['cells'][0], ('R', 0xff0000, None))  # own copy keeps colors
        ed.commit_floating()
        QApplication.clipboard().setText('ab\n\tcd')
        ed.set_selection(None)
        self.w.paste()
        f = ed.floating
        self.assertEqual((f['w'], f['h']), (10, 2))                      # tab expanded to 8
        self.assertEqual(f['cells'][0][0], 'a')
        ed.cancel_floating()
        self.w.cut()  # nothing selected: cut of whole canvas must not crash or blank other layers
        self.assertEqual(len(ed.doc.layers), 1)

    def test_flip_fill_crop_resize_clear_with_undo(self):
        ed = self.ed
        for x, c in enumerate('ab/'):
            self.put(x, 0, c)
        ed.set_selection((0, 0, 3, 1))
        ed.flip(True)
        self.assertEqual(self.row(0, 0, 3), '\\da')  # mirror_char turns b into d
        ed.undo.undo()
        self.assertEqual(self.row(0, 0, 3), 'ab/')
        ed.set_selection((0, 0, 1, 3))
        ed.flip(False)
        self.assertEqual(self.ch(0, 2), 'a')
        ed.undo.undo()
        ed.set_selection((5, 5, 3, 2))
        ed.set_char('#')
        ed.fill_selection()
        self.assertEqual(self.row(5, 5, 8) + self.row(6, 5, 8), '######')
        self.assertEqual(self.ch(8, 5), ' ')
        ed.undo.undo()
        self.assertEqual(self.row(5, 5, 8), '   ')
        ed.set_selection((0, 0, 3, 1))
        ed.crop_to_selection()
        self.assertEqual((ed.doc.w, ed.doc.h), (3, 1))
        self.assertEqual(self.row(0, 0, 3), 'ab/')
        ed.undo.undo()
        self.assertEqual((ed.doc.w, ed.doc.h), (80, 25))
        ed.resize(100, 30, 2, 1)
        self.assertEqual((ed.doc.w, ed.doc.h, self.ch(2, 1)), (100, 30, 'a'))
        ed.undo.undo()
        self.assertEqual((ed.doc.w, ed.doc.h, self.ch(0, 0)), (80, 25, 'a'))
        ed.clear_layer()
        self.assertTrue(all(c == EMPTY for c in ed.grid().cells))
        ed.undo.undo()
        self.assertEqual(self.ch(0, 0), 'a')

    def test_delete_and_nothing_selected(self):
        ed = self.ed
        self.put(2, 2, 'z')
        ed.delete()
        self.assertEqual(self.ch(2, 2), 'z')
        ed.set_selection((2, 2, 1, 1))
        ed.delete()
        self.assertEqual(self.ch(2, 2), ' ')
        ed.undo.undo()
        self.assertEqual(self.ch(2, 2), 'z')

    def test_symmetry_and_masks(self):
        ed = self.ed
        ed.sym_x = ed.sym_y = True
        ed.set_char('/')
        self.drag('pencil', (2, 2))
        self.assertEqual([self.ch(2, 2), self.ch(77, 2), self.ch(2, 22), self.ch(77, 22)], ['/', '\\', '\\', '/'])
        self.assertEqual(ed.undo.count(), 1)
        ed.undo.undo()
        self.assertEqual(self.ch(77, 22), ' ')
        ed.sym_x = ed.sym_y = False
        ed.set_char('#')
        self.put(10, 10, 'k', fg=0x00ff00, bg=0x0000ff)
        ed.set_colors(fg=0xff0000, bg=0xffffff)
        ed.mask.update(ch=True, fg=False, bg=False)
        self.drag('pencil', (10, 10))
        self.assertEqual(ed.grid().get(10, 10), ('#', 0x00ff00, 0x0000ff))
        ed.mask.update(ch=False, fg=True, bg=False)
        self.drag('pencil', (10, 10))
        self.assertEqual(ed.grid().get(10, 10), ('#', 0xff0000, 0x0000ff))
        ed.mask.update(ch=False, fg=False, bg=True)
        self.drag('pencil', (10, 10))
        self.assertEqual(ed.grid().get(10, 10), ('#', 0xff0000, 0xffffff))

    def test_undo_redo_actions_and_swap_defaults(self):
        ed = self.ed
        self.drag('pencil', (1, 1), (5, 1))
        self.w.undo_act.trigger()
        self.assertEqual(self.row(1, 1, 6), '     ')
        self.w.redo_act.trigger()
        self.assertEqual(self.row(1, 1, 6), '#####')
        ed.set_colors(fg=1, bg=2)
        self.w.by_name['Swap Colors'].trigger()
        self.assertEqual((ed.fg, ed.bg), (2, 1))
        self.w.by_name['Default Colors'].trigger()
        self.assertEqual((ed.fg, ed.bg), (None, None))
        self.w.brush_size(1)
        self.assertEqual(ed.opts['size'], 2)


class TestLayersFrames(Base):
    def test_layer_operations(self):
        ed = self.ed
        self.put(1, 1, 'a')
        ed.add_layer()
        self.put(2, 2, 'b')
        self.assertEqual((len(ed.doc.layers), ed.layer), (2, 1))
        ed.duplicate_layer()
        self.assertEqual((len(ed.doc.layers), self.ch(2, 2)), (3, 'b'))
        ed.move_layer(-1)
        self.assertEqual(ed.layer, 1)
        ed.undo.undo()
        ed.undo.undo()
        self.assertEqual(len(ed.doc.layers), 2)
        ed.undo.redo()
        ed.undo.redo()
        ed.set_layer_attr(2, visible=False)
        self.assertEqual(composite(ed.doc.layers, ed.doc.frames[0]).get(2, 2)[0], 'b')  # layer 1 still shows it
        ed.delete_layer()
        self.assertEqual(len(ed.doc.layers), 2)
        ed.merge_down()
        self.assertEqual(len(ed.doc.layers), 1)
        self.assertEqual((self.ch(1, 1), self.ch(2, 2)), ('a', 'b'))
        ed.undo.undo()
        self.assertEqual(len(ed.doc.layers), 2)
        ed.set_layer(0)
        ed.merge_down()  # bottom layer: nothing happens
        self.assertEqual(len(ed.doc.layers), 2)
        ed.set_layer_attr(0, name='Renamed')
        self.assertEqual(ed.doc.layers[0].name, 'Renamed')
        self.w.docks['layers'].widget().rebuild()
        ed.delete_layer()
        ed.delete_layer()  # last layer is protected
        self.assertEqual(len(ed.doc.layers), 1)

    def test_frame_operations_playback_onion(self):
        ed = self.ed
        self.put(1, 1, 'a')
        ed.add_frame(duplicate=True)
        self.assertEqual((ed.frame, self.ch(1, 1)), (1, 'a'))
        ed.add_frame()
        self.assertEqual((ed.frame, self.ch(1, 1)), (2, ' '))
        ed.move_frame(-1)
        self.assertEqual(ed.frame, 1)
        ed.set_duration(250)
        self.assertEqual(ed.doc.frames[1].duration_ms, 250)
        ed.set_duration(40, all_frames=True)
        self.assertEqual({f.duration_ms for f in ed.doc.frames}, {40})
        ed.delete_frame()
        self.assertEqual(len(ed.doc.frames), 2)
        ed.undo.undo()
        self.assertEqual(len(ed.doc.frames), 3)
        tl = self.w.timeline
        ed.set_frame(0)
        tl.toggle_play()
        self.assertTrue(tl.timer.isActive())
        tl.tick()
        self.assertEqual(ed.frame, 1)
        tl.tick(); tl.tick()
        self.assertEqual(ed.frame, 0)        # looped
        tl.loop.setChecked(False)
        ed.set_frame(2)
        tl.tick()                            # end without loop stops playback
        self.assertFalse(tl.timer.isActive())
        # onion skin: menu action, toolbar action and checkbox are one switch
        tl.onion.setChecked(True)
        self.assertTrue(self.w.onion_act.isChecked() and self.c.onion)
        self.w.onion_act.setChecked(False)
        self.assertFalse(tl.onion.isChecked() or self.c.onion)
        self.w.onion_act.setChecked(True)
        self.c.grab()  # paints the onion layers without error
        self.assertEqual(tl.list.count(), 3)

    def test_layers_panel_rename_only_on_name_column(self):
        lp = self.w.docks['layers'].widget()
        it = lp.tree.topLevelItem(0)
        with mock.patch.object(QInputDialog, 'getText', return_value=('New name', True)) as gt:
            lp.tree.itemDoubleClicked.emit(it, 0)
            lp.tree.itemDoubleClicked.emit(it, 1)
            gt.assert_not_called()
            lp.tree.itemDoubleClicked.emit(it, 2)
            gt.assert_called_once()
        self.assertEqual(self.ed.doc.layers[0].name, 'New name')


class TestTranscribe(Base):
    def setUp(self):
        super().setUp()
        self.img = sample_image(os.path.join(tmp(), 'g.png'))

    def test_every_mode(self):
        dlg = TranscribeDialog(self.w)
        self.assertTrue(dlg.load(self.img))
        self.assertEqual(dlg.width.maximum(), 500)
        for i in range(dlg.mode.count()):
            dlg.mode.setCurrentIndex(i)
            for ramp in range(dlg.ramp.count()):
                dlg.ramp.setCurrentIndex(ramp)
                dlg.refresh()
                self.assertGreater(dlg.view.grid.w, 0)
        dlg.mode.setCurrentIndex(0)
        dlg.dither.setChecked(True)
        dlg.invert.setChecked(True)
        dlg.color.setChecked(False)
        dlg.custom.setText('x')       # one-character ramp with dither used to divide by zero
        dlg.ramp.setCurrentText('Custom')
        dlg.refresh()
        dlg.width.setValue(500)
        dlg.mode.setCurrentIndex(2)
        dlg.refresh()
        self.assertEqual(dlg.view.grid.w, 500)
        with mock.patch.object(window.QMessageBox, 'warning'):
            self.assertFalse(dlg.load(os.path.join(tmp(), 'nope.png')))

    def test_animated_gif_and_odd_frame_sizes(self):
        d = tmp()
        frames = [Image.new('RGB', (40 + 10 * i, 30), (i * 80, 0, 0)) for i in range(3)]
        p = os.path.join(d, 'a.gif')
        frames[0].save(p, save_all=True, append_images=frames[1:], duration=[50, 70, 90], loop=0)
        img = convert.load_image(p)
        out = convert.gif_to_frames(img, width=20)
        self.assertEqual(len(out), 3)
        self.assertEqual({(g.w, g.h) for _, g in out}, {(out[0][1].w, out[0][1].h)})
        self.assertEqual([dur for dur, _ in out], [50, 70, 90])
        sizes = iter([(10, 5), (12, 6), (8, 9)])
        with mock.patch.object(convert, 'image_to_grid', side_effect=lambda *a, **k: Grid(*next(sizes))):
            out = convert.gif_to_frames(img)  # frames that really differ in size are normalised to frame 0
        self.assertEqual({(g.w, g.h) for _, g in out}, {(10, 5)})
        with mock.patch.object(window.TranscribeDialog, 'exec', lambda s: (s.load(p), s.finish('new'), 1)[2]):
            self.assertTrue(self.w.transcribe())
        self.assertEqual(len(self.ed.doc.frames), 3)
        self.assertEqual({(g.w, g.h) for f in self.ed.doc.frames for g in f.grids}, {(self.ed.doc.w, self.ed.doc.h)})
        self.c.grab()

    def test_paste_into_layer_uses_preview_not_all_frames(self):
        d = tmp()
        frames = [Image.new('RGB', (40, 30), (i * 80, 0, 0)) for i in range(3)]
        p = os.path.join(d, 'a.gif')
        frames[0].save(p, save_all=True, append_images=frames[1:], duration=50, loop=0)
        with mock.patch.object(window.TranscribeDialog, 'exec', lambda s: (s.load(p), s.finish('layer'), 1)[2]), \
                mock.patch.object(convert, 'gif_to_frames') as gf:
            self.assertTrue(self.w.transcribe())
            gf.assert_not_called()
        self.assertIsNotNone(self.ed.floating)
        self.assertEqual(len(self.ed.doc.frames), 1)
        self.assertEqual(self.ed.tool.name, 'select')
        self.assertTrue(self.c.hasFocus())


class TestBanner(Base):
    def test_every_style(self):
        b = BannerDialog(self.w, self.ed)
        b.text.setPlainText('Hi 1!\nok')
        for s in convert.STYLES:
            b.style.setCurrentText(s)
            g = b.grid()
            self.assertTrue(any(c[0] != ' ' for c in g.cells), s)

    def test_flf_font_and_banner_to_canvas(self):
        d = tmp()
        p = os.path.join(d, 't.flf')
        with open(p, 'w') as f:
            f.write('flf2a$ 2 2 8 0 1\ncomment\n' + ''.join(f'{chr(c) if chr(c) != "@" else "a"}@\n{chr(c) if chr(c) != "@" else "a"}@@\n'
                                                           for c in range(32, 127)))
        b = BannerDialog(self.w, self.ed)
        b.add_font(p)
        b.text.setPlainText('AB')
        self.assertEqual(b.style.currentText(), 'FIGlet: t.flf')
        self.assertEqual((b.grid().w, b.grid().h), (2, 2))
        with mock.patch.object(window.BannerDialog, 'exec', lambda s: 1):
            self.assertTrue(self.w.banner())
        self.assertIsNotNone(self.ed.floating)
        self.assertTrue(self.c.hasFocus())
        QTest.keyClick(self.c, Qt.Key_Return)
        self.assertIsNone(self.ed.floating)
        with mock.patch.object(window.BannerDialog, 'exec', lambda s: 0):
            self.assertFalse(self.w.banner())

    def test_text_box_to_canvas(self):
        with mock.patch.object(window.TextBoxDialog, 'exec', lambda s: 1):
            self.w.text_box(2, 2, 20, 0)
        self.assertEqual(self.ed.tool.name, 'select')
        self.assertTrue(self.c.hasFocus())
        self.ed.commit_floating()
        self.assertEqual(self.ch(2, 2), '┌')


class TestParticles(Base):
    def test_every_preset_preview_and_bake(self):
        p = self.w.particles
        for name in particles.PRESETS:
            self.ed.emitters.clear()
            self.ed.emitter_index = -1
            p.preset.setCurrentText(name)
            p.add()
            p.toggle_preview()
            for _ in range(6):
                p.step()
            p.toggle_preview()
            p.frames.setValue(10)
            n = len(self.ed.doc.layers)
            p.bake()
            self.assertEqual(len(self.ed.doc.layers), n + 1, name)
            self.assertTrue(any(c[0] != ' ' for f in self.ed.doc.frames for c in f.grids[-1].cells), name)
            self.ed.undo.undo()
            self.assertEqual(len(self.ed.doc.layers), n, name)
        p.remove()
        self.assertEqual(self.ed.emitters, [])

    def test_bake_into_current_layer_and_without_emitters(self):
        msgs = []
        self.ed.message.connect(msgs.append)
        self.ed.bake_particles(3)
        self.assertEqual(msgs[-1], 'No emitters to bake')
        self.w.particles.add()
        self.ed.bake_particles(4, new_layer=False)
        self.assertEqual((len(self.ed.doc.layers), len(self.ed.doc.frames)), (1, 4))


class TestAnimation(Base):
    def setUp(self):
        super().setUp()
        for x, ch in enumerate('abc'):
            self.put(x, 0, ch)
        for _ in range(3):
            self.ed.add_frame(duplicate=True)

    def test_tags_undoable_and_drawn(self):
        ed, tl = self.ed, self.w.timeline
        tl._tag_dialog = lambda t=None: Tag('walk', 1, 2, 'pingpong')
        tl.add_tag()
        self.assertEqual(ed.doc.tags, [Tag('walk', 1, 2, 'pingpong')])
        self.assertEqual(tl.tag.name(), 'walk')
        self.assertEqual(tl.list.item(1).toolTip(), 'walk')
        self.assertEqual(tl.list.item(0).toolTip(), '')
        tl._tag_dialog = lambda t=None: Tag('run', 0, 3)
        tl.edit_tag()
        self.assertEqual(ed.doc.tags[0].name, 'run')
        ed.undo.undo()
        self.assertEqual(ed.doc.tags[0].name, 'walk')
        tl.tag.setCurrentIndex(1)
        tl.del_tag()
        self.assertEqual(ed.doc.tags, [])
        ed.undo.undo()
        self.assertEqual(len(ed.doc.tags), 1)
        ed.set_frame(3)
        ed.delete_frame()  # the tag's end frame is still valid
        ed.set_frame(2)
        ed.delete_frame()
        self.assertEqual((ed.doc.tags[0].start, ed.doc.tags[0].end), (1, 1))

    def test_tag_dialog_values(self):
        from ascii_studio.dialogs import TagDialog
        d = TagDialog(self.w, 4, Tag('x', 0, 0))
        d.start.setValue(3)
        d.end.setValue(2)
        d.name.setText(' hop ')
        d.mode.setCurrentText('pingpong')
        self.assertEqual(d.tag(), Tag('hop', 1, 2, 'pingpong'))

    def test_timeline_plays_only_a_tag(self):
        ed, tl = self.ed, self.w.timeline
        ed.tag_op('t', lambda tags: tags.append(Tag('mid', 1, 2)))
        tl.tag.setCurrentIndex(1)
        ed.set_frame(0)
        tl.toggle_play()
        seen = [ed.frame]
        for _ in range(4):
            tl.tick()
            seen.append(ed.frame)
        tl.toggle_play()
        self.assertEqual(seen, [1, 2, 1, 2, 1])
        self.assertIsNone(tl.pos)

    def test_preview_dock_plays_and_follows_edits(self):
        ed = self.ed
        pv = self.w.docks['preview']
        self.assertTrue(pv.isFloating() and pv.isHidden())
        pv.setFloating(False)  # a shown floating window outlives the test and steals focus from later ones
        pv.show()
        p = pv.widget()
        self.assertTrue(p.timer.isActive())
        ed.doc.frames[1].grids[0].set(0, 1, ('Z', None, None))
        ed.changed.emit()
        p.pos = 1
        p.show_frame()
        self.assertEqual(p.view.grid.rows()[1][0], 'Z')
        ed.set_frame(0)
        self.put(0, 2, 'E')  # edit while the preview keeps its own frame
        self.assertEqual(p.view.grid.rows()[1][0], 'Z')
        p.pos = 0
        p.tick()
        self.assertEqual(p.pos, 1)
        p.toggle()
        self.assertFalse(p.timer.isActive())
        p.toggle()
        ed.tag_op('t', lambda tags: tags.append(Tag('mid', 1, 2)))
        p.tag.setCurrentIndex(1)
        p.pingpong.setChecked(True)
        self.assertEqual(p.seq(), [1, 2])
        ed.tag_op('t', lambda tags: tags.__setitem__(0, Tag('mid', 0, 3, 'loop')))
        self.assertEqual(p.seq(), [0, 1, 2, 3, 2, 1])

    def test_tween_dialog_and_undo(self):
        from ascii_studio.dialogs import TweenDialog
        ed = self.ed
        ed.set_frame(0)
        dlg = TweenDialog(self.w, ed)
        dlg.count.setValue(6)  # runs past the 4 frames: the animation grows
        dlg.effect.setCurrentText('move')
        dlg.dx.setValue(5)
        self.assertTrue(dlg.rows['dx'][1].isVisibleTo(dlg) and not dlg.rows['edge'][1].isVisibleTo(dlg))
        p = dlg.params()
        self.assertEqual((p['start'], p['n'], p['dx']), (0, 6, 5))
        with mock.patch.object(window.TweenDialog, 'exec', return_value=1), \
                mock.patch.object(window.TweenDialog, 'params', return_value=dict(layer=0, start=0, n=6, effect='move', dx=5, dy=0, edge='left')):
            self.w.tween()
        self.assertEqual(len(ed.doc.frames), 6)
        self.assertEqual(ed.doc.frames[5].grids[0].rows()[0][:8], '     abc')
        ed.undo.undo()
        self.assertEqual(len(ed.doc.frames), 4)
        self.assertEqual(ed.doc.frames[0].grids[0].rows()[0][:3], 'abc')

    def test_sheet_apng_and_tag_range_exports(self):
        w, ed = self.w, self.ed
        d = tmp()
        ed.doc.frames[1].grids[0].set(0, 1, ('X', None, None))  # identical neighbours get merged by the encoders
        ed.doc.frames[2].grids[0].set(0, 1, ('Z', None, None))
        ed.doc.frames[3].grids[0].set(0, 1, ('Y', None, None))
        ed.tag_op('t', lambda tags: tags.append(Tag('end', 2, 3)))
        a = w.export('apng', os.path.join(d, 'a.png'), px=8, tag=None)
        im = Image.open(a)
        self.assertEqual((im.n_frames, im.info['loop']), (4, 0))
        self.assertEqual(Image.open(w.export('apng', os.path.join(d, 'b.png'), px=8, tag='end')).n_frames, 2)
        self.assertEqual(Image.open(w.export('gif', os.path.join(d, 'g.gif'), px=8, tag='end')).n_frames, 2)
        one = Image.open(w.export('sheet', os.path.join(d, 's1.png'), px=8, columns=2, tag='end'))
        full = Image.open(w.export('sheet', os.path.join(d, 's2.png'), px=8, columns=2, tag=None))
        two = Image.open(w.export('sheet', os.path.join(d, 's3.png'), px=8, columns=1, tag=None))
        cw, ch = full.width // 2, full.height // 2
        self.assertEqual((one.width, one.height), (cw * 2, ch))
        self.assertEqual((two.width, two.height), (cw, ch * 4))
        w.export('player.html', os.path.join(d, 'p.html'), tag='end')
        self.assertEqual(open(os.path.join(d, 'p.html')).read().count('[100, "'), 2)
        w.export('py', os.path.join(d, 'p.py'), mode='16', tag='end')
        self.assertEqual(open(os.path.join(d, 'p.py')).read().count('[100, "'), 2)
        full_html = fileio.export_html_player(ed.doc)
        self.assertEqual(full_html.count('[100, "'), 4)


class TestExportsImports(Base):
    def setUp(self):
        super().setUp()
        ed = self.ed
        ed.opts['box'] = 'single'
        ed.set_colors(fg=0xff8800, bg=0x001122)
        self.drag('rect', (2, 2), (12, 6))
        ed.set_colors(fg=None, bg=None)
        ed.set_char('é')
        self.drag('pencil', (20, 3), (25, 3))
        ed.add_frame(duplicate=True)
        self.put(30, 20, 'Z')  # frames must differ or the GIF encoder merges them
        self.d = tmp()

    def test_every_export_and_reopen(self):
        w, d = self.w, self.d
        out = {}
        for kind, name, opt in (('txt', 'a.txt', {}), ('ans', 'a.ans', {'mode': 'truecolor'}), ('ans', 'b.ans', {'mode': '256'}),
                                ('ans', 'c.ans', {'mode': '16'}), ('html', 'a.html', {}), ('png', 'a.png', {'px': 10}),
                                ('gif', 'a.gif', {'px': 8}), ('player.html', 'p.html', {}), ('py', 'p.py', {'mode': '16'})):
            out[name] = w.export(kind, os.path.join(d, name), **opt)
            self.assertGreater(os.path.getsize(out[name]), 0, name)
        fd = os.path.join(d, 'f')
        os.mkdir(fd)
        w.export('frames', fd)
        self.assertEqual(len(os.listdir(fd)), 2)
        with open(out['p.py']) as f:
            compile(f.read(), 'p.py', 'exec')
        with open(out['a.html']) as f:
            self.assertIn('<pre', f.read())
        self.assertEqual(Image.open(out['a.gif']).n_frames, 2)
        self.assertEqual(Image.open(out['a.png']).mode, 'RGBA')
        want = self.ed.composite().rows()
        for name in ('a.txt', 'a.ans', 'b.ans', 'c.ans'):
            self.assertTrue(w.open_path(out[name]), name)
            got = self.ed.grid().rows()
            self.assertEqual([r.rstrip() for r in got[:7]], [r.rstrip() for r in want[:7]], name)
            self.assertIsNone(w.path)  # imports never overwrite the source file

    def test_astudio_save_reopen(self):
        path = os.path.join(self.d, 'doc.astudio')
        self.w.path = path
        self.ed.set_frame(0)
        self.put(1, 1, 'q')
        self.assertTrue(self.w.save())
        self.assertTrue(self.w.open_path(path))
        self.assertEqual(self.w.path, path)
        self.assertEqual(self.ch(1, 1), 'q')
        self.assertEqual(self.w.recent()[0], os.path.abspath(path))

    def test_export_cancel_and_failure(self):
        with mock.patch.object(window.QFileDialog, 'getSaveFileName', return_value=('', '')):
            self.assertIsNone(self.w.export('txt'))
        with mock.patch.object(window.QMessageBox, 'warning') as warn:
            self.assertIsNone(self.w.export('txt', os.path.join(self.d, 'no', 'such', 'dir', 'x.txt')))
            warn.assert_called_once()


class TestThemesStartFont(Base):
    def test_all_themes(self):
        w = self.w
        for name, t in theme.THEMES.items():
            w.set_theme(name)
            self.assertEqual(self.c.paper.name(), t['paper'])
            self.assertEqual(self.c.ink.name(), t['ink'])
            self.assertTrue(w.theme_acts[name].isChecked())
            self.assertEqual(w.theme_combo.currentText(), name)
            self.assertEqual(w.start.theme.currentText(), name)
            self.assertEqual(w.settings.value('theme'), name)
            self.assertEqual(theme.CURRENT['name'], name)
            self.assertFalse(next(iter(w.glyphs)).icon().isNull())
            w.grab()
        w.theme_acts['Phosphor'].trigger()
        self.assertEqual(theme.CURRENT['name'], 'Phosphor')
        w.theme_combo.textActivated.emit('Synthwave')
        self.assertEqual(self.c.paper.name(), theme.THEMES['Synthwave']['paper'])
        w.set_theme('Nonsense', save=False)       # unknown name falls back to the default
        self.assertEqual(theme.CURRENT['name'], theme.DEFAULT)
        w.set_theme('Paper')
        w2 = MainWindow()
        self.assertEqual(theme.CURRENT['name'], 'Paper')   # next window reads the saved theme
        w2.close()
        w.set_theme('Midnight')

    def test_gridview_follows_theme(self):
        v = GridView()
        v.set_grid(Grid(3, 3))
        v.show()
        self.w.set_theme('Paper')
        self.assertEqual(v.grab().toImage().pixelColor(0, 0).name(), theme.THEMES['Paper']['paper'])
        v.close()
        self.w.set_theme('Midnight')

    def test_start_screen_buttons(self):
        q = mock.patch.object(window.QMessageBox, 'question', return_value=window.QMessageBox.Discard)
        q.start()  # earlier steps leave the document dirty; never let a modal prompt block the test
        self.addCleanup(q.stop)
        w = MainWindow()
        self.assertIs(w.stack.currentWidget(), w.start)
        self.assertTrue(w.start.logo.timer.isActive())
        self.assertTrue(all(d.isHidden() for d in w.docks.values()))
        newb = [b for b in w.start.findChildren(QPushButton) if 'New canvas' in b.text() and '120' in b.text()][0]
        newb.click()
        self.assertEqual((w.ed.doc.w, w.ed.doc.h), (120, 40))
        self.assertIsNot(w.stack.currentWidget(), w.start)
        self.assertFalse(w.start.logo.timer.isActive())
        self.assertTrue(all(not d.isHidden() for n, d in w.docks.items() if n != 'preview'))
        w.by_name['Start Screen'].trigger()
        self.assertIs(w.stack.currentWidget(), w.start)
        for text, target, ret in (('Custom size', 'SizeDialog', 1), ('Banner text', 'BannerDialog', 1)):
            b = [x for x in w.start.findChildren(QPushButton) if text in x.text()][0]
            with mock.patch.object(getattr(window, target), 'exec', lambda s, r=ret: r):
                b.click()
            self.assertIsNot(w.stack.currentWidget(), w.start, text)
            w.show_start(True)
        img = sample_image(os.path.join(tmp(), 'i.png'))
        b = [x for x in w.start.findChildren(QPushButton) if 'Image / GIF' in x.text()][0]
        with mock.patch.object(window.TranscribeDialog, 'exec', lambda s: (s.load(img), s.finish('new'), 1)[2]):
            b.click()
        self.assertIsNot(w.stack.currentWidget(), w.start)
        w.show_start(True)
        p = os.path.join(tmp(), 'r.astudio')
        fileio.save_astudio(w.ed.doc, p)
        w.add_recent(p)
        b = [x for x in w.start.findChildren(QPushButton) if 'Open file' in x.text()][0]
        with mock.patch.object(window.QFileDialog, 'getOpenFileName', return_value=(p, '')):
            b.click()
        self.assertEqual(w.path, p)
        w.show_start(True)
        self.assertEqual(w.start.recent.item(0).data(Qt.UserRole), os.path.abspath(p))
        w.path = None
        w.start.recent.itemClicked.emit(w.start.recent.item(0))
        self.assertEqual(w.path, p)
        self.assertIsNot(w.stack.currentWidget(), w.start)
        w.show_start(True)
        [x for x in w.start.findChildren(QPushButton) if 'Continue' in x.text()][0].click()
        self.assertIsNot(w.stack.currentWidget(), w.start)
        w.show_start(False)  # idempotent
        w.show_start(True)
        w.ed.flush()
        w.ed.undo.setClean()
        w.close()  # closing on the start screen must save the editor layout, not the hidden one
        w3 = MainWindow()
        w3.show_start(False)
        self.assertTrue(all(not d.isHidden() for d in w3.docks.values()))
        w3.close()

    def test_failed_start_actions_stay_on_start_screen(self):
        w = MainWindow()
        with mock.patch.object(window.QFileDialog, 'getOpenFileName', return_value=('', '')):
            w.from_start(w.open_dialog)
        with mock.patch.object(window.BannerDialog, 'exec', lambda s: 0):
            w.from_start(w.banner)
        with mock.patch.object(window.QMessageBox, 'warning'):
            w.from_start(w.open_recent, os.path.join(tmp(), 'gone.astudio'))
        self.assertIs(w.stack.currentWidget(), w.start)
        w.close()

    def test_font_change(self):
        with mock.patch.object(QFontDialog, 'getFont', return_value=(True, QFont('DejaVu Sans Mono'))):
            self.w.choose_font()
        self.assertEqual(self.w.settings.value('font'), 'DejaVu Sans Mono')
        self.assertEqual(self.c.width(), self.ed.doc.w * self.c.cw)
        self.c.base_px = 24
        self.c.update_metrics()
        self.assertGreater(self.c.cw, 10)
        self.w.settings.remove('font')


class TestGuiRegressions(Base):
    def test_paste_lands_on_hovered_cell(self):
        QTest.mouseMove(self.c, self.pt(12, 7))
        self.ed.paste('hi')
        self.assertEqual((self.ed.floating['x'], self.ed.floating['y']), (12, 7))
        self.ed.cancel_floating()
        self.ed.hover = (500, 500)
        self.ed.paste('hi')
        self.assertEqual((self.ed.floating['x'], self.ed.floating['y']), (79, 24))  # clamped inside the canvas
        self.ed.cancel_floating()

    def test_paste_via_window_focuses_canvas(self):
        self.w.docks['chars'].widget().entry.setFocus()
        QApplication.clipboard().setText('zz')
        self.w.paste()
        self.assertTrue(self.c.hasFocus())

    def test_text_caret_stays_inside_canvas(self):
        self.drag('text', (0, 0))
        for k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Backspace):
            QTest.keyClick(self.c, k)
        self.assertEqual(self.w.tools['text'].caret, (0, 0))
        self.drag('text', (79, 24))
        for k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Return):
            QTest.keyClick(self.c, k)
        QTest.keyClicks(self.c, 'abc')
        x, y = self.w.tools['text'].caret
        self.assertTrue(0 <= x < 80 and 0 <= y < 25)
        QTest.keyClick(self.c, Qt.Key_Escape)

    def test_fill_selection_without_selection(self):
        msgs = []
        self.ed.message.connect(msgs.append)
        self.w.by_name['Fill Selection'].trigger()
        self.assertEqual(msgs, ['No selection'])
        self.assertTrue(all(c == EMPTY for c in self.ed.grid().cells))
        self.assertEqual(self.ed.undo.count(), 0)

    def test_zoom_keys_and_canvas_hover(self):
        keys = [k.toString() for k in self.w.by_name['Zoom In'].shortcuts()]
        self.assertIn('Ctrl+=', keys)
        z = self.c.zoom
        self.w.by_name['Zoom In'].trigger()
        self.assertGreater(self.c.zoom, z)
        self.w.by_name['Zoom Out'].trigger()
        self.assertEqual(self.c.cursor().shape(), Qt.CrossCursor)
        self.ed.opts.update(size=3, round=False)
        self.w.set_tool('pencil')
        QTest.mouseMove(self.c, self.pt(10, 10))
        self.assertEqual(self.c.hover_cell, (10, 10))
        self.c.grab()  # paints the 3x3 footprint
        QApplication.sendEvent(self.c, QEvent(QEvent.Leave))
        self.assertIsNone(self.c.hover_cell)
        self.assertEqual(self.ed.hover, (10, 10))  # pastes still know the last position
        self.ed.opts['size'] = 1

    def test_toolbars_and_no_tools_dock(self):
        names = {tb.objectName() for tb in self.w.findChildren(window.QToolBar)}
        self.assertEqual(names, {'tools', 'main'})
        self.assertFalse(hasattr(panels, 'ToolsPanel'))
        self.assertNotIn('tools', self.w.docks)
        tools_bar = self.w.toolbars[0]
        self.assertEqual(len(tools_bar.actions()), len(self.w.tools))
        self.assertTrue(all(not a.icon().isNull() for a in tools_bar.actions()))
        self.w.show_start(True)
        self.assertTrue(all(tb.isHidden() for tb in self.w.toolbars))
        self.w.show_start(False)
        self.assertTrue(all(not tb.isHidden() for tb in self.w.toolbars))


# ---- fuzz: loaders are trust boundaries, only ValueError may escape ----
def mutants(data, rng, n=150):
    """Truncations, random byte flips and pure noise derived from a valid sample."""
    yield data
    for _ in range(n):
        yield data[:rng.randrange(len(data) + 1)]
        b = bytearray(data)
        for _ in range(rng.randint(1, 6)):
            if b:
                b[rng.randrange(len(b))] = rng.randrange(256)
        yield bytes(b)
        yield rng.randbytes(rng.randint(0, 300))


class TestFuzz(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(1234)
        self.d = tmp()

    def valid_doc_bytes(self):
        doc = Document(6, 3)
        doc.add_layer('two')
        doc.frames[0].grids[1].set(1, 1, ('x', 0xff0000, 0x00ff00))
        doc.tags = [Tag('walk', 0, 0, 'pingpong')]
        doc.guides = [{'axis': 'v', 'pos': 3}]
        doc.emitters = [particles.preset('Fire', 6, 3)]
        p = os.path.join(self.d, 'v.astudio')
        fileio.save_astudio(doc, p)
        with open(p, 'rb') as f:
            return f.read()

    def test_load_astudio(self):
        p = os.path.join(self.d, 'f.astudio')
        valid = self.valid_doc_bytes()
        raw = gzip.decompress(valid)
        inputs = list(mutants(valid, self.rng))
        inputs += [gzip.compress(m) for m in mutants(raw, self.rng)]  # valid gzip around damaged JSON
        # shape-level damage: right JSON, wrong types / values
        d = json.loads(raw)
        for _ in range(100):
            e = json.loads(raw)
            node = e
            while isinstance(node, (dict, list)) and node:
                k = self.rng.choice(list(node) if isinstance(node, dict) else range(len(node)))
                if isinstance(node[k], (dict, list)) and self.rng.random() < 0.7:
                    node = node[k]
                else:
                    node[k] = self.rng.choice([None, -1, 10 ** 12, 'zz', [], {}, 1.5, True, [1, 2], 'x' * 50])
                    break
            inputs.append(gzip.compress(json.dumps(e).encode()))
        inputs += [gzip.compress(b'[' * 100000), gzip.compress(b'{"a":' * 50000), b'', b'\x1f\x8b']
        self.assertIsInstance(d, dict)
        ok = 0
        for data in inputs:
            with open(p, 'wb') as f:
                f.write(data)
            try:
                fileio.load_astudio(p)
                ok += 1
            except ValueError:
                pass
        self.assertGreater(ok, 0)  # the unmodified sample really loads
        with self.assertRaises(ValueError):
            fileio.load_astudio(os.path.join(self.d, 'missing.astudio'))

    def test_import_txt_and_ansi(self):
        txt = 'héllo\tworld\n\x00\x07\x1b[31mred\x1b[0m\r\nlast'.encode()
        ans = b'\x1b[1;31mHi\x1b[0m\x1b[38;2;1;2;3mX\x1b[48;5;200mY\x1b[2J\x1b[5C\x1b[3;4H\x1b[K\nz\x1b[?25l'
        for fn, sample in ((fileio.import_txt, txt), (fileio.import_ansi, ans)):
            for data in mutants(sample, self.rng, 300):
                try:
                    g = fn(data)
                    self.assertEqual(len(g.cells), g.w * g.h)
                    self.assertTrue(all(c[0].isprintable() and len(c[0]) == 1 for c in g.cells))
                except ValueError:
                    pass
        for data in (b'\x1b[' + b'9' * 5000 + b'C', b'\x1b[999999999;999999999H', b'\n' * 100000, b'\x1b[5000Cx', b'a' * 200000):
            try:
                fileio.import_ansi(data)
                fileio.import_txt(data)
            except ValueError:
                pass

    def test_load_image(self):
        base = os.path.join(self.d, 'base')
        samples = []
        for fmt, ext in (('PNG', 'png'), ('GIF', 'gif'), ('JPEG', 'jpg'), ('BMP', 'bmp')):
            p = f'{base}.{ext}'
            Image.new('RGB', (20, 10), (200, 30, 90)).save(p, fmt)
            with open(p, 'rb') as f:
                samples.append(f.read())
        p = os.path.join(self.d, 'fuzz.img')
        loaded = 0
        for sample in samples:
            for data in mutants(sample, self.rng, 60):
                with open(p, 'wb') as f:
                    f.write(data)
                try:
                    img = convert.load_image(p)
                    convert.image_to_grid(img, width=10)
                    loaded += 1
                except ValueError:
                    pass
        self.assertGreaterEqual(loaded, 4)
        with self.assertRaises(ValueError):
            convert.load_image(os.path.join(self.d, 'missing.png'))
        with self.assertRaises(ValueError):
            convert.load_image(self.d)

    def test_parse_flf(self):
        valid = 'flf2a$ 2 2 8 0 1\nc\n' + ''.join('x@\nx@@\n' for _ in range(95))
        for data in mutants(valid.encode(), self.rng, 300):
            try:
                f = convert.parse_flf(data.decode('utf-8', 'replace'))
                convert.render_figlet(f, 'Hello\nAB')
            except ValueError:
                pass
        for head in ('flf2a$ 100000 2 8 0 1', 'flf2a$ 0 0 0 0 0', 'flf2a$ x y z 0 q', 'flf2a', 'flf2a$ 1 1 1 1 99999999', ''):
            try:
                convert.parse_flf(head + '\n' + 'x@@\n' * 200)
            except ValueError:
                pass


class TestB3(Base):
    ALT = Qt.AltModifier

    def xs(self, cells):
        for x, y in cells:
            self.put(x, y, 'x')

    def test_wand_and_mask_selection(self):
        ed = self.ed
        self.xs([(2, 2), (3, 2), (2, 3), (8, 8)])
        ed.opts.update(match='char', contiguous=True)
        self.drag('wand', (2, 2))
        self.assertEqual(ed.selection, (2, 2, 2, 2))
        self.assertEqual(ed.sel_mask, {2 * 80 + 2, 2 * 80 + 3, 3 * 80 + 2})  # not the (3, 3) corner, not (8, 8)
        self.drag('wand', (8, 8), mods=SHIFT)
        self.assertEqual(len(ed.sel_mask), 4)
        self.assertEqual(ed.selection, (2, 2, 7, 7))
        self.drag('wand', (3, 2), mods=self.ALT)       # Alt subtracts; it does not pick a color
        self.assertEqual(ed.sel_cells(), {8 * 80 + 8})
        self.assertEqual(ed.selection, (8, 8, 1, 1))
        self.drag('select', (2, 2), (3, 3), mods=SHIFT)  # rectangle added
        self.assertEqual(len(ed.sel_mask), 5)
        self.drag('select', (2, 2), (3, 2), mods=self.ALT)
        self.assertEqual(len(ed.sel_mask), 3)
        self.drag('wand', (2, 3), mods=self.ALT)       # the whole x blob goes, (3, 3) and (8, 8) stay
        self.assertEqual(ed.sel_cells(), {3 * 80 + 3, 8 * 80 + 8})
        ed.set_selection(None)
        self.assertIsNone(ed.sel_mask)
        ed.opts.update(match='both', contiguous=True)

    def test_mask_respected_by_lift_copy_delete_fill(self):
        ed = self.ed
        self.xs([(2, 2), (3, 2), (2, 3)])
        self.put(3, 3, 'y')
        ed.opts.update(match='char', contiguous=True)
        self.drag('wand', (2, 2))
        ed.select_cells({2 * 80 + 2, 2 * 80 + 3, 3 * 80 + 2, 3 * 80 + 3} - {3 * 80 + 3})
        w, h, cells = ed.selected_cells()
        self.assertEqual((w, h, ''.join(c[0] for c in cells)), (2, 2, 'xxx '))
        ed.copy()
        self.assertEqual(ed.clipboard[2][3], EMPTY)
        ed.fill_selection()                            # only the mask cells
        self.assertEqual((self.ch(3, 3), self.ch(2, 2)), ('y', '#'))
        ed.undo.undo()
        ed.lift_selection()                            # leaves the unselected cell
        self.assertEqual((self.ch(3, 3), self.ch(2, 2)), ('y', ' '))
        self.assertEqual(sum(c != EMPTY for c in ed.floating['cells']), 3)
        ed.commit_floating()
        ed.set_selection(None)
        ed.select_cells({2 * 80 + 2, 3 * 80 + 3})
        ed.delete()
        self.assertEqual((self.ch(2, 2), self.ch(3, 3), self.ch(3, 2)), (' ', ' ', 'x'))
        ed.undo.undo()
        self.assertEqual((self.ch(2, 2), self.ch(3, 3)), ('x', 'y'))
        ed.opts.update(match='both')

    def test_select_same_and_global_wand(self):
        ed = self.ed
        self.put(1, 1, 'a', fg=5)
        self.put(9, 9, 'a', fg=6)
        self.put(5, 5, 'b', fg=5)
        ed.hover = (1, 1)
        self.w.by_name['Select Same Char'].trigger()
        self.assertEqual(ed.sel_cells(), {80 + 1, 9 * 80 + 9})
        self.w.by_name['Select Same Color'].trigger()
        self.assertEqual(ed.sel_cells(), {80 + 1, 5 * 80 + 5})
        ed.set_selection(None)
        ed.opts.update(match='char', contiguous=False)
        self.drag('wand', (9, 9))
        self.assertEqual(len(ed.sel_mask), 2)
        ed.opts.update(match='both', contiguous=True)

    def test_rotate_and_scale_floating(self):
        ed = self.ed
        for x in (2, 3, 4):
            self.put(x, 5, '─')
        ed.set_selection((2, 5, 3, 1))
        self.w.by_name['Rotate 90° CW'].trigger()
        f = ed.floating
        self.assertEqual((f['w'], f['h'], [c[0] for c in f['cells']]), (1, 3, ['│'] * 3))
        self.assertEqual((f['x'], f['y']), (3, 4))      # rotated about its centre
        self.w.by_name['Rotate 90° CCW'].trigger()
        self.assertEqual((f['w'], f['h'], f['cells'][0][0]), (3, 1, '─'))
        with mock.patch.object(window.QInputDialog, 'getInt', return_value=(200, True)):
            self.w.by_name['Scale…'].trigger()
        self.assertEqual((f['w'], f['h']), (6, 2))
        ed.scale(1000)                                  # clamped to 400%
        self.assertEqual(f['w'], 24)
        ed.commit_floating()
        self.assertEqual(self.ch(2, 5), '─')
        ed.undo.undo()
        self.assertEqual(self.row(5, 2, 5), '───')
        ed.set_selection(None)
        ed.rotate(True)                                 # nothing selected: a message, not a crash
        self.assertIsNone(ed.floating)

    def test_selection_as_brush(self):
        ed = self.ed
        self.put(0, 0, 'a')
        self.put(2, 0, 'b', fg=3)
        ed.set_selection((0, 0, 3, 1))
        self.w.by_name['Use Selection as Brush'].trigger()
        self.assertEqual(ed.brush_cells[:2], (3, 1))
        self.put(10, 5, 'q')
        self.drag('pencil', (10, 5))
        self.assertEqual(self.row(5, 9, 12), 'aqb')  # the centre cell is transparent: 'q' stays
        self.assertEqual(ed.grid().get(11, 5), ('b', 3, None))
        self.w.by_name['Clear Brush'].trigger()
        self.drag('pencil', (20, 5))
        self.assertEqual(self.row(5, 19, 22), ' # '.replace(' ', ' ')[:0] + ' #' + ' ')

    def test_stamps_dock(self):
        ed = self.ed
        panel = self.w.docks['stamps'].widget()
        names = [s['name'] for s in panel.items]
        self.assertIn('Window', names)
        s = panel.items[names.index('Table')]
        panel.show_preview(names.index('Table'))
        self.assertEqual(panel.view.grid.w, s['w'])
        panel.click(panel.list.item(names.index('Table')))
        self.assertEqual((ed.floating['w'], ed.floating['h']), (s['w'], s['h']))
        self.assertEqual(ed.tool.name, 'select')
        ed.cancel_floating()
        self.put(1, 1, 'z')
        ed.set_selection((1, 1, 1, 1))
        with mock.patch.object(QInputDialog, 'getText', return_value=('dot', True)):
            self.w.by_name['Save Selection as Stamp…'].trigger()
        mine = [i for i, t in enumerate(panel.items) if t['user']]
        self.assertEqual([panel.items[i]['name'] for i in mine], ['dot'])
        self.assertTrue(os.path.exists(os.path.join(os.environ['XDG_DATA_HOME'], 'ascii-studio', 'stamps', 'dot.json')))
        panel.list.setCurrentRow(mine[0])
        panel.delete()
        self.assertFalse(any(t['user'] for t in panel.items))
        panel.list.setCurrentRow(0)
        panel.delete()                                  # built-ins are never deleted
        self.assertIn('Window', [t['name'] for t in panel.items])

    def test_pixel_pencil(self):
        ed, c = self.ed, self.c
        self.w.set_tool('pixel')
        cx = 3 * c.cw + c.cw // 2
        top, bot = QPoint(cx, 2 * c.chh + 1), QPoint(cx, 2 * c.chh + c.chh - 1)
        ed.fg = 0xff0000
        n = ed.undo.count()
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, top)
        self.assertEqual(ed.grid().get(3, 2), ('▀', 0xff0000, None))
        ed.fg = 0x00ff00
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, bot)
        self.assertEqual(ed.grid().get(3, 2), ('▀', 0xff0000, 0x00ff00))
        ed.fg = None                                    # default color erases a half
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, top)
        self.assertEqual(ed.grid().get(3, 2), ('▄', 0x00ff00, None))
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, bot)
        self.assertEqual(ed.grid().get(3, 2), EMPTY)
        self.assertEqual(ed.undo.count(), n + 4)
        self.put(6, 2, 'x', fg=5, bg=7)                 # a non-block cell starts from its own colors
        ed.fg = 0x0000ff
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, QPoint(6 * c.cw + 2, 2 * c.chh + 1))
        self.assertEqual(ed.grid().get(6, 2), ('▀', 0x0000ff, 7))
        self.put(8, 2, '█', fg=9)
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, QPoint(8 * c.cw + 2, 2 * c.chh + c.chh - 1))
        ed.fg = 4
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, QPoint(8 * c.cw + 2, 2 * c.chh + c.chh - 1))
        self.assertEqual(ed.grid().get(8, 2), ('▀', 9, 4))
        # a drag across half-cell rows paints a connected stroke in one undo step
        n = ed.undo.count()
        QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, QPoint(cx, 10 * c.chh + 1))
        QTest.mouseMove(c, QPoint(cx, 14 * c.chh + 1))
        QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, QPoint(cx, 14 * c.chh + 1))
        self.assertEqual(ed.undo.count(), n + 1)
        self.assertTrue(all(ed.grid().get(3, y)[0] != ' ' for y in range(10, 15)))

    def test_gradient_dither_and_pattern_fills(self):
        ed = self.ed
        o = ed.opts
        ed.fg, ed.bg, ed.ch = 0xff0000, 0x0000ff, '#'
        ed.set_selection((0, 0, 10, 1))
        o['fill_mode'] = 'gradient'
        n = ed.undo.count()
        self.drag('fill', (0, 0), (9, 0))
        cols = [ed.grid().get(x, 0)[1] for x in range(10)]
        self.assertEqual((cols[0], cols[9]), (0xff0000, 0x0000ff))
        self.assertTrue(all(a != b for a, b in zip(cols, cols[1:])))
        self.assertEqual(ed.undo.count(), n + 1)
        ed.undo.undo()
        self.assertEqual(self.row(0, 0, 10), ' ' * 10)
        self.drag('fill', (4, 0))                       # a click sweeps left to right
        self.assertEqual(ed.grid().get(0, 0)[1], 0xff0000)
        ed.undo.undo()
        o['fill_mode'] = 'dither'
        o['dither_ramp'] = ' .:#'
        ed.set_selection((0, 0, 8, 4))
        self.drag('fill', (0, 0), (7, 0))
        self.assertEqual(self.row(0, 0, 8)[0] + self.row(0, 0, 8)[-1], ' #')
        self.assertTrue(set(self.row(1, 0, 8)) <= set(' .:#'))
        ed.undo.undo()
        o['dither_ramp'] = ''
        self.drag('fill', (0, 0), (7, 0))
        cells = [ed.grid().get(x, y) for x in range(8) for y in range(4)]
        self.assertTrue(all(c[0] == '█' and c[1] in (0xff0000, 0x0000ff) for c in cells))
        self.assertEqual({c[1] for c in cells}, {0xff0000, 0x0000ff})
        ed.undo.undo()
        ed.set_selection(None)                          # no selection: the flood region
        o.update(match='char', contiguous=True, fill_mode='gradient')
        self.xs([(2, 2), (3, 2), (4, 2)])
        self.drag('fill', (2, 2), (4, 2))
        self.assertEqual(ed.grid().get(4, 2)[1], 0x0000ff)
        self.assertEqual(self.ch(5, 2), ' ')
        o.update(match='both', fill_mode='solid')
        ed.undo.undo()
        ed.undo.undo()
        # pattern fill tiles the clipboard from the selection's corner
        ed.clipboard = (2, 1, [('a', None, None), ('b', None, None)])
        ed.set_selection((1, 1, 5, 2))
        self.w.by_name['Pattern Fill'].trigger()
        self.assertEqual((self.row(1, 1, 6), self.row(2, 1, 6)), ('ababa', 'ababa'))
        ed.undo.undo()
        self.assertEqual(self.row(1, 1, 6), '     ')

    def test_replace(self):
        ed = self.ed
        ed.add_layer()
        ed.add_frame(True)
        for fi in range(2):
            for li in range(2):
                ed.doc.frames[fi].grids[li].set(1, 1, ('a', 5, None))
                ed.doc.frames[fi].grids[li].set(2, 1, ('a', 6, None))
        ed.frame, ed.layer = 0, 1
        n = ed.undo.count()
        self.assertEqual(ed.replace(('a', 5, ...), ('b', ..., 9)), 1)
        self.assertEqual(ed.doc.frames[0].grids[1].get(1, 1), ('b', 5, 9))
        self.assertEqual(ed.doc.frames[0].grids[0].get(1, 1), ('a', 5, None))
        self.assertEqual(ed.undo.count(), n + 1)
        ed.undo.undo()
        self.assertEqual(ed.doc.frames[0].grids[1].get(1, 1), ('a', 5, None))
        self.assertEqual(ed.replace(('a', ..., ...), ('c', ..., ...), 'layers'), 4)  # both layers, this frame
        self.assertEqual(ed.doc.frames[1].grids[1].get(1, 1)[0], 'a')
        ed.undo.undo()
        ed.doc.layers[0].locked = True
        self.assertEqual(ed.replace(('a', ..., ...), (..., None, ...), 'frames'), 4)  # locked layers are skipped
        self.assertEqual(ed.doc.frames[1].grids[1].get(1, 1), ('a', None, None))
        self.assertEqual(ed.doc.frames[1].grids[0].get(1, 1), ('a', 5, None))
        ed.undo.undo()
        self.assertEqual(ed.doc.frames[1].grids[1].get(1, 1), ('a', 5, None))
        self.assertEqual(ed.replace(('q', ..., ...), ('r', ..., ...)), 0)

    def test_replace_dialog(self):
        dlg = window.ReplaceDialog(self.w, 'a')
        dlg.r[0].setText('z')
        dlg.f[2].setText('none')
        dlg.r[1].setText('#ff8000')
        dlg.scope.setCurrentIndex(2)
        self.assertEqual(dlg.values(), (('a', ..., None), ('z', 0xff8000, ...), 'frames'))
        dlg.f[1].setText('red')
        dlg.accept()
        self.assertEqual(dlg.result(), 0)
        self.assertIn('bad color', dlg.err.text())
        self.put(4, 4, 'a')
        self.ed.hover = (4, 4)

        def run(d):
            d.r[0].setText('m')
            return 1
        with mock.patch.object(window.ReplaceDialog, 'exec', run):
            self.w.by_name['Replace…'].trigger()
        self.assertEqual(self.ch(4, 4), 'm')

    def test_guides_rulers_and_snap(self):
        ed, c = self.ed, self.c
        top, left = self.w.rulers_box.rulers
        self.assertTrue(top.isVisible() and left.isVisible())

        def on(ruler, x, y):  # ruler-local point over canvas cell (x, y)
            return ruler.mapFromGlobal(c.mapToGlobal(self.pt(x, y)))

        # drag from the top ruler into the canvas: a horizontal guide at row 7
        p = on(top, 5, 0)
        p.setY(8)
        QTest.mousePress(top, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(top, on(top, 5, 7))
        self.assertEqual(c.shown_guides(), [{'axis': 'h', 'pos': 7}])   # live while dragging
        self.assertEqual(ed.doc.guides, [])
        QTest.mouseRelease(top, Qt.LeftButton, Qt.NoModifier, on(top, 5, 7))
        self.assertEqual(ed.doc.guides, [{'axis': 'h', 'pos': 7}])
        # left ruler: a vertical guide at column 10
        p = on(left, 0, 3)
        p.setX(8)
        QTest.mousePress(left, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(left, on(left, 10, 3))
        QTest.mouseRelease(left, Qt.LeftButton, Qt.NoModifier, on(left, 10, 3))
        self.assertEqual(ed.doc.guides[1], {'axis': 'v', 'pos': 10})
        ed.undo.undo()
        self.assertEqual(ed.doc.guides, [{'axis': 'h', 'pos': 7}])
        ed.undo.redo()
        # shape endpoints snap to a guide within one cell
        self.drag('line', (3, 3), (11, 5))
        self.assertEqual(self.ch(10, 5), '#')
        self.assertEqual(self.ch(11, 5), ' ')
        ed.undo.undo()
        self.drag('rect', (3, 3), (11, 8))               # row 8 snaps to the h guide at 7
        self.assertEqual((self.ch(10, 7), self.ch(10, 3)), ('#', '#'))
        ed.undo.undo()
        # grab the row-7 marker on the left ruler and drag it off the canvas: deleted
        p = on(left, 0, 7)
        p.setX(8)
        QTest.mousePress(left, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(left, on(left, 0, 40))
        QTest.mouseRelease(left, Qt.LeftButton, Qt.NoModifier, on(left, 0, 40))
        self.assertEqual(ed.doc.guides, [{'axis': 'v', 'pos': 10}])
        ed.undo.undo()
        self.assertEqual(len(ed.doc.guides), 2)
        # saved and reloaded
        path = os.path.join(tmp(), 'g.astudio')
        fileio.save_astudio(ed.doc, path)
        self.assertEqual(fileio.load_astudio(path).guides, ed.doc.guides)
        # a click on a ruler without moving into the canvas adds nothing
        n = len(ed.doc.guides)
        q = on(top, 5, 0)
        q.setY(8)
        QTest.mouseClick(top, Qt.LeftButton, Qt.NoModifier, q)
        self.assertEqual(len(ed.doc.guides), n)
        top.grab(), left.grab(), c.grab()                # painting with labels and markers does not raise
        self.w.by_name['Rulers'].setChecked(False)
        self.assertFalse(top.isVisible() or left.isVisible())
        self.w.by_name['Rulers'].setChecked(True)

    def test_navigator_zoom_fit_and_crosshair(self):
        ed, c = self.ed, self.c
        nav = self.w.docks['navigator'].widget()
        self.w.docks['navigator'].show()
        ed.resize(300, 100)
        c.set_zoom(2.0)
        nav.refresh()
        sa = c.scroll
        self.assertEqual(sa.horizontalScrollBar().value(), 0)
        t = nav.target()
        r = nav.view_rect()
        self.assertTrue(t.contains(r.center()) and r.width() < t.width())
        QTest.mouseClick(nav, Qt.LeftButton, Qt.NoModifier, QPoint(int(t.right() - 4), int(t.center().y())))
        self.assertGreater(sa.horizontalScrollBar().value(), sa.horizontalScrollBar().maximum() * 0.8)
        QTest.mousePress(nav, Qt.LeftButton, Qt.NoModifier, QPoint(int(t.left() + 4), int(t.center().y())))
        QTest.mouseMove(nav, QPoint(int(t.left() + 6), int(t.center().y())))
        QTest.mouseRelease(nav, Qt.LeftButton, Qt.NoModifier, QPoint(int(t.left() + 6), int(t.center().y())))
        self.assertLess(sa.horizontalScrollBar().value(), sa.horizontalScrollBar().maximum() * 0.2)
        nav.grab()
        self.w.by_name['Zoom to Fit'].trigger()
        vp = sa.viewport()
        self.assertTrue(c.width() <= vp.width() and c.height() <= vp.height())
        self.assertGreater(c.width(), vp.width() * 0.6)
        ed.resize(40, 10)
        self.w.by_name['Zoom to Fit'].trigger()
        self.assertTrue(c.width() <= vp.width() and c.height() <= vp.height())
        self.assertGreater(c.zoom, 1.0)
        # hover crosshair: the hovered row is tinted, other rows are not
        QTest.mouseMove(c, self.pt(5, 5))
        img = c.grab().toImage()
        a = img.pixelColor(30 * c.cw, 5 * c.chh + 2).lightness()
        b = img.pixelColor(30 * c.cw, 7 * c.chh + 2).lightness()
        self.assertGreater(a, b)


class TestB4(Base):
    def setUp(self):
        super().setUp()
        self.w.settings.remove('favChars')
        self.w.settings.remove('customPalette')

    def run_table(self, edit, name='Table…'):
        def run(d):
            edit(d)
            return 1
        with mock.patch.object(window.TableDialog, 'exec', run):
            self.w.by_name[name].trigger()

    def test_table_dialog(self):
        def edit(d):
            d.cells.item(0, 0).setText('Item')
            d.cells.item(0, 1).setText('Qty')
            d.rows.setValue(3)
            d.cells.setItem(2, 0, QTableWidgetItem('pear'))
            d.style.setCurrentText('double')
        self.run_table(edit)
        f = self.ed.floating
        self.assertEqual(f['label'], 'Table')
        rows = [''.join(c[0] for c in f['cells'][y * f['w']:(y + 1) * f['w']]) for y in range(f['h'])]
        self.assertEqual(rows[0], '╔══════╦═════╗')
        self.assertEqual(rows[2], '╠══════╬═════╣')
        self.assertIn('║ pear ║', rows[4])

    def test_paste_csv_table(self):
        window.QGuiApplication.clipboard().setText('a,b\n1,2\n')
        seen = []
        self.run_table(lambda d: seen.append(d.data()), 'Paste CSV/TSV as Table…')
        self.assertEqual(seen[0], [['a', 'b'], ['1', '2']])
        self.assertEqual(self.ed.floating['h'], 5)
        self.ed.floating = None
        window.QGuiApplication.clipboard().setText('')
        with mock.patch.object(window.QMessageBox, 'warning') as warn:
            self.w.by_name['Paste CSV/TSV as Table…'].trigger()
        warn.assert_called_once()

    def test_templates(self):
        names = ['banner-frame', 'eye-follows-cursor', 'flowchart', 'readme-header', 'ui-mockup']
        n0 = self.w.tabs.count()
        for i, name in enumerate(names):
            with mock.patch.object(window.QInputDialog, 'getItem', return_value=(name, True)):
                self.w.by_name['New from Template…'].trigger()
            self.assertEqual(self.w.tabs.count(), n0 + i + 1)
            self.assertIsNone(self.ed.s.path)
            self.assertTrue(any(c[0] != ' ' for c in self.ed.grid().cells), name)
        with mock.patch.object(window.QInputDialog, 'getItem', return_value=('../../etc/passwd', True)):
            self.w.by_name['New from Template…'].trigger()
        self.assertEqual(self.w.tabs.count(), n0 + len(names))
        for n in names:
            fileio.load_astudio(os.path.join(window.TEMPLATES, n + '.astudio'))

    def test_colorize_selection(self):
        ed = self.ed
        for x in range(4):
            self.put(x, 0, 'x')
        ed.set_selection((0, 0, 4, 1))
        with mock.patch.object(window.QInputDialog, 'getItem', return_value=('Rainbow horizontal', True)):
            self.w.by_name['Colorize Selection…'].trigger()
        fgs = [ed.grid().get(x, 0)[1] for x in range(4)]
        self.assertEqual(fgs[0], 0xff0000)
        self.assertEqual(len(set(fgs)), 4)
        self.assertEqual(ed.grid().get(5, 0)[1], None)
        ed.undo.undo()
        self.assertEqual(ed.grid().get(0, 0)[1], None)

    def test_char_search_and_favorites(self):
        p = self.w.docks['chars'].widget()
        self.assertIn('→', panels.search_chars('rightwards arrow'))
        self.assertIn('█', panels.search_chars('full block'))
        self.assertEqual(panels.search_chars('zzzzqq'), '')
        p.search.setText('heart')
        self.assertIn('♥', [p.list.item(i).text() for i in range(p.list.count())])
        p.search.setText('')
        p.toggle_favorite('♥')
        p.toggle_favorite('█')
        p.toggle_favorite('♥')
        p.cat.setCurrentText('Favorites')
        self.assertEqual([p.list.item(i).text() for i in range(p.list.count())], ['█'])
        class Menu:  # QMenu.exec cannot be patched on the C++ class, and a real one would block
            def __init__(self, parent): self.acts = []
            def addAction(self, t): self.acts.append(t); return t
            def exec(self, pos): return self.acts[0]
        with mock.patch.object(panels, 'QMenu', Menu):
            p.menu(p.list.visualItemRect(p.list.item(0)).center())
        self.assertEqual(p.list.count(), 0)

    def test_palettes(self):
        cp = self.w.docks['colors'].widget()
        for name, n in (('CGA 16', 16), ('Handheld Green 4', 4), ('Fantasy 16', 16), ('xterm 256', 256)):
            cp.pal.setCurrentText(name)
            self.assertEqual(len(cp.grid.colors), n)
        self.ed.set_colors(fg=0x123456)
        cp.add_fg()
        cp.add_fg()
        self.assertEqual((cp.pal.currentText(), cp.grid.colors), ('Custom', [0x123456]))
        d = tmp()
        path = os.path.join(d, 'p.gpl')
        with mock.patch.object(panels.QFileDialog, 'getSaveFileName', return_value=(path, '')):
            cp.save_gpl()
        with mock.patch.object(panels.QFileDialog, 'getOpenFileName', return_value=(path, '')):
            cp.load_gpl()
        self.assertEqual((cp.pal.currentText(), cp.grid.colors), ('Custom', [0x123456]))
        with open(path, 'wb') as f:
            f.write(b'GIMP Palette\nName: Mine\n1 2 3\n')
        with mock.patch.object(panels.QFileDialog, 'getOpenFileName', return_value=(path, '')):
            cp.load_gpl()
        self.assertEqual((cp.pal.currentText(), cp.grid.colors), ('Mine', [0x010203]))
        with open(path, 'wb') as f:
            f.write(b'garbage')
        with mock.patch.object(panels.QFileDialog, 'getOpenFileName', return_value=(path, '')), \
                mock.patch.object(panels.QMessageBox, 'warning') as warn:
            cp.load_gpl()
        warn.assert_called_once()
        self.assertEqual(cp.grid.colors, [0x010203])

    def test_replace_color(self):
        self.put(1, 1, 'a', fg=0xff0000)
        self.put(2, 1, 'b', fg=0x00ff00)
        self.ed.set_colors(fg=0xff0000, bg=0x0000ff)
        seen = []

        def run(d):
            seen.append((d.f[1].text(), d.r[1].text()))
            return 1
        with mock.patch.object(window.ReplaceDialog, 'exec', run):
            self.w.by_name['Replace Color…'].trigger()
        self.assertEqual(seen, [('#ff0000', '#0000ff')])
        self.assertEqual((self.ed.grid().get(1, 1)[1], self.ed.grid().get(2, 1)[1]), (0x0000ff, 0x00ff00))


class TestB5(Base):
    RULE = {'trigger': 'mouse_move', 'target': 'Background', 'action': 'look_at', 'params': {'radius': 2}}

    def panel(self):
        return self.w.docks['rules'].widget()

    def edit_with(self, method, rule=None):
        with mock.patch.object(panels.RuleDialog, 'exec', lambda s: 1), mock.patch.object(panels.RuleDialog, 'sync', lambda s: None), \
                mock.patch.object(panels.RuleDialog, 'rules', lambda s: [rule] if rule else None):
            getattr(self.panel(), method)()

    def test_rule_dialog_values(self):
        from ascii_studio.dialogs import RuleDialog
        d = RuleDialog(self.w, self.ed.doc)
        d.trigger.setCurrentIndex(d.trigger.findData('hover'))
        d.action.setCurrentIndex(d.action.findData('set_text'))
        d.w['x'].setValue(3)
        d.w['text'].setText('hi')
        d.w['tx'].setValue(2)
        r = d.rule()
        self.assertEqual(r, {'trigger': 'hover', 'target': 'Background', 'action': 'set_text',
                             'params': {'x': 3, 'y': 0, 'w': 4, 'h': 3, 'tx': 2, 'ty': 0, 'text': 'hi'}})
        self.assertFalse(d.rows['text'][1].isHidden())
        d.action.setCurrentIndex(d.action.findData('goto_frame'))
        self.assertTrue(d.rows['text'][1].isHidden())
        self.assertEqual(d.rule()['target'], '')                      # goto_frame has no layer
        d.w['frame'].setValue(1)
        self.assertEqual(d.rule()['params']['frame'], 0)              # shown 1-based, stored 0-based
        fileio.doc_from_dict(dict(fileio.doc_to_dict(self.ed.doc), rules=[r]))  # what the form makes always loads

    def drag(self, a, b):
        QTest.mousePress(self.c, Qt.LeftButton, Qt.NoModifier, QPoint(int((a[0] + .5) * self.c.cw), int((a[1] + .5) * self.c.chh)))
        QTest.mouseMove(self.c, QPoint(int((b[0] + .5) * self.c.cw), int((b[1] + .5) * self.c.chh)))
        QTest.mouseRelease(self.c, Qt.LeftButton, Qt.NoModifier, QPoint(int((b[0] + .5) * self.c.cw), int((b[1] + .5) * self.c.chh)))

    def hover_dialog(self, sel=None):
        from ascii_studio.dialogs import RuleDialog
        d = RuleDialog(self.w, self.ed.doc, None, sel)
        d.trigger.setCurrentIndex(d.trigger.findData('hover'))
        return d

    def test_hover_pair_and_visibility_warning(self):
        d = self.hover_dialog()
        d.show()
        d.action.setCurrentIndex(d.action.findData('show_layer'))
        self.assertTrue(d.pair_box.isChecked() and d.pair_box.isVisible())
        self.assertIn('already visible', d.warn.text())
        rs = d.rules()
        self.assertEqual([(r['trigger'], r['action']) for r in rs], [('hover', 'show_layer'), ('leave', 'hide_layer')])
        self.assertEqual(rs[0]['params'], rs[1]['params'])
        d.pair_box.setChecked(False)
        self.assertEqual(len(d.rules()), 1)
        d.action.setCurrentIndex(d.action.findData('hide_layer'))
        self.assertEqual(d.warn.text(), '')
        self.ed.doc.layers[0].visible = False
        d2 = self.hover_dialog()
        d2.action.setCurrentIndex(d2.action.findData('hide_layer'))
        self.assertIn('already hidden', d2.warn.text())
        d.action.setCurrentIndex(d.action.findData('toggle_layer'))
        self.assertTrue(d.pair_box.isHidden())
        d.close()
        self.ed.doc.layers[0].visible = True
        d3 = self.hover_dialog()
        d3.action.setCurrentIndex(d3.action.findData('hide_layer'))
        with mock.patch.object(panels.RuleDialog, 'exec', lambda s: 1), mock.patch.object(panels.RuleDialog, 'rules', lambda s, rs=d3.rules(): rs):
            self.panel().add()
        self.assertEqual([r['trigger'] for r in self.ed.doc.rules], ['hover', 'leave'])

    def ask_picking(self, keys, act, trigger='hover'):
        """Drive RulesPanel.ask with a fake exec: first call picks, second accepts. act runs while the canvas waits for the pick."""
        seen = []

        def fake_exec(d):
            seen.append(d)
            if len(seen) == 1:
                d.trigger.setCurrentIndex(d.trigger.findData(trigger))
                d.pick(keys)
                return d.result()
            d.accept()
            return 1
        QTimer.singleShot(50, lambda: act(seen[0]))
        with mock.patch.object(panels.RuleDialog, 'exec', fake_exec):
            return self.panel().ask(), seen[0]

    def test_pick_fills_region_without_undo(self):
        undo = self.ed.undo_group.activeStack().index()

        def act(d):
            self.assertEqual(self.c.rule_hl, [(0, 0, 4, 3)])  # outline stays while picking
            self.assertIsNotNone(self.c.pick)
            self.drag((5, 4), (2, 6))
        rs, d = self.ask_picking(['x', 'y', 'w', 'h'], act)
        self.assertEqual([d.w[k].value() for k in 'xywh'], [2, 4, 4, 3])
        self.assertEqual(rs[0]['params'], {'x': 2, 'y': 4, 'w': 4, 'h': 3, 'radius': 2})
        self.assertEqual(rs[0]['trigger'], 'hover')                   # other fields survive the round trip
        self.assertIsNone(self.c.pick)
        self.assertEqual(self.ed.undo_group.activeStack().index(), undo)
        rs, d = self.ask_picking(['tx', 'ty'], lambda d: self.drag((7, 8), (9, 9)))
        self.assertEqual((d.w['tx'].value(), d.w['ty'].value()), (9, 9))
        self.assertEqual(self.c.rule_hl, [])

    def test_pick_escape_cancels(self):
        def act(d):
            QTest.mousePress(self.c, Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
            QTest.keyClick(self.c, Qt.Key_Escape)
        rs, d = self.ask_picking(['x', 'y', 'w', 'h'], act)
        self.assertIsNone(self.c.pick)
        self.assertEqual(rs[0]['params'], {'x': 0, 'y': 0, 'w': 4, 'h': 3, 'radius': 2})
        d.close()

    def test_rule_prefill_and_hidden_fields(self):
        d = self.hover_dialog((3, 2, 5, 6))
        self.assertEqual([d.w[k].value() for k in 'xywh'], [3, 2, 5, 6])
        d.show()
        self.assertTrue(all(d.rows[k][1].isVisible() for k in 'xywh'))
        for t, hidden in (('timer', 'xywh'), ('key', 'xywh'), ('start', 'xywh')):
            d.trigger.setCurrentIndex(d.trigger.findData(t))
            self.assertTrue(all(d.rows[k][1].isHidden() for k in hidden), t)
        d.action.setCurrentIndex(d.action.findData('goto_frame'))
        self.assertTrue(d.rows['frame'][1].isVisible() and d.sections[2].isHidden() and d.target_row[1].isHidden())
        self.assertTrue(d.rows['radius'][1].isHidden())
        d.close()

    def test_rules_panel_ops_undo(self):
        ed, doc = self.ed, self.ed.doc
        self.assertEqual(self.panel().list.count(), 0)
        self.edit_with('add', dict(self.RULE))
        self.edit_with('add', {'trigger': 'key', 'target': 'Background', 'action': 'toggle_layer', 'params': {'key': 'x'}})
        self.assertEqual(self.panel().list.count(), 2)
        self.assertEqual(self.panel().list.item(0).text(), 'When the mouse moves, the layer Background looks at the cursor (up to 2 cells).')
        self.assertEqual(self.panel().list.item(1).text(), 'When you press "x", the layer Background appears or disappears.')
        self.panel().list.setCurrentRow(1)
        self.panel().move(-1)
        self.assertEqual([r['trigger'] for r in doc.rules], ['key', 'mouse_move'])
        self.panel().list.setCurrentRow(0)
        self.edit_with('edit', dict(self.RULE, params={'radius': 5}))
        self.assertEqual(doc.rules[0]['params'], {'radius': 5})
        self.panel().delete()
        self.assertEqual(len(doc.rules), 1)
        for _ in range(5):
            ed.undo.undo()
        self.assertEqual((doc.rules, self.panel().list.count()), ([], 0))
        ed.undo.redo()
        self.assertEqual(len(doc.rules), 1)
        ed.undo.redo()
        ed.undo.redo()
        self.assertEqual([r['trigger'] for r in doc.rules], ['key', 'mouse_move'])
        self.edit_with('add', None)                                   # cancelled dialog changes nothing
        self.assertEqual(len(doc.rules), 2)
        d = self.w.ed.doc
        p = os.path.join(tmp(), 'r.astudio')
        fileio.save_astudio(d, p)
        self.assertEqual(fileio.load_astudio(p).rules, d.rules)

    def move(self, cx, cy):
        QTest.mouseMove(self.c, QPoint(int((cx + .5) * self.c.cw), int((cy + .5) * self.c.chh)))
        QTest.qWait(5)

    def test_interactive_play(self):
        self.w.open_template('eye-follows-cursor')
        ed, c, w = self.ed, self.c, self.w
        doc, undo = ed.doc, ed.undo
        before = [[list(g.cells) for g in f.grids] for f in doc.frames]
        enabled = {a: a.isEnabled() for a in w.actions_}
        w.by_name['Interactive Play'].trigger()
        self.assertIsNotNone(c.rt)
        self.assertFalse(w.docks['layers'].widget().isEnabled())
        self.assertFalse(w.tabs.isEnabled())
        self.assertFalse(w.by_name['Save'].isEnabled())
        xs = []
        for cx in (0, 59):
            self.move(cx, 8)
            xs.append(min(i % doc.w for i, ch in enumerate(c.rt_grid.cells) if ch[2] == 0x0a0a16 and i % doc.w < doc.w // 2))
        self.assertEqual(xs[1] - xs[0], 4)                           # radius 2 on each side of the rest position
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, QPoint(5, 5))   # click rule toggles the speech bubble
        self.assertTrue(c.rt.vis[7])
        QTest.keyClick(c, Qt.Key_P)                                   # tool shortcut must not fire during play
        self.assertEqual(w.tools['pencil'].name, ed.tool.name)
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, QPoint(80, 80))
        self.assertFalse(undo.canUndo())
        self.assertEqual(before, [[list(g.cells) for g in f.grids] for f in doc.frames])
        self.assertFalse(doc.layers[7].visible)
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertIsNone(c.rt)
        self.assertFalse(c.rt_timer.isActive())
        self.assertTrue(w.docks['layers'].widget().isEnabled())
        self.assertEqual({a: a.isEnabled() for a in w.actions_}, enabled)
        w.by_name['Interactive Play'].trigger()                       # the same action toggles it off again
        w.by_name['Interactive Play'].trigger()
        self.assertIsNone(c.rt)
        self.assertTrue(undo.isClean() or not undo.canUndo())

    def test_interactive_exports(self):
        self.w.open_template('eye-follows-cursor')
        d = tmp()
        out = {k: self.w.export(k, os.path.join(d, n)) for k, n in (('i.html', 'e.html'), ('i.py', 'e.py'), ('i.cs', 'Program.cs'))}
        self.assertTrue(all(out.values()))
        with open(out['i.py']) as f:
            compile(f.read(), 'e.py', 'exec')
        self.assertTrue(os.access(out['i.py'], os.X_OK))
        with open(out['i.html']) as f:
            self.assertIn('look_at', f.read())
        with open(out['i.cs']) as f:
            self.assertIn('JsonNode.Parse', f.read())
        with mock.patch.object(window.QFileDialog, 'getSaveFileName', return_value=('', '')):
            self.assertIsNone(self.w.export('i.py'))                  # cancelled

    def test_template_and_start_card(self):
        n = self.w.tabs.count()
        self.w.show_start(True)
        btn = next(b for b in self.w.start.findChildren(QPushButton) if 'Interactive eye demo' in b.text())
        btn.click()
        self.assertEqual(self.w.tabs.count(), n + 1)
        self.assertEqual(len(self.ed.doc.rules), 4)
        self.assertEqual(self.w.stack.currentIndex(), 1)              # left the start screen
        self.assertEqual(self.panel().list.count(), 4)

    def test_navigator_follows_tabs(self):
        nav = self.w.docks['navigator'].widget()
        self.w.open_template('eye-follows-cursor')
        colors = lambda: len({nav.img.pixel(x, y) for x in range(0, nav.img.width(), 2) for y in range(0, nav.img.height(), 2)})
        self.assertGreater(colors(), 1)                               # no waiting: it must not lag behind the switch
        self.w.tabs.setCurrentIndex(0)
        self.assertEqual(colors(), 1)
        self.w.tabs.setCurrentIndex(1)
        self.assertGreater(colors(), 1)


class TestGuide(Base):
    @contextlib.contextmanager
    def open_guide(self, then):
        """Open the guide with exec() replaced by `then(dialog)`, which returns the exec result."""
        seen = []
        with mock.patch.object(window.GuideDialog, 'exec', lambda d: (seen.append(d), then(d))[1]):
            yield

    def test_every_action_is_described(self):
        names = {a.objectName() for a in self.w.actions_}
        self.assertEqual(names - set(guide.GUIDE), set(), 'add a line to ascii_studio/guide.py')
        self.assertEqual(set(guide.GUIDE) - names, set(), 'stale guide entry')
        for a in self.w.actions_:
            text = guide.GUIDE[a.objectName()][1]
            self.assertGreater(len(text), 15, a.objectName())
            self.assertEqual(a.statusTip(), text)
            self.assertIn(text, a.toolTip())
        self.assertTrue(all(d.toggleViewAction().statusTip() for d in self.w.docks.values()))

    def test_search_and_categories(self):
        dlg = window.GuideDialog(self.w, self.w.actions_)
        titles = lambda: [e['title'] for e in dlg.shown]
        self.assertGreater(len(titles()), 120)
        dlg.search.setText('flip')
        self.assertEqual(titles()[:2], ['Flip Horizontal', 'Flip Vertical'])      # title matches first, then description matches
        self.assertGreater(len(titles()), 2)
        self.assertEqual(dlg.title.text(), 'Flip Horizontal')
        self.assertIn('Ctrl+Shift+H', dlg.keys.text())
        dlg.search.setText('zzzz')
        self.assertEqual((titles(), dlg.title.text()), ([], 'No matches'))
        self.assertTrue(dlg.try_btn.isHidden())
        dlg.search.clear()
        dlg.cats.setCurrentRow([dlg.cats.item(i).text() for i in range(dlg.cats.count())].index('Concepts'))
        self.assertEqual(titles(), ['How rules work', 'Layers', 'Frames and tags', 'Exporting for websites'])
        self.assertTrue(dlg.try_btn.isHidden())                       # a topic has nothing to run

    def test_try_it_runs_the_action(self):
        n = len(self.ed.doc.layers)
        self.w.show_start(True)
        with self.open_guide(lambda d: (d.search.setText('add layer'), d.try_btn.click(), d.result())[2]):
            self.w.by_name['Feature Guide…'].trigger()
        self.assertEqual(len(self.ed.doc.layers), n + 1)
        self.assertNotEqual(self.w.stack.currentWidget(), self.w.start)   # it also left the start screen
        with self.open_guide(lambda d: 0):                         # closing without Try it does nothing
            self.w.by_name['Feature Guide…'].trigger()
        self.assertEqual(len(self.ed.doc.layers), n + 1)

    def test_palette_shows_descriptions(self):
        pal = CommandPalette(self.w, self.w.actions_)
        pal.filter('add layer')
        self.assertEqual(pal.tree.topLevelItem(0).data(0, Qt.UserRole + 1), guide.GUIDE['Add Layer'][1])
        pal.show()
        pal.tree.grab()                                                # the delegate paints without error

    def test_rules_help_start_button_and_rule_preview(self):
        got = []
        btn = next(b for b in self.w.docks['rules'].widget().findChildren(panels.QToolButton) if b.text() == '?')
        with self.open_guide(lambda d: (got.append(d.title.text()), 0)[1]):
            btn.click()
        self.assertEqual(got, ['How rules work'])
        self.assertIn('When something happens', self.w.docks['rules'].widget().findChildren(panels.QLabel)[0].text())
        got.clear()
        self.w.show_start(True)
        b = next(b for b in self.w.start.findChildren(QPushButton) if 'feature guide' in b.text())
        with self.open_guide(lambda d: (got.append(1), 0)[1]):
            b.click()
        self.assertEqual(got, [1])
        from ascii_studio.dialogs import RuleDialog
        d = RuleDialog(self.w, self.ed.doc)
        self.assertEqual(d.preview.text(), 'When the mouse moves, the layer Background looks at the cursor (up to 2 cells).')
        d.w['radius'].setValue(5)
        d.trigger.setCurrentIndex(d.trigger.findData('timer'))
        d.w['ms'].setValue(3500)
        d.action.setCurrentIndex(d.action.findData('toggle_layer'))
        self.assertEqual(d.preview.text(), 'Every 3.5 seconds, the layer Background appears or disappears.')

    def test_eye_plays_with_real_mouse_input(self):  # user report: the pupil did not move
        w, c = self.w, self.c
        self.assertTrue(w.open_template('eye-follows-cursor'))
        self.assertEqual(w.statusBar().currentMessage(), 'Press F5 to play')
        play = next(b for b in w.docks['rules'].widget().findChildren(panels.QToolButton) if 'Play Interactive' in b.text())
        play.click()
        self.assertIsNotNone(c.rt)
        at = lambda x, y: QTest.mouseMove(c, QPoint(int((x + .5) * c.cw), int((y + .5) * c.chh)))
        at(0, 8)
        left = c.rt.off[3]
        at(59, 8)
        self.assertNotEqual(c.rt.off[3], left)
        self.assertEqual(c.rt.off[3][0] - left[0], 4)
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertIsNone(c.rt)


if __name__ == '__main__':
    unittest.main()
