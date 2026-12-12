import json
import os
import re
import subprocess
import random
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from ascii_studio import animate, convert, draw, fileio, interact, interact_export, palettes, particles, stamps, table
from ascii_studio.model import EMPTY, Document, Frame, Grid, Layer, Tag, apply_diff, composite, diff, nearest, XTERM256


class TestModel(unittest.TestCase):
    def test_composite_rules(self):
        layers = [Layer('bottom'), Layer('mid'), Layer('top')]
        g0, g1, g2 = Grid(4, 1), Grid(4, 1), Grid(4, 1)
        g0.cells = [('a', 1, 10), ('b', 1, None), ('c', None, None), ('d', None, 7)]
        g1.cells = [(' ', None, None), ('X', 2, None), (' ', None, 20), EMPTY]
        g2.cells = [EMPTY, EMPTY, EMPTY, ('Z', 3, None)]
        out = composite(layers, Frame(100, [g0, g1, g2])).cells
        self.assertEqual(out[0], ('a', 1, 10))          # space on top is transparent
        self.assertEqual(out[1], ('X', 2, None))        # upper char wins
        self.assertEqual(out[2], (' ', None, 20))       # bg-only cell hides char below
        self.assertEqual(out[3], ('Z', 3, 7))           # bg comes from first cell with bg
        layers[1].visible = False
        self.assertEqual(composite(layers, Frame(100, [g0, g1, g2])).cells[1], ('b', 1, None))

    def test_diff_apply_undo(self):
        a = [EMPTY] * 5
        b = list(a)
        b[2] = ('x', 1, None)
        d = diff(a, b)
        self.assertEqual(d, [(2, EMPTY, ('x', 1, None))])
        c = list(a)
        apply_diff(c, d)
        self.assertEqual(c, b)
        apply_diff(c, d, undo=True)
        self.assertEqual(c, a)

    def test_resize_and_layers(self):
        doc = Document(4, 3)
        doc.frames[0].grids[0].set(0, 0, ('q', None, None))
        doc.add_layer('L2')
        doc.resize(6, 5, 1, 1)
        self.assertEqual(len(doc.frames[0].grids), 2)
        self.assertEqual(doc.frames[0].grids[0].get(1, 1)[0], 'q')

    def test_nearest(self):
        self.assertEqual(nearest(0xff0000, XTERM256[:16]), 9)
        self.assertEqual(XTERM256[nearest(0x5f87af, XTERM256)], 0x5f87af)


class TestDraw(unittest.TestCase):
    def test_line_endpoints(self):
        for a, b in [((0, 0), (10, 3)), ((7, 9), (1, 2)), ((3, 3), (3, 3)), ((0, 5), (0, 0))]:
            pts = draw.line(*a, *b)
            self.assertEqual(pts[0], a)
            self.assertEqual(pts[-1], b)
            self.assertEqual(len(pts), max(abs(a[0] - b[0]), abs(a[1] - b[1])) + 1)

    def _draw_box(self, g, x0, y0, x1, y1, style='single'):
        for (x, y), m in draw.path_masks(draw.rect_path(x0, y0, x1, y1), closed=True).items():
            g.set(x, y, (draw.join(g.get(x, y)[0], m, style), None, None))

    def test_box_autojoin(self):
        g = Grid(12, 8)
        self._draw_box(g, 0, 0, 4, 4)
        self.assertEqual(g.get(0, 0)[0], '┌')
        self.assertEqual(g.get(4, 4)[0], '┘')
        self._draw_box(g, 2, 2, 7, 6)
        self.assertEqual(g.get(4, 2)[0], '┼')
        g2 = Grid(12, 8)
        self._draw_box(g2, 0, 0, 4, 4)
        self._draw_box(g2, 4, 1, 8, 3)
        self.assertEqual(g2.get(4, 1)[0], '├')
        self.assertEqual(g2.get(4, 3)[0], '├')
        self.assertEqual(draw.join('─', draw.N | draw.S, 'double'), '╬')

    def test_ascii_box(self):
        self.assertEqual(draw.join('-', draw.N | draw.S, 'ascii'), '+')
        self.assertEqual(draw.box_char('ascii', draw.E | draw.W), '-')

    def test_flood_bounds(self):
        g = Grid(5, 5)
        for y in range(5):
            g.set(2, y, ('#', None, None))
        left = draw.flood(g, 0, 0)
        self.assertEqual(len(left), 10)
        self.assertTrue(all(i % 5 < 2 for i in left))
        self.assertEqual(len(draw.flood(g, 0, 0, contiguous=False)), 20)
        self.assertEqual(draw.flood(g, 9, 9), [])
        g.set(4, 4, (' ', 5, None))
        self.assertEqual(len(draw.flood(g, 0, 0, match='char', contiguous=False)), 20)
        self.assertEqual(len(draw.flood(g, 0, 0, match='color', contiguous=False)), 24)

    def test_mirror_maps(self):
        self.assertEqual(draw.mirror_char('/'), '\\')
        self.assertEqual(draw.mirror_char('┌'), '┐')
        self.assertEqual(draw.mirror_char('▀', horizontal=False), '▄')
        self.assertEqual(draw.mirror_char('┌', horizontal=False), '└')
        self.assertEqual(draw.mirror_char('⠁'), '⠈')
        self.assertEqual(draw.mirror_char('⠁', horizontal=False), '⡀')
        for m in (draw.MIRROR_H, draw.MIRROR_V):
            for a, b in m.items():
                self.assertEqual(m[b], a)
        cells = [('/', 1, None), ('a', None, None)]
        self.assertEqual(draw.flip_cells(cells, 2, 1), [('a', None, None), ('\\', 1, None)])

    def test_text_layout(self):
        rows = draw.layout_text('hello world foo', 9, align='left', border='single', padding=0)
        self.assertEqual(rows[0], '┌───────┐')
        self.assertEqual(rows[1], '│hello  │')
        self.assertEqual(rows[2], '│world  │')
        self.assertEqual(rows[3], '│foo    │')
        self.assertEqual(len(rows), 5)
        rows = draw.layout_text('ab', 6, height=5, align='right', valign='bottom')
        self.assertEqual(rows, ['      '] * 4 + ['    ab'])
        rows = draw.layout_text('x', 7, height=3, align='center', valign='middle', padding=1)
        self.assertEqual(rows[1], '   x   ')
        self.assertTrue(all(len(r) == 7 for r in rows))

    def test_shapes(self):
        self.assertEqual(len(draw.rect(0, 0, 3, 2)), 10)
        self.assertEqual(len(draw.rect(0, 0, 3, 2, fill=True)), 12)
        e = draw.ellipse(0, 0, 10, 6, fill=True)
        self.assertIn((5, 3), e)
        self.assertNotIn((0, 0), e)
        self.assertLess(len(draw.ellipse(0, 0, 10, 6)), len(e))
        pts = draw.elbow(0, 0, 3, 2)
        self.assertEqual(pts[0], (0, 0))
        self.assertEqual(pts[-1], (3, 2))
        con = draw.connector(0, 0, 3, 2)
        self.assertEqual(con[(3, 0)], '┐')
        self.assertEqual(con[(3, 2)], '▼')
        self.assertEqual(draw.shade_step(' '), '░')
        self.assertEqual(draw.shade_step('█'), '█')
        self.assertEqual(draw.shade_step('▒', up=False), '░')
        self.assertTrue(all(abs(x - 5) <= 3 for x, _ in draw.spray(5, 5, 3, 50, random.Random(1))))
        self.assertEqual(draw.auto_line_char(10, 0), '-')
        self.assertEqual(draw.auto_line_char(0, 5), '|')
        self.assertEqual(draw.auto_line_char(4, -2), '/')


