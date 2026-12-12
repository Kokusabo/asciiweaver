"""Interactive rules and their runtime. No Qt. Pure and deterministic: the same events give the same grids.
The exporters (interact_export.py) re-implement this logic in JS, Python and C#; change both together."""
import math

from .model import Frame, Layer, composite, is_opaque

TRIGGERS = ('start', 'timer', 'mouse_move', 'hover', 'click', 'key')
ACTIONS = ('look_at', 'follow', 'play_tag', 'show_layer', 'hide_layer', 'toggle_layer', 'set_text', 'goto_frame')
MAX_RULES = 200
LABELS = {'start': 'start', 'timer': 'timer', 'mouse_move': 'the mouse moves', 'hover': 'hovering', 'click': 'clicking',
          'key': 'a key is pressed'}


def rnd(v):
    return math.floor(v + 0.5)  # Python's round() is banker's; JS and C# must agree


def describe(r):
    p, t = r.get('params', {}), r.get('target', '')
    when = {'timer': f'every {p.get("ms", 1000)} ms', 'key': f'key "{p.get("key", "")}"',
            'hover': f'hovering ({p.get("x", 0)},{p.get("y", 0)} {p.get("w", 1)}x{p.get("h", 1)})',
            'click': f'click ({p.get("x", 0)},{p.get("y", 0)} {p.get("w", 1)}x{p.get("h", 1)})'}.get(
        r['trigger'], LABELS[r['trigger']])
    what = r['action'].replace('_', ' ')
    obj = t or p.get('tag', '')
    return f'When {when} → {what}' + (f' {obj}' if obj else '') + (f' "{p["text"]}"' if r['action'] == 'set_text' else '')


def explain(r):
    """One plain-English sentence for a rule, shown live in the rule editor."""
    p, t = r.get('params', {}), r.get('target') or '(no layer)'
    ms = p.get('ms', 1000)
    area = f'the region at ({p.get("x", 0)},{p.get("y", 0)}) sized {p.get("w", 1)}x{p.get("h", 1)}'
    when = {'start': 'play starts', 'timer': f'every {ms / 1000:g} seconds', 'mouse_move': 'the mouse moves',
            'hover': f'the mouse enters {area}', 'click': f'you click {area}',
            'key': f'you press "{p.get("key", "")}"'}.get(r['trigger'], r['trigger'])
    what = {'look_at': f'the layer {t} looks at the cursor (up to {p.get("radius", 2)} cells)' if not p.get('tag')
            else f'the layer {t} shows the frame of tag "{p["tag"]}" that faces the cursor',
            'follow': f'the layer {t} follows the cursor (lag {p.get("lag", 0.5):g})',
            'play_tag': f'the frame tag "{p.get("tag", "")}" plays', 'show_layer': f'the layer {t} appears',
            'hide_layer': f'the layer {t} disappears', 'toggle_layer': f'the layer {t} appears or disappears',
            'set_text': f'the layer {t} shows "{p.get("text", "")}" at ({p.get("tx", 0)},{p.get("ty", 0)})',
            'goto_frame': f'the picture jumps to frame {p.get("frame", 0) + 1}'}.get(r['action'], r['action'])
    return f'{when[0].upper() + when[1:]}, {what}.' if r['trigger'] == 'timer' else f'When {when}, {what}.'