class TestFileIO(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()

    def sample_doc(self):
        doc = Document(6, 3)
        g = doc.frames[0].grids[0]
        g.set(0, 0, ('A', 0xff0000, None))
        g.set(1, 0, ('█', None, 0x0000ff))
        g.set(2, 1, ('┼', 0x00ff00, 0x123456))
        doc.add_layer('Top')
        doc.frames[0].grids[1].set(5, 2, ('z', None, None))
        doc.frames.append(Frame(250, [g.copy(), Grid(6, 3)]))
        doc.layers[1].locked = True
        return doc

    def test_astudio_round_trip(self):
        doc = self.sample_doc()
        path = os.path.join(self.tmp, 'a.astudio')
        fileio.save_astudio(doc, path)
        doc2 = fileio.load_astudio(path)
        self.assertEqual((doc2.w, doc2.h), (6, 3))
        self.assertEqual([(l.name, l.visible, l.locked) for l in doc2.layers], [('Background', True, False), ('Top', True, True)])
        self.assertEqual([f.duration_ms for f in doc2.frames], [100, 250])
        for f1, f2 in zip(doc.frames, doc2.frames):
            for g1, g2 in zip(f1.grids, f2.grids):
                self.assertEqual(g1.cells, g2.cells)

    def write(self, name, data):
        path = os.path.join(self.tmp, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def test_bad_files_rejected(self):
        import gzip
        import json
        good = fileio.doc_to_dict(self.sample_doc())

        def variant(**patch):
            d = json.loads(json.dumps(good))
            for k, v in patch.items():
                d[k] = v
            return gzip.compress(json.dumps(d).encode())

        bad = {
            'notgzip': b'hello world',
            'notjson': gzip.compress(b'{nope'),
            'wrongformat': variant(format='other'),
            'version': variant(version=3),
            'toobig': variant(width=5000),
            'zero': variant(height=0),
            'strwidth': variant(width='6'),
            'nolayers': variant(layers=[]),
            'rowlen': variant(frames=[{'duration': 100, 'grids': [{'chars': ['abc'] * 3}, {'chars': ['      '] * 3}]}]),
            'gridcount': variant(frames=[{'duration': 100, 'grids': [{'chars': ['      '] * 3}]}]),
            'fglen': variant(frames=[{'duration': 100, 'grids': [{'chars': ['      '] * 3, 'fg': [1]}] * 2}]),
            'fgval': variant(frames=[{'duration': 100, 'grids': [{'chars': ['      '] * 3, 'fg': [-1] * 18}] * 2}]),
            'control': variant(frames=[{'duration': 100, 'grids': [{'chars': ['\x1b     '] * 3}] * 2}]),
            'duration': variant(frames=[{'duration': 0, 'grids': [{'chars': ['      '] * 3}] * 2}]),
            'list': gzip.compress(b'[1,2,3]'),
        }
        for name, data in bad.items():
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    fileio.load_astudio(self.write(name + '.astudio', data))
        with self.assertRaises(ValueError):
            fileio.import_txt(b'x' * 1001)
        with self.assertRaises(ValueError):
            fileio.import_ansi(b'\x1b[2000Cx')

    def test_txt_round_trip(self):
        g = fileio.import_txt('ab\tc\n  ┌┐\n'.encode())
        self.assertEqual((g.w, g.h), (9, 2))
        self.assertEqual(g.get(8, 0)[0], 'c')
        self.assertEqual(fileio.export_txt(g), 'ab      c\n  ┌┐\n')
        self.assertEqual(fileio.import_txt(b'\xdb \xb0').rows()[0], '█ ░')  # CP437 fallback

    def test_ansi_round_trip(self):
        doc = self.sample_doc()
        g = doc.frames[0].grids[0]
        for mode in ('truecolor', '256', '16'):
            out = fileio.import_ansi(fileio.export_ansi(g, mode).encode())
            self.assertEqual(out.rows()[0][:2], g.rows()[0][:2])
            self.assertEqual(out.get(2, 1)[0], '┼')
            if mode == 'truecolor':
                for y in range(g.h):
                    for x in range(g.w):
                        self.assertEqual(out.get(x, y) if x < out.w else EMPTY, g.get(x, y))
        out = fileio.import_ansi(fileio.export_ansi(g, '16').encode())
        self.assertEqual(out.get(0, 0), ('A', 0xff0000, None))
        out = fileio.import_ansi(b'\x1b[1;31mR\x1b[0m\x1b[3Cx\x1b[44m \x1b[38;5;196mq')
        self.assertEqual(out.get(0, 0), ('R', 0xff0000, None))
        self.assertEqual(out.get(4, 0)[0], 'x')
        self.assertEqual(out.get(5, 0), (' ', None, 0x0000ee))
        self.assertEqual(out.get(6, 0), ('q', 0xff0000, 0x0000ee))


SAMPLE_FLF = """flf2a$ 3 2 8 -1 1
A tiny test font written for this test.
$$@
$$@
$$@@
 # @
# #@
###@@
""" + "\n".join("x@\nx@\nx@@" for _ in range(34, 65)) + """
/\\@
|-|@
| |@@
"""


class TestConvert(unittest.TestCase):
    def test_gradient_ramp_order(self):
        from PIL import Image
        img = Image.new('RGB', (100, 20))
        img.putdata([(x * 255 // 99,) * 3 for y in range(20) for x in range(100)])
        ramp = convert.RAMPS['Standard']
        g = convert.image_to_grid(img, width=40, ramp=ramp)
        self.assertEqual(g.w, 40)
        self.assertEqual(g.h, round(40 * 20 / 100 / 2))
        idx = [ramp.index(c[0]) for c in g.cells[:40]]
        self.assertEqual(idx, sorted(idx))
        self.assertEqual(idx[0], 0)
        self.assertEqual(idx[-1], len(ramp) - 1)
        inv = convert.image_to_grid(img, width=40, ramp=ramp, invert=True)
        self.assertEqual(inv.cells[0][0], '@')
        dith = convert.image_to_grid(img, width=40, ramp=ramp, dither=True)
        self.assertEqual(len(dith.cells), 40 * g.h)
        for mode in convert.MODES:
            self.assertEqual(convert.image_to_grid(img, width=40, mode=mode).w, 40)

    def test_braille_bits(self):
        from PIL import Image
        img = Image.new('L', (2, 4), 0)
        img.putpixel((0, 0), 255)   # dot 1
        img.putpixel((1, 3), 255)   # dot 8
        g = convert.image_to_grid(img, width=1, mode='braille', color=False)
        self.assertEqual((g.w, g.h), (1, 1))
        self.assertEqual(g.cells[0][0], chr(0x2800 + 0x01 + 0x80))
        img = Image.new('L', (2, 4), 255)
        self.assertEqual(convert.image_to_grid(img, width=1, mode='braille').cells[0][0], '⣿')

    def test_halfblock_and_gif(self):
        from PIL import Image
        import io
        img = Image.new('RGB', (2, 2))
        img.putdata([(255, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 255)])
        g = convert.image_to_grid(img, width=2, mode='halfblock')
        self.assertEqual(g.cells[0], ('▀', 0xff0000, 0x0000ff))
        frames = [Image.new('RGB', (8, 8), (v, v, v)) for v in (0, 128, 255)]
        buf = io.BytesIO()
        frames[0].save(buf, 'GIF', save_all=True, append_images=frames[1:], duration=[50, 70, 90], loop=0)
        buf.seek(0)
        out = convert.gif_to_frames(Image.open(buf), width=8)
        self.assertEqual(len(out), 3)
        self.assertEqual([d for d, _ in out], [50, 70, 90])

    def test_banner(self):
        rows = convert.render_banner('HI', 'solid')
        self.assertEqual(len(rows), 7)
        self.assertEqual(len(rows[0]), 11)
        self.assertEqual(rows[0][0], '█')
        self.assertEqual(len(convert.render_banner('HI', 'double')[0]), 22)
        self.assertEqual(len(convert.render_banner('A\nB', 'hash')), 15)
        self.assertEqual(len(convert.render_banner('HI', 'half-block')), 4)
        self.assertEqual(len(convert.render_banner('HI', 'braille')), 2)
        self.assertEqual(len(convert.render_banner('HI', 'outline')), 14)
        self.assertEqual(len(convert.render_banner('HI', 'shadow')[0]), 12)
        for style in convert.STYLES:
            self.assertTrue(convert.render_banner('Az09!?', style))
        self.assertEqual(set(len(g) for g in convert.FONT.values()), {7})
        self.assertEqual(set(len(r) for g in convert.FONT.values() for r in g), {5})

    def test_flf(self):
        font = convert.parse_flf(SAMPLE_FLF)
        self.assertEqual(font['height'], 3)
        self.assertEqual(font['chars']['!'], [' # ', '# #', '###'])
        self.assertEqual(font['chars'][' '], ['  '] * 3)
        self.assertEqual(font['chars']['A'], ['/\\ ', '|-|', '| |'])
        self.assertEqual(convert.render_figlet(font, '!A'), [' # /\\ ', '# #|-|', '###| |'])
        for bad in ('', 'hello', 'flf2a$ x 2 8 -1 1', 'flf2a$ 500 2 8 -1 0\n'):
            with self.assertRaises(ValueError):
                convert.parse_flf(bad)
        with self.assertRaises(ValueError):
            convert.load_image(os.path.join(os.path.dirname(__file__), 'test_core.py'))


class TestParticles(unittest.TestCase):
    def test_determinism_by_seed(self):
        def run(seed):
            ems = [particles.preset(n, 80, 25) for n in particles.PRESETS]
            return particles.bake(ems, 15, 80, 25, seed=seed)
        a, b, c = run(7), run(7), run(8)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertTrue(any(a))

    def test_bake_frame_count_and_bounds(self):
        e = particles.Emitter(x=5, y=5, rate=50, speed=30, spread=360)
        frames = particles.bake([e], 12, 10, 10)
        self.assertEqual(len(frames), 12)
        for f in frames:
            for (x, y), (ch, fg, bg) in f.items():
                self.assertTrue(0 <= x < 10 and 0 <= y < 10)
                self.assertIn(ch, e.chars)

    def test_burst_and_duration(self):
        e = particles.Emitter(rate=0, burst=30, life=10, speed=0)
        s = particles.System([e], 1)
        s.step()
        self.assertEqual(len(s.parts), 30)
        s.step()
        self.assertEqual(len(s.parts), 30)
        e2 = particles.Emitter(rate=12, duration=0.5, life=0.1)
        s2 = particles.System([e2], 1, fps=12)
        for _ in range(30):
            s2.step()
        self.assertEqual(len(s2.parts), 0)

    def test_gravity_pulls_down(self):
        e = particles.Emitter(x=10, y=10, burst=1, rate=0, life=5, speed=0, gravity=10)
        s = particles.System([e], 1)
        for _ in range(10):
            s.step()
        self.assertGreater(s.parts[0][1], 10.5)


class TestFormatV2(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.tmp, True)

    def doc(self):
        doc = Document(8, 4)
        doc.frames.append(Frame(80, [Grid(8, 4)]))
        doc.tags = [Tag('walk', 0, 1, 'pingpong'), Tag('idle', 1, 1)]
        doc.guides = [{'axis': 'h', 'pos': 2}, {'axis': 'v', 'pos': 5}]
        doc.emitters = [particles.preset(n, 8, 4) for n in particles.PRESETS]
        return doc

    def save_load(self, doc):
        path = os.path.join(self.tmp, 'a.astudio')
        fileio.save_astudio(doc, path)
        return fileio.load_astudio(path)

    def test_round_trip_and_writer_version(self):
        doc = self.doc()
        self.assertEqual(fileio.doc_to_dict(doc)['version'], 2)
        d2 = self.save_load(doc)
        self.assertEqual((d2.tags, d2.guides, d2.emitters), (doc.tags, doc.guides, doc.emitters))

    def test_v1_still_loads_and_ignores_v2_keys(self):
        d = fileio.doc_to_dict(self.doc())
        d['version'] = 1
        doc = fileio.doc_from_dict(d)
        self.assertEqual((doc.tags, doc.guides, doc.emitters), ([], [], []))
        d = fileio.doc_to_dict(Document(3, 2))
        for k in ('tags', 'guides', 'emitters'):
            del d[k]
        d['version'] = 2
        self.assertEqual(fileio.doc_from_dict(d).tags, [])  # every v2 key is optional

    def test_objects_validated_and_dropped(self):
        d = fileio.doc_to_dict(Document(3, 2))
        d['frames'][0]['grids'][0]['objects'] = [{'kind': 'box'}]
        fileio.doc_from_dict(d)
        for bad in ('x', [1], [{}] * 10001):
            d['frames'][0]['grids'][0]['objects'] = bad
            with self.assertRaises(ValueError):
                fileio.doc_from_dict(d)

    def test_bad_v2_fields_rejected(self):
        import copy
        good = fileio.doc_to_dict(self.doc())
        nan, inf = float('nan'), float('inf')
        bad = {
            'tags': 'x', 'tag item': [5], 'tag name': [{'name': '', 'start': 0, 'end': 0}],
            'tag name long': [{'name': 'x' * 101, 'start': 0, 'end': 0}], 'tag name ctrl': [{'name': 'a\x1b', 'start': 0, 'end': 0}],
            'tag missing': [{'name': 'a', 'start': 0}], 'tag order': [{'name': 'a', 'start': 1, 'end': 0}],
            'tag range': [{'name': 'a', 'start': 0, 'end': 2}], 'tag neg': [{'name': 'a', 'start': -1, 'end': 0}],
            'tag float': [{'name': 'a', 'start': 0.5, 'end': 1}], 'tag bool': [{'name': 'a', 'start': True, 'end': 1}],
            'tag mode': [{'name': 'a', 'start': 0, 'end': 1, 'mode': 'bounce'}],
            'tag cap': [{'name': 'a', 'start': 0, 'end': 0}] * 257,
            'guides': {}, 'guide axis': [{'axis': 'z', 'pos': 1}], 'guide pos': [{'axis': 'h', 'pos': 10 ** 9}],
            'guide missing': [{'axis': 'h'}], 'guide cap': [{'axis': 'h', 'pos': 1}] * 1001,
            'emitters': None, 'emitter item': ['x'], 'emitter cap': [{}] * 65,
            'emitter shape': [{'shape': 'cone'}], 'emitter x': [{'x': 10 ** 9}], 'emitter x float': [{'x': 1.5}],
            'emitter nan': [{'rate': nan}], 'emitter inf': [{'speed': inf}], 'emitter rate': [{'rate': 10 ** 6}],
            'emitter color': [{'color_start': -1}], 'emitter color big': [{'color_end': 0x1000000}],
            'emitter chars': [{'chars': 'x' * 65}], 'emitter ctrl': [{'chars': '\x00'}], 'emitter str': [{'name': 5}],
            'emitter bool': [{'burst': True}], 'emitter burst': [{'burst': 10 ** 9}], 'emitter mode': [{'char_mode': 'x'}],
        }
        for name, v in bad.items():
            d = copy.deepcopy(good)
            d['tags' if name.startswith('tag') else 'guides' if name.startswith('guide') else 'emitters'] = v
            with self.subTest(name), self.assertRaises(ValueError):
                fileio.doc_from_dict(d)

    def test_random_v2_damage_only_raises_value_error(self):
        import copy
        rng = random.Random(7)
        good = fileio.doc_to_dict(self.doc())
        junk = [None, -1, 10 ** 12, 'zz', [], {}, 1.5, True, [1, 2], 'x' * 500, float('nan')]
        for _ in range(400):
            d = copy.deepcopy(good)
            node = d[rng.choice(['tags', 'guides', 'emitters'])]
            while isinstance(node, (dict, list)) and node:
                k = rng.choice(list(node) if isinstance(node, dict) else range(len(node)))
                if isinstance(node[k], (dict, list)) and rng.random() < 0.6:
                    node = node[k]
                else:
                    node[k] = rng.choice(junk)
                    break
            try:
                fileio.doc_from_dict(d)
            except ValueError:
                pass


class TestAnimate(unittest.TestCase):
    def grid(self):
        g = Grid(6, 2)
        for x, ch in enumerate('ab c'):
            g.set(x, 0, (ch, 0xff0000 if ch == 'a' else None, None))
        g.set(1, 1, ('d', None, None))
        return g

    def test_move(self):
        out = animate.tween(self.grid(), 'move', 3, dx=2, dy=1)
        self.assertEqual([g.rows() for g in out], [self.grid().rows(), [' ab c ', '  d   '], ['      ', '  ab c']])
        self.assertEqual(out[2].rows()[0], '      ')  # last frame is dx,dy: row 0 moved down out of view
        self.assertEqual(out[2].rows()[1][2:4], 'ab')

    def test_slide_in_and_out(self):
        g = self.grid()
        s_in = animate.tween(g, 'slide in', 4, edge='left')
        self.assertEqual(s_in[-1].cells, g.cells)
        self.assertTrue(all(c[0] == ' ' for c in s_in[0].cells))
        s_out = animate.tween(g, 'slide out', 4, edge='bottom')
        self.assertEqual(s_out[0].cells, g.cells)
        self.assertTrue(all(c[0] == ' ' for c in s_out[-1].cells))
        for edge in animate.EDGES:
            self.assertEqual(len(animate.tween(g, 'slide in', 5, edge=edge)), 5)
        with self.assertRaises(ValueError):
            animate.tween(g, 'slide in', 3, edge='up')

    def test_fade(self):
        g = self.grid()
        out = animate.tween(g, 'fade', 3, ink=0xffffff, paper=0x000000)
        self.assertEqual(out[0].cells, [(c[0], 0xffffff if c[0] != ' ' and c[1] is None else c[1], c[2]) if c[0] != ' ' else c for c in g.cells])
        self.assertEqual(out[1].get(0, 0)[1], 0x800000)  # red halfway to black
        self.assertTrue(all(c == (' ', None, None) for c in out[2].cells))

    def test_typewriter_reading_order(self):
        out = animate.tween(self.grid(), 'typewriter', 5)  # 4 non-space cells: a b c d
        self.assertEqual([''.join(g.rows()).replace(' ', '') for g in out], ['', 'a', 'ab', 'abc', 'abcd'])

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            animate.tween(self.grid(), 'spin', 3)
        with self.assertRaises(ValueError):
            animate.tween(self.grid(), 'move', 0)

    def test_sequence_and_ranges(self):
        self.assertEqual(animate.sequence(2, 5), [2, 3, 4, 5])
        self.assertEqual(animate.sequence(2, 5, True), [2, 3, 4, 5, 4, 3])
        self.assertEqual(animate.sequence(3, 3, True), [3])
        self.assertEqual(animate.sequence(0, 1, True), [0, 1])
        doc = Document(3, 2)
        doc.frames += [Frame(100, [Grid(3, 2)]) for _ in range(3)]
        doc.tags = [Tag('a', 1, 2, 'pingpong')]
        self.assertEqual(animate.tag_sequence(doc, 'a'), [1, 2])
        self.assertEqual(animate.tag_sequence(doc, None, True), [0, 1, 2, 3, 2, 1])
        self.assertEqual(animate.tag_sequence(doc, 'gone'), [0, 1, 2, 3])
        self.assertEqual(len(animate.frames_in(doc, (1, 2))), 2)
        for bad in ((2, 1), (-1, 2), (0, 9), ('a', 1)):
            with self.assertRaises(ValueError):
                animate.frames_in(doc, bad)


class TestExports(unittest.TestCase):
    def test_html_and_players(self):
        import tempfile
        doc = Document(4, 2)
        doc.frames[0].grids[0].set(0, 0, ('<', 0xff0000, None))
        doc.frames.append(Frame(200, [Grid(4, 2)]))
        doc.frames[1].grids[0].set(1, 1, ('&', None, 0x00ff00))
        h = fileio.export_html(composite(doc.layers, doc.frames[0]))
        self.assertIn('<span style="color:#ff0000">&lt;</span>', h)
        p = fileio.export_html_player(doc)
        self.assertIn('background:#00ff00', p)
        self.assertNotIn('</span>', p.split('<script>')[1])  # escaped inside the script
        py = fileio.export_player_py(doc)
        import ast
        import json
        tree = ast.parse(py)
        call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, 'attr', '') == 'loads')
        frames = json.loads(ast.literal_eval(call.args[0]))
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[1][0], 200)
        d = tempfile.mkdtemp()
        paths = fileio.export_frames_txt(doc, d, 'x')
        self.assertEqual([os.path.basename(x) for x in paths], ['x_0001.txt', 'x_0002.txt'])
        with open(paths[1], encoding='utf-8') as f:
            self.assertEqual(f.read(), '\n &\n')


class TestDrawB3(unittest.TestCase):
    def test_rotate_char_map(self):
        for a, b in (('─', '│'), ('-', '|'), ('/', '\\'), ('═', '║'), ('▀', '▐'), ('▐', '▄'), ('┌', '┐'), ('┐', '┘'), ('├', '┬'), ('┴', '├')):
            self.assertEqual(draw.rotate_char(a, True), b)
            self.assertEqual(draw.rotate_char(b, False), a)
        for c in draw.ROT_CW:  # four turns come back
            x = c
            for _ in range(4):
                x = draw.rotate_char(x)
            self.assertEqual(x, c)
        self.assertEqual(draw.rotate_char('x'), 'x')

    def test_rotate_cells(self):
        cells = [(c, None, None) for c in 'abcdef']  # 3 wide, 2 high
        w, h, out = draw.rotate_cells(cells, 3, 2, True)
        self.assertEqual((w, h, ''.join(c[0] for c in out)), (2, 3, 'daebfc'))
        w, h, out = draw.rotate_cells(cells, 3, 2, False)
        self.assertEqual(''.join(c[0] for c in out), 'cfbead')
        w, h, back = draw.rotate_cells(draw.rotate_cells(cells, 3, 2)[2], 2, 3, False)
        self.assertEqual(back, cells)

    def test_scale_cells(self):
        cells = [(c, None, None) for c in 'abcd']
        w, h, out = draw.scale_cells(cells, 2, 2, 200)
        self.assertEqual((w, h, ''.join(c[0] for c in out)), (4, 4, 'aabbaabbccddccdd'))
        w, h, out = draw.scale_cells(cells, 2, 2, 50)
        self.assertEqual((w, h, out[0][0]), (1, 1, 'a'))

    def test_dither_and_gradient(self):
        self.assertTrue(all(draw.dither_level(0, x, y, 2) == 0 and draw.dither_level(1, x, y, 2) == 1 for x in range(4) for y in range(4)))
        half = sum(draw.dither_level(0.5, x, y, 2) for x in range(4) for y in range(4))
        self.assertEqual(half, 8)  # 4x4 Bayer: 50% covers exactly half
        self.assertEqual(draw.dither_level(0.5, 0, 0, 5), 2)  # ramp middle level
        self.assertEqual(draw.gradient_t((0, 0), (0, 0), (10, 0)), 0)
        self.assertEqual(draw.gradient_t((5, 3), (0, 0), (10, 0)), 0.5)
        self.assertEqual(draw.gradient_t((99, 0), (0, 0), (10, 0)), 1)
        self.assertEqual(draw.gradient_t((1, 1), (2, 2), (2, 2)), 0)

    def test_replace_cells(self):
        cells = [('a', 1, None), ('a', 2, None), ('b', 1, 5)]
        self.assertEqual(draw.replace_cells(cells, ('a', 1, ...), ('z', ..., 9)), [('z', 1, 9), ('a', 2, None), ('b', 1, 5)])
        self.assertEqual(draw.replace_cells(cells, (..., ..., None), (..., None, ...))[:2], [('a', None, None)] * 2)
        self.assertEqual(draw.replace_cells(cells, ('q', ..., ...), ('z', ..., ...)), cells)


class TestStamps(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {'XDG_DATA_HOME': self.dir})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_builtins_load(self):
        names = [s['name'] for s in stamps.all_stamps() if not s['user']]
        self.assertGreaterEqual(len(names), 8)
        for n in ('Window', 'Button', 'Checkbox', 'Progress Bar', 'Table', 'Arrows', 'Tree', 'Heart'):
            self.assertIn(n, names)

    def test_user_stamp_roundtrip(self):
        cells = [('a', 0xff0000, None), EMPTY, ('b', None, 0x00ff00), ('c', 1, 2)]
        path = stamps.save_user('my/stamp!', 2, 2, cells)
        self.assertEqual(os.path.basename(path), 'mystamp.json')
        got = [s for s in stamps.all_stamps() if s['user']]
        self.assertEqual((got[0]['name'], got[0]['w'], got[0]['h'], got[0]['cells']), ('mystamp', 2, 2, cells))
        with self.assertRaises(ValueError):
            stamps.save_user('!!!', 1, 1, [EMPTY])
        with self.assertRaises(ValueError):
            stamps.save_user('big', 201, 1, [EMPTY] * 201)

    def test_untrusted_files(self):
        d = stamps.user_dir()
        os.makedirs(d)

        def write(name, data):
            with open(os.path.join(d, name), 'wb') as f:
                f.write(data)
            return os.path.join(d, name)
        ok = {'format': stamps.FORMAT, 'width': 1, 'height': 1, 'grid': {'chars': ['x']}}
        bad = [b'', b'[', b'[' * 100000, b'null', b'{"format": "no"}', b'\xff\xfe',
               json.dumps(dict(ok, width=0)).encode(), json.dumps(dict(ok, width=10 ** 9)).encode(),
               json.dumps(dict(ok, width=True)).encode(), json.dumps(dict(ok, grid={'chars': ['\x1b']})).encode(),
               json.dumps(dict(ok, grid={'chars': ['xx']})).encode(), json.dumps(dict(ok, grid={'chars': ['x'], 'fg': [-1]})).encode(),
               b' ' * (stamps.MAX_FILE + 1)]
        for i, data in enumerate(bad):
            with self.assertRaises((ValueError, OSError), msg=data[:30]):
                stamps.load_json(write(f'b{i}.json', data))
        write('good.json', json.dumps(ok).encode())
        self.assertEqual([s['name'] for s in stamps.all_stamps() if s['user']], ['good'])  # bad ones are skipped
        # text stamps: control chars cleaned, size capped
        self.assertEqual(stamps.load_txt(write('t.txt', b'a\x1bb\n  c\n\n'))[:2], (3, 2))
        self.assertEqual(stamps.load_txt(write('t.txt', b'a\x1bb'))[2][1], (' ', None, None))
        for data in (b'', b'x' * 201, b'x\n' * 201):
            with self.assertRaises(ValueError):
                stamps.load_txt(write('t.txt', data))
        rng = random.Random(1)
        for _ in range(200):  # fuzz: only ValueError/OSError may escape
            data = bytes(rng.randrange(256) for _ in range(rng.randrange(80)))
            try:
                stamps.load_json(write('z.json', data))
            except (ValueError, OSError):
                pass


class TestB4Core(unittest.TestCase):
    def test_table_junctions(self):
        t = table.build([['a', 'bb'], ['c', 'd']], 'single', True)
        self.assertEqual(t, ['┌───┬────┐', '│ a │ bb │', '├───┼────┤', '│ c │ d  │', '└───┴────┘'])
        self.assertEqual(table.build([['a', 'b']], 'ascii', False), ['+---+---+', '| a | b |', '+---+---+'])
        self.assertEqual(table.build([['a'], ['b']], 'double', True)[2], '╠═══╣')
        self.assertEqual(table.build([['abcdef', 'x']], 'single', False, [3, 3])[1], '│ abc │ x   │')
        self.assertEqual({len(r) for r in table.build([['a'], ['b', 'c', 'd']], 'rounded')}, {13})

    def test_table_limits_and_csv(self):
        self.assertEqual(table.parse_csv('a,b\n"x,y",2'), [['a', 'b'], ['x,y', '2']])
        self.assertEqual(table.parse_csv('a\tb\n1\t2'), [['a', 'b'], ['1', '2']])
        big = table.parse_csv('\n'.join(','.join('v' * 45 for _ in range(60)) for _ in range(250)))
        self.assertEqual((len(big), len(big[0]), len(big[0][0])), (table.MAX_ROWS, table.MAX_COLS, table.MAX_CELL))
        for bad in ('', '\n\n'):
            with self.assertRaises(ValueError):
                table.parse_csv(bad)
        with self.assertRaises(ValueError):
            table.build([['x'] * 51])

    def test_colorize(self):
        cells = [('a', None, None), (' ', None, None), ('b', None, 5), ('c', None, None)]
        out = draw.colorize_cells(cells, 4, 1, 'Rainbow horizontal')
        self.assertEqual(out[1], cells[1])
        self.assertEqual((out[0][1], out[2][2]), (0xff0000, 5))
        self.assertNotEqual(out[0][1], out[3][1])
        g = draw.colorize_cells(cells, 2, 2, 'Gradient vertical', 0xff0000, 0x0000ff)
        self.assertEqual((g[0][1], g[2][1], g[3][1]), (0xff0000, 0x0000ff, 0x0000ff))
        with self.assertRaises(ValueError):
            draw.colorize_cells(cells, 4, 1, 'nope')

    def test_gpl(self):
        name, cols = palettes.parse_gpl(b'GIMP Palette\nName: Test\nColumns: 4\n# c\n  0   0   0 Black\n255 128   1\n')
        self.assertEqual((name, cols), ('Test', [0, 0xff8001]))
        self.assertEqual(palettes.parse_gpl(palettes.to_gpl('x', palettes.PRESETS['Fantasy 16']))[1], palettes.PRESETS['Fantasy 16'])
        bad = [b'', b'nope', b'GIMP Palette\n', b'GIMP Palette\n256 0 0\n', b'GIMP Palette\n-1 0 0\n', b'GIMP Palette\n1 2\n',
               b'GIMP Palette\n1 2 x\n', b'GIMP Palette\n\xff\xfe\n', b'GIMP Palette\n' + b'1 1 1\n' * 1025,
               b'GIMP Palette\n#' + b'x' * 70000, b'GIMP Palette\n1.5 0 0\n']
        for b in bad:
            with self.assertRaises(ValueError, msg=b[:30]):
                palettes.parse_gpl(b)
        self.assertEqual(len(palettes.parse_gpl(b'GIMP Palette\n' + b'1 1 1\n' * 1024)[1]), 1024)
        for n, p in palettes.PRESETS.items():
            self.assertTrue(p and all(0 <= c <= 0xffffff for c in p), n)
        rng = random.Random(7)
        valid = palettes.to_gpl('f', [1, 2, 3])
        for _ in range(300):  # fuzz: only ValueError may escape
            b = bytearray(valid)
            for _ in range(rng.randrange(1, 6)):
                b[rng.randrange(len(b))] = rng.randrange(256)
            if rng.random() < .3:
                b = b[:rng.randrange(len(b))]
            try:
                palettes.parse_gpl(bytes(b))
            except ValueError:
                pass


def rule(trigger, action, target='', **params):
    return {'trigger': trigger, 'target': target, 'action': action, 'params': params}


def mk(rules=(), names=('Back', 'Pupil'), frames=1, w=20, h=11):
    d = Document(w, h)
    d.layers = [Layer(n) for n in names]
    d.frames = [Frame(100, [Grid(w, h) for _ in names]) for _ in range(frames)]
    d.rules = list(rules)
    return d


def at(grid, x, y):
    return grid.get(x, y)[0]


class TestInteract(unittest.TestCase):
    def pupil_doc(self, *rules):
        d = mk(rules)
        d.frames[0].grids[1].set(10, 5, ('@', 7, None))
        return d

    def test_look_at_offset_clamped(self):
        rt = interact.Runtime(self.pupil_doc(rule('mouse_move', 'look_at', 'Pupil', radius=2)))
        self.assertEqual(at(rt.grid(), 10, 5), '@')                  # untouched until the mouse moves
        self.assertEqual(at(rt.event('move', x=20, y=5), 12, 5), '@')  # far right: clamped to radius 2
        self.assertEqual(at(rt.event('move', x=11, y=5), 11, 5), '@')  # near: follows exactly
        self.assertEqual(at(rt.event('move', x=10, y=0), 10, 3), '@')  # up
        self.assertEqual(at(rt.event('move', x=30, y=15), 12, 6), '@')  # diagonal: 2 cells along the vector (1.8, 0.9), rounded
        self.assertEqual(at(rt.event('move', x=-50, y=5), 8, 5), '@')

    def test_look_at_tag_directions(self):
        d = mk([rule('mouse_move', 'look_at', 'Pupil', radius=2, tag='look')], frames=9)
        for k, f in enumerate(d.frames):
            f.grids[1].set(10, 5, (str(k), None, None))
        d.tags = [Tag('look', 0, 8)]
        rt = interact.Runtime(d)
        # center, then E SE S SW W NW N NE clockwise on screen
        for (x, y), want in {(11, 5): '0', (20, 5): '1', (20, 15): '2', (10, 15): '3', (0, 15): '4', (0, 5): '5',
                             (0, -5): '6', (10, -5): '7', (20, -5): '8'}.items():
            self.assertEqual(at(rt.event('move', x=x, y=y), 10, 5), want, (x, y))
        d.tags = [Tag('look', 0, 2)]  # fewer frames than directions: clamped, never out of range
        self.assertEqual(at(interact.Runtime(d).event('move', x=0, y=5), 10, 5), '2')

    def test_follow_lag(self):
        def x_after(lag, moves):
            rt = interact.Runtime(self.pupil_doc(rule('mouse_move', 'follow', 'Pupil', lag=lag)))
            for _ in range(moves):
                g = rt.event('move', x=18, y=5)
            return next(x for x in range(20) if at(g, x, 5) == '@')
        self.assertEqual(x_after(0, 1), 18)    # no lag: lands on the cursor
        self.assertEqual(x_after(0.5, 1), 14)
        self.assertEqual(x_after(0.5, 2), 16)  # eases in: offset 4, then 6
        self.assertEqual(x_after(1, 3), 10)    # full lag: never moves

    def test_leave_trigger(self):
        d = mk([rule('hover', 'show_layer', 'Pupil', x=2, y=2, w=3, h=3), rule('leave', 'hide_layer', 'Pupil', x=2, y=2, w=3, h=3),
                rule('leave', 'toggle_layer', 'Back', x=10, y=0, w=2, h=2)])
        d.layers[1].visible = False
        rt = interact.Runtime(d)
        on = lambda: tuple(rt.vis)
        rt.event('move', x=0, y=0)
        self.assertEqual(on(), (True, False))           # never inside: leave does not fire
        rt.event('move', x=3, y=3)
        self.assertEqual(on(), (True, True))
        rt.event('move', x=4, y=4)
        self.assertEqual(on(), (True, True))
        rt.event('move', x=9, y=9)
        self.assertEqual(on(), (True, False))
        rt.event('move', x=10, y=1)
        rt.event('move', x=0, y=0)
        self.assertEqual(on(), (False, False))          # second leave rule fired on its own area
        self.assertIn('leaves', interact.explain(d.rules[1]))
        fileio.doc_from_dict(dict(fileio.doc_to_dict(d), rules=d.rules))
        rt.event('move', x=3, y=3)                      # inside, then the cursor exits the canvas directly
        self.assertEqual(on()[1], True)
        rt.event('out')
        self.assertEqual(on()[1], False)
        self.assertEqual((rt.mx, rt.my), (3, 3))        # 'out' must not move the cursor (look_at stays put)

    def test_hover_click_hit_tests(self):
        d = mk([rule('hover', 'toggle_layer', 'Back', x=2, y=2, w=3, h=3), rule('click', 'toggle_layer', 'Pupil', x=10, y=0, w=2, h=2)])
        rt = interact.Runtime(d)
        on = lambda: tuple(rt.vis)
        rt.event('move', x=1, y=2)
        rt.event('move', x=5, y=2)                      # x+w is exclusive
        self.assertEqual(on(), (True, True))
        rt.event('move', x=4, y=4)
        self.assertEqual(on(), (False, True))           # entered: fires once
        rt.event('move', x=3, y=3)
        self.assertEqual(on(), (False, True))           # moving inside does not re-fire
        rt.event('move', x=0, y=0)
        rt.event('move', x=2, y=2)
        self.assertEqual(on(), (True, True))            # leave and enter fires again
        rt.event('click', x=9, y=0)
        rt.event('click', x=10, y=2)
        self.assertEqual(on(), (True, True))
        rt.event('click', x=11, y=1)
        self.assertEqual(on(), (True, False))

    def test_layers_text_key_start(self):
        d = mk([rule('start', 'hide_layer', 'Back'), rule('key', 'show_layer', 'Back', key='s'), rule('key', 'toggle_layer', 'Pupil', key='t'),
                rule('key', 'set_text', 'Back', key='w', tx=1, ty=2, text='hi'), rule('key', 'set_text', 'Back', key='v', tx=1, ty=2, text='yo!'),
                rule('key', 'set_text', 'Back', key='e', tx=19, ty=10, text='abc'), rule('key', 'show_layer', 'Nope', key='n')])
        d.frames[0].grids[0].set(0, 0, ('B', None, None))
        d.frames[0].grids[1].set(1, 0, ('P', None, None))
        rt = interact.Runtime(d)
        row = lambda g: g.rows()[0].rstrip()
        self.assertEqual(row(rt.grid()), ' P')                    # start hid Back
        self.assertEqual(row(rt.event('key', ch='s')), 'BP')
        self.assertEqual(row(rt.event('key', ch='t')), 'B')
        self.assertEqual(row(rt.event('key', ch='t')), 'BP')
        g = rt.event('key', ch='w')
        self.assertEqual((at(g, 1, 2), at(g, 2, 2)), ('h', 'i'))
        g = rt.event('key', ch='v')                                # same position replaces, never piles up
        self.assertEqual((at(g, 1, 2), at(g, 2, 2), at(g, 3, 2)), ('y', 'o', '!'))
        self.assertEqual(at(rt.event('key', ch='e'), 19, 10), 'a')   # clipped at the edge
        rt.event('key', ch='n')                                    # unknown layer: ignored
        rt.event('key', ch='z')

    def test_timer_and_tags_and_goto(self):
        d = mk([rule('timer', 'toggle_layer', 'Back', ms=100), rule('key', 'play_tag', key='p', tag='w'),
                rule('key', 'play_tag', key='q', tag='pp'), rule('key', 'goto_frame', key='g', frame=3)], frames=4)
        d.tags = [Tag('w', 1, 2), Tag('pp', 0, 2, 'pingpong')]
        rt = interact.Runtime(d)
        rt.event('tick', dt=60)
        self.assertTrue(rt.vis[0])
        rt.event('tick', dt=60)
        self.assertFalse(rt.vis[0])                              # 120 ms >= 100
        rt.event('tick', dt=80)
        self.assertTrue(rt.vis[0])                               # the 20 ms remainder counts: 100 again
        rt.event('key', ch='p')
        self.assertEqual(rt.f, 1)
        rt.event('tick', dt=100)
        self.assertEqual(rt.f, 2)
        rt.event('tick', dt=100)
        self.assertEqual(rt.f, 1)                                # loops
        rt.event('key', ch='q')
        seen = []
        for _ in range(5):
            rt.event('tick', dt=100)
            seen.append(rt.f)
        self.assertEqual(seen, [1, 2, 1, 0, 1])                  # 0 1 2 1 0 1: ping-pong without repeating the ends
        rt.event('key', ch='g')
        self.assertEqual((rt.f, rt.play), (3, None))

    def test_pure_and_deterministic(self):
        d = fileio.load_astudio(os.path.join(os.path.dirname(__file__), '..', 'ascii_studio', 'templates', 'eye-follows-cursor.astudio'))
        before = [[list(g.cells) for g in f.grids] for f in d.frames], [l.visible for l in d.layers], list(d.rules)
        outs = []
        for _ in range(2):
            rt = interact.Runtime(d)
            outs.append([rt.event('move', x=x, y=y).cells for x, y in ((0, 0), (39, 5), (5, 10))])
        self.assertEqual(outs[0], outs[1])
        self.assertNotEqual(outs[0][0], outs[0][1])
        self.assertEqual(before, ([[list(g.cells) for g in f.grids] for f in d.frames], [l.visible for l in d.layers], list(d.rules)))

    def test_eye_template_pupil_moves(self):
        d = fileio.load_astudio(os.path.join(os.path.dirname(__file__), '..', 'ascii_studio', 'templates', 'eye-follows-cursor.astudio'))
        rt = interact.Runtime(d)
        pupil = lambda g: min(i % g.w for i, c in enumerate(g.cells) if c[2] == 0x0a0a16 and i % g.w < g.w // 2)
        self.assertEqual(pupil(rt.event('move', x=0, y=8)) + 4, pupil(rt.event('move', x=59, y=8)))
        self.assertEqual([l.name for l in d.layers], ['Backdrop', 'Eyes', 'Iris', 'PupilL', 'PupilR', 'Lids', 'Hint', 'Bubble'])
        self.assertFalse(d.layers[7].visible)

    def test_eye_template_blinks_while_looking(self):
        d = fileio.load_astudio(os.path.join(os.path.dirname(__file__), '..', 'ascii_studio', 'templates', 'eye-follows-cursor.astudio'))
        rt = interact.Runtime(d)
        rest = rt.event('move', x=59, y=8).cells
        rt.event('tick', dt=3500)                                 # the timer rule starts the blink tag
        rt.event('tick', dt=70)
        closed = rt.event('move', x=0, y=8)
        self.assertEqual(rt.f, 2)
        self.assertNotEqual(closed.cells, rest)
        self.assertEqual(rt.off[3], (-2, 0))                      # the pupil layer still tracks the cursor mid-blink
        rt.event('tick', dt=200)
        self.assertEqual(rt.f, 4)                                 # lids open again and hold until the next blink
        self.assertEqual(sum(c[2] == 0x0a0a16 for c in rt.grid().cells), sum(c[2] == 0x0a0a16 for c in rest))

    def test_rules_in_format_v2(self):
        d = self.pupil_doc(rule('hover', 'look_at', 'Pupil', x=1, y=2, w=3, h=4, radius=2),
                           rule('key', 'set_text', 'Back', key='k', tx=1, ty=1, text='a "b" \\'))
        e = fileio.doc_from_dict(json.loads(json.dumps(fileio.doc_to_dict(d))))
        self.assertEqual(e.rules, d.rules)
        v1 = fileio.doc_to_dict(d)
        v1['version'] = 1
        self.assertEqual(fileio.doc_from_dict(v1).rules, [])      # v1 files never carry rules
        good = fileio.doc_to_dict(self.pupil_doc())
        bad = [{'trigger': 'x', 'action': 'look_at'}, {'trigger': 'key', 'action': 'nope'}, {'trigger': 'key'}, 'str', 5,
               rule('timer', 'play_tag', ms=5), rule('timer', 'play_tag', ms=True), rule('key', 'toggle_layer', key='ab'),
               rule('click', 'toggle_layer', x=-1), rule('click', 'toggle_layer', w=0), rule('hover', 'follow', lag=2),
               rule('key', 'set_text', text='a\nb'), rule('key', 'set_text', text='x' * 201), rule('start', 'hide_layer', 'x' * 201),
               {'trigger': 'start', 'action': 'hide_layer', 'params': []}, {'trigger': 'start', 'action': 'hide_layer', 'target': 5}]
        for b in bad:
            good['rules'] = [b]
            with self.assertRaises(ValueError, msg=str(b)):
                fileio.doc_from_dict(good)
        good['rules'] = [rule('start', 'hide_layer', 'x')] * 201
        with self.assertRaises(ValueError):
            fileio.doc_from_dict(good)
        good['rules'] = [rule('start', 'hide_layer', 'x')] * 200
        self.assertEqual(len(fileio.doc_from_dict(good).rules), 200)
        good['rules'] = 'nope'
        with self.assertRaises(ValueError):
            fileio.doc_from_dict(good)

    # ---- exports ----
    def nasty_doc(self):
        evil = '"""\'\'\'</script><!--\\ "\n  {0} @@DATA@@ \\u0022 \U0001F600'
        d = mk([rule('key', 'set_text', evil, key='"', tx=1, ty=1, text=evil), rule('mouse_move', 'look_at', evil, radius=2)], names=(evil, 'Pupil'))
        d.frames[0].grids[0].set(3, 3, ('"', 5, 6))
        d.frames[0].grids[1].set(4, 4, ('\\', None, None))
        d.title = evil
        return d, evil

    def test_exports_cannot_break_out(self):
        d, evil = self.nasty_doc()
        py = interact_export.export_interactive_py(d)
        ns = {'__name__': 'x'}
        exec(compile(py, 'e.py', 'exec'), ns)
        self.assertEqual(ns['D']['layers'][0]['name'], evil)
        self.assertEqual(ns['D']['rules'][0]['params']['text'], evil)
        self.assertNotIn('emitters', ns['D'])
        html = interact_export.export_interactive_html(d)
        self.assertEqual(html.count('</script>'), 2)             # the JSON block and the runtime, nothing from the data
        self.assertEqual(html.count('<!--'), 0)
        blob = re.search(r'<script type="application/json" id="d">(.*?)</script>', html, re.S).group(1)
        self.assertEqual(json.loads(blob)['layers'][0]['name'], evil)
        cs = interact_export.export_interactive_cs(d)
        lit = re.search(r'JsonNode\.Parse\("(.*)"\)!;\n', cs).group(1)
        self.assertNotIn('\n', lit)
        self.assertEqual(re.findall(r'(?<!\\)"', lit), [])       # every quote inside the literal is escaped
        self.assertEqual(json.loads(re.sub(r'\\(.)', r'\1', lit))['layers'][0]['name'], evil)
        self.assertIn('arrow keys', cs[:400])

    def demo_doc(self):
        d = mk([rule('mouse_move', 'look_at', 'Pupil', radius=2), rule('mouse_move', 'follow', 'Back', lag=0.25),
                rule('hover', 'toggle_layer', 'Back', x=2, y=2, w=3, h=3), rule('click', 'set_text', 'Back', x=0, y=0, w=20, h=11, tx=2, ty=2, text='hi'),
                rule('key', 'play_tag', key='p', tag='pp'), rule('timer', 'toggle_layer', 'Pupil', ms=250),
                rule('start', 'show_layer', 'Back'), rule('key', 'goto_frame', key='g', frame=1),
                rule('leave', 'toggle_layer', 'Pupil', x=2, y=2, w=3, h=3)], frames=4)
        d.tags = [Tag('pp', 0, 3, 'pingpong')]
        for i, f in enumerate(d.frames):
            f.grids[0].set(5, 5, (str(i), 0x112233, None if i % 2 else 0x445566))
            f.grids[1].set(9, 5, ('@', 0xff0000, None))
            f.duration_ms = 70 + i * 10
        return d

    EVENTS = [('move', {'x': 12, 'y': 1}), ('move', {'x': 3, 'y': 3}), ('tick', {'dt': 100}), ('click', {'x': 3, 'y': 3}),
              ('tick', {'dt': 200}), ('key', {'ch': 'p'}), ('tick', {'dt': 90}), ('tick', {'dt': 250}), ('move', {'x': -4, 'y': 30}),
              ('tick', {'dt': 500}), ('key', {'ch': 'g'}), ('move', {'x': 7, 'y': 9}), ('tick', {'dt': 33})]

    @staticmethod
    def norm(cells):
        return [[c[0], c[1] if c[0] != ' ' else None, c[2]] for c in cells]  # fg of a blank cell is invisible

    def test_python_export_matches_runtime(self):
        d = self.demo_doc()
        ns = {'__name__': 'x'}
        exec(compile(interact_export.export_interactive_py(d), 'e.py', 'exec'), ns)
        a, b = interact.Runtime(d), ns['Runtime'](ns['D'])
        for kind, kw in self.EVENTS:
            want = self.norm(a.event(kind, **kw).cells)
            b.event(kind, **kw)
            self.assertEqual(self.norm(b.cells()), want, (kind, kw))

    def test_python_export_matches_runtime_on_eye_demo(self):  # a playing tag, timer and look_at layers together
        d = fileio.load_astudio(os.path.join(os.path.dirname(__file__), '..', 'ascii_studio', 'templates', 'eye-follows-cursor.astudio'))
        ns = {'__name__': 'x'}
        exec(compile(interact_export.export_interactive_py(d), 'e.py', 'exec'), ns)
        a, b = interact.Runtime(d), ns['Runtime'](ns['D'])
        evs = [('move', {'x': 50, 'y': 3}), ('tick', {'dt': 3500}), ('tick', {'dt': 70}), ('move', {'x': 2, 'y': 12}),
               ('tick', {'dt': 90}), ('click', {'x': 5, 'y': 5}), ('tick', {'dt': 250}), ('tick', {'dt': 250})]
        for kind, kw in evs:
            want = self.norm(a.event(kind, **kw).cells)
            b.event(kind, **kw)
            self.assertEqual(self.norm(b.cells()), want, (kind, kw))

    def test_html_export_matches_runtime(self):
        self.check_html(self.demo_doc(), self.EVENTS)

    def test_html_export_matches_runtime_on_eye_demo(self):
        d = fileio.load_astudio(os.path.join(os.path.dirname(__file__), '..', 'ascii_studio', 'templates', 'eye-follows-cursor.astudio'))
        self.check_html(d, [('move', {'x': 50, 'y': 3}), ('tick', {'dt': 3500}), ('tick', {'dt': 70}), ('move', {'x': 2, 'y': 12}),
                            ('tick', {'dt': 90}), ('click', {'x': 5, 'y': 5}), ('tick', {'dt': 250}), ('tick', {'dt': 250})])

    def check_html(self, d, events):
        import shutil
        if not shutil.which('node'):
            self.skipTest('node not installed')
        html = interact_export.export_interactive_html(d)
        js = re.search(r'<script>(.*)</script>', html, re.S).group(1)
        blob = re.search(r'id="d">(.*?)</script>', html, re.S).group(1)
        runner = ("const fs=require('fs');const [code,blob,evs]=process.argv.slice(2).map(f=>fs.readFileSync(f,'utf8'));const M={};"
                  "new Function('document','module',code)({getElementById:i=>i==='d'?{textContent:blob}:null,addEventListener(){}},M);"
                  "const out=[];for(const [k,d] of JSON.parse(evs)){M.exports.ev(k,d);out.push(M.exports.cells());}console.log(JSON.stringify(out))")
        tmp = tempfile.mkdtemp()
        try:
            paths = []
            for name, text in (('run.js', runner), ('code.js', js), ('blob.json', blob), ('ev.json', json.dumps(events))):
                paths.append(os.path.join(tmp, name))
                with open(paths[-1], 'w') as f:
                    f.write(text)
            out = json.loads(subprocess.run(['node', paths[0], paths[1], paths[2], paths[3]], capture_output=True, text=True,
                                            check=True, timeout=60).stdout)
        finally:
            shutil.rmtree(tmp)
        a = interact.Runtime(d)
        for (kind, kw), got in zip(events, out):
            self.assertEqual(self.norm(got), self.norm(a.event(kind, **kw).cells), (kind, kw))


if __name__ == '__main__':
    unittest.main()