class Runtime:
    def __init__(self, doc):
        self.doc, self.rules = doc, doc.rules
        self.f = 0
        self.mx = self.my = None                      # cursor in cells
        self.vis = [l.visible for l in doc.layers]
        self.off, self.src, self.text, self.play = {}, {}, {}, None
        self.acc = [0] * len(self.rules)
        self.inside = [False] * len(self.rules)
        for r in self.rules:
            if r['trigger'] == 'start':
                self._do(r)

    def event(self, kind, **d):
        """kind: tick(dt) | move(x, y) | click(x, y) | key(ch). Returns the composited Grid."""
        if kind == 'tick':
            self._tick(d.get('dt', 0))
        elif kind in ('move', 'click'):
            self.mx, self.my = d['x'], d['y']
        for i, r in enumerate(self.rules):
            p, t = r.get('params', {}), r['trigger']
            if t == 'mouse_move' and kind == 'move':
                self._do(r)
            elif t == 'hover' and kind == 'move':
                inside = self._hit(p)
                if inside and not self.inside[i]:
                    self._do(r)
                self.inside[i] = inside
            elif t == 'click' and kind == 'click' and self._hit(p):
                self._do(r)
            elif t == 'key' and kind == 'key' and d.get('ch') == p.get('key'):
                self._do(r)
        return self.grid()

    def _hit(self, p):
        x, y = p.get('x', 0), p.get('y', 0)
        return x <= self.mx < x + p.get('w', 1) and y <= self.my < y + p.get('h', 1)

    def _tick(self, dt):
        for i, r in enumerate(self.rules):
            if r['trigger'] == 'timer':
                ms = r.get('params', {}).get('ms', 1000)
                self.acc[i] += dt
                if self.acc[i] >= ms:
                    self.acc[i] %= ms
                    self._do(r)
        if self.play:
            seq, pos, acc = self.play
            acc += dt
            while acc >= max(1, self.doc.frames[seq[pos]].duration_ms):
                acc -= max(1, self.doc.frames[seq[pos]].duration_ms)
                pos = (pos + 1) % len(seq)
            self.play, self.f = [seq, pos, acc], seq[pos]

    def _layer(self, name):
        return next((i for i, l in enumerate(self.doc.layers) if l.name == name), None)

    def _tag(self, name):
        return next((t for t in self.doc.tags if t.name == name), None)

    def _center(self, i):
        g = self.doc.frames[self.f].grids[i]
        xs = [k % g.w for k, c in enumerate(g.cells) if is_opaque(c)]
        ys = [k // g.w for k, c in enumerate(g.cells) if is_opaque(c)]
        return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2) if xs else ((g.w - 1) / 2, (g.h - 1) / 2)

    def _do(self, r):
        p, a = r.get('params', {}), r['action']
        i = self._layer(r.get('target', ''))
        if a == 'play_tag':
            t = self._tag(p.get('tag'))
            if t:
                fwd = list(range(t.start, min(t.end, len(self.doc.frames) - 1) + 1))
                self.play = [fwd + fwd[-2:0:-1] if t.mode == 'pingpong' else fwd, 0, 0]
                self.f = fwd[0]
        elif a == 'goto_frame':
            self.f, self.play = max(0, min(p.get('frame', 0), len(self.doc.frames) - 1)), None
        elif i is None:
            return
        elif a in ('show_layer', 'hide_layer', 'toggle_layer'):
            self.vis[i] = {'show_layer': True, 'hide_layer': False}.get(a, not self.vis[i])
        elif a == 'set_text':
            x, y = p.get('tx', 0), p.get('ty', 0)
            lst = [e for e in self.text.get(i, []) if e[:2] != [x, y]]
            self.text[i] = lst + [[x, y, p.get('text', '')]]
        elif self.mx is not None:
            cx, cy = self._center(i)
            dx, dy = self.mx - cx, self.my - cy
            if a == 'follow':
                k = 1 - p.get('lag', 0.5)
                ox, oy = self.off.get(i, (0, 0))
                self.off[i] = (ox + (dx - ox) * k, oy + (dy - oy) * k)
                return
            d, rad, t = math.sqrt(dx * dx + dy * dy), p.get('radius', 2), self._tag(p.get('tag'))
            if t:  # frame 0 of the tag is the centered look, then the 8 directions clockwise from east
                n = 0 if d <= rad else 1 + (math.floor(math.atan2(dy, dx) / (2 * math.pi) * 8 + 0.5) % 8)
                self.src[i] = min(t.start + n, t.end, len(self.doc.frames) - 1)
            else:
                k = 1 if d <= rad else rad / d
                self.off[i] = (dx * k, dy * k)

    def grid(self):
        d, grids, layers = self.doc, [], []
        for i, l in enumerate(d.layers):
            g = d.frames[self.src.get(i, self.f)].grids[i]
            ox, oy = (rnd(v) for v in self.off.get(i, (0, 0)))
            g = g.resized(d.w, d.h, ox, oy) if ox or oy else g.copy()
            for x, y, s in self.text.get(i, []):
                for k, ch in enumerate(s):
                    if g.inb(x + k, y):
                        c = g.get(x + k, y)
                        g.set(x + k, y, (ch, c[1], c[2]))
            grids.append(g)
            layers.append(Layer(l.name, self.vis[i]))
        return composite(layers, Frame(0, grids))
