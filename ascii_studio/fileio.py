"""Load/save and text-based import/export. No Qt. Every loader treats its input as untrusted."""
import gzip
import html
import json
import os
import re
import tempfile
import zlib

from .model import EMPTY, ANSI16, XTERM256, Document, Frame, Grid, Layer, composite, nearest, rgb

FORMAT = 'ascii-studio'
MAX_DIM = 1000
MAX_LAYERS = 256
MAX_FRAMES = 10000
MAX_CELLS = 20_000_000
MAX_BYTES = 256 * 1024 * 1024


def _check(cond, msg):
    if not cond:
        raise ValueError(msg)


def _valid_char(ch):
    return isinstance(ch, str) and len(ch) == 1 and ch.isprintable()


def clean_char(ch):
    return ch if ch.isprintable() else ' '


# ---- native .astudio (gzip JSON) ----

def _grid_to_dict(g):
    # the loader rejects control chars, so never write one: a saved file must always reopen
    d = {'chars': [''.join(map(clean_char, r)) for r in g.rows()]}
    fg = [c[1] for c in g.cells]
    bg = [c[2] for c in g.cells]
    d['fg'] = fg if any(v is not None for v in fg) else None
    d['bg'] = bg if any(v is not None for v in bg) else None
    return d


def doc_to_dict(doc):
    return {
        'format': FORMAT, 'version': 1, 'width': doc.w, 'height': doc.h,
        'layers': [{'name': l.name, 'visible': l.visible, 'locked': l.locked} for l in doc.layers],
        'frames': [{'duration': f.duration_ms, 'grids': [_grid_to_dict(g) for g in f.grids]} for f in doc.frames],
    }


def _colors(v, n, what):
    if v is None:
        return [None] * n
    _check(isinstance(v, list) and len(v) == n, f'{what} list has wrong length')
    for c in v:
        _check(c is None or (type(c) is int and 0 <= c <= 0xFFFFFF), f'bad {what} color value')
    return v


def _grid_from_dict(d, w, h):
    _check(isinstance(d, dict), 'grid is not an object')
    rows = d.get('chars')
    _check(isinstance(rows, list) and len(rows) == h, 'grid has wrong row count')
    for r in rows:
        _check(isinstance(r, str) and len(r) == w, 'grid row has wrong length')
        _check(r.isprintable(), 'grid row contains control characters')
    n = w * h
    fg = _colors(d.get('fg'), n, 'fg')
    bg = _colors(d.get('bg'), n, 'bg')
    chars = ''.join(rows)
    return Grid(w, h, list(zip(chars, fg, bg)))


def doc_from_dict(d):
    _check(isinstance(d, dict) and d.get('format') == FORMAT, 'not an ASCII Studio file')
    _check(d.get('version') == 1, f'unsupported file version: {d.get("version")!r}')
    w, h = d.get('width'), d.get('height')
    _check(type(w) is int and type(h) is int and 1 <= w <= MAX_DIM and 1 <= h <= MAX_DIM,
           f'canvas size must be 1-{MAX_DIM}')
    layers, frames = d.get('layers'), d.get('frames')
    _check(isinstance(layers, list) and 1 <= len(layers) <= MAX_LAYERS, 'bad layer list')
    _check(isinstance(frames, list) and 1 <= len(frames) <= MAX_FRAMES, 'bad frame list')
    _check(w * h * len(layers) * len(frames) <= MAX_CELLS, 'document too large')
    doc = Document(w, h)
    doc.layers = []
    for l in layers:
        _check(isinstance(l, dict) and isinstance(l.get('name'), str), 'bad layer entry')
        doc.layers.append(Layer(l['name'][:200], bool(l.get('visible', True)), bool(l.get('locked', False))))
    doc.frames = []
    for f in frames:
        _check(isinstance(f, dict), 'bad frame entry')
        dur = f.get('duration')
        _check(type(dur) is int and 10 <= dur <= 60000, 'frame duration must be 10-60000 ms')
        grids = f.get('grids')
        _check(isinstance(grids, list) and len(grids) == len(layers), 'frame grid count does not match layers')
        doc.frames.append(Frame(dur, [_grid_from_dict(g, w, h) for g in grids]))
    return doc


def save_astudio(doc, path, mode=0o644):
    data = json.dumps(doc_to_dict(doc), separators=(',', ':')).encode()
    # unique temp file in the target dir (no predictable name to pre-plant as a symlink), then atomic replace
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as raw, gzip.open(raw, 'wb') as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def load_astudio(path):
    try:
        with gzip.open(path, 'rb') as f:
            raw = f.read(MAX_BYTES + 1)
    except (OSError, EOFError, zlib.error) as e:  # a damaged deflate stream raises zlib.error, not OSError
        raise ValueError(f'not a valid ASCII Studio file ({e})') from None
    _check(len(raw) <= MAX_BYTES, 'file too large')
    try:
        d = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise ValueError(f'corrupt file: {e}') from None
    return doc_from_dict(d)


# ---- plain text ----

def import_txt(data):
    """bytes -> Grid. UTF-8 with CP437 fallback; tabs expanded; control chars become spaces."""
    text = _decode(data)
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    lines = [l.expandtabs(8) for l in lines] or ['']
    w, h = max(1, max(len(l) for l in lines)), len(lines)
    _check(w <= MAX_DIM and h <= MAX_DIM, f'text is larger than {MAX_DIM}x{MAX_DIM}')
    g = Grid(w, h)
    for y, l in enumerate(lines):
        for x, ch in enumerate(l):
            g.cells[y * w + x] = (clean_char(ch), None, None)
    return g


def export_txt(grid):
    return grid.text() + '\n'


def _decode(data):
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('cp437')


# ---- ANSI ----

def _sgr_fg(c, mode):
    if mode == 'truecolor':
        return '38;2;%d;%d;%d' % rgb(c)
    if mode == '256':
        return '38;5;%d' % nearest(c, XTERM256)
    i = nearest(c, ANSI16)
    return str(30 + i if i < 8 else 90 + i - 8)


def _sgr_bg(c, mode):
    if mode == 'truecolor':
        return '48;2;%d;%d;%d' % rgb(c)
    if mode == '256':
        return '48;5;%d' % nearest(c, XTERM256)
    i = nearest(c, ANSI16)
    return str(40 + i if i < 8 else 100 + i - 8)


def export_ansi(grid, mode='truecolor'):
    lines = []
    for y in range(grid.h):
        row = grid.cells[y * grid.w:(y + 1) * grid.w]
        # trim trailing plain spaces
        end = len(row)
        while end and row[end - 1] == EMPTY:
            end -= 1
        out, cur = [], (None, None)
        for ch, fg, bg in row[:end]:
            if (fg, bg) != cur:
                codes = ['0']
                if fg is not None:
                    codes.append(_sgr_fg(fg, mode))
                if bg is not None:
                    codes.append(_sgr_bg(bg, mode))
                out.append('\x1b[' + ';'.join(codes) + 'm')
                cur = (fg, bg)
            out.append(ch)
        if cur != (None, None):
            out.append('\x1b[0m')
        lines.append(''.join(out))
    return '\n'.join(lines) + '\n'


_ANSI_RE = re.compile(r'\x1b\[([0-9;?]*)([A-Za-z])')


def _ext_color(params, i):
    """Parse 38/48 extended color starting at params[i]; returns (color, next_index)."""
    if i + 1 < len(params) and params[i + 1] == 5 and i + 2 < len(params):
        n = params[i + 2]
        return (XTERM256[n] if 0 <= n < 256 else None), i + 3
    if i + 1 < len(params) and params[i + 1] == 2 and i + 4 < len(params):
        r, g, b = (max(0, min(255, v)) for v in params[i + 2:i + 5])
        return (r << 16) | (g << 8) | b, i + 5
    return None, len(params)


def import_ansi(data):
    """bytes -> Grid. Handles SGR colors and cursor-forward; other escapes are ignored."""
    text = _decode(data)
    sauce = text.find('\x1a')  # SAUCE metadata / EOF marker
    if sauce >= 0:
        text = text[:sauce]
    rows, row = [], {}
    x = 0
    fg = bg = None
    bold = False
    base_fg = None  # index 0-7 of last 16-color fg, so bold can brighten it
    pos = 0
    for m in list(_ANSI_RE.finditer(text)) + [None]:
        chunk = text[pos:m.start() if m else len(text)]
        for ch in chunk:
            if ch == '\n':
                _check(len(rows) < MAX_DIM, f'ANSI art taller than {MAX_DIM} lines')
                rows.append(row); row = {}; x = 0
            elif ch == '\r':
                x = 0
            elif ch == '\t':
                x = (x // 8 + 1) * 8
            elif ch.isprintable():
                _check(x < MAX_DIM, f'ANSI line wider than {MAX_DIM}')
                row[x] = (ch, fg, bg)
                x += 1
        if m is None:
            break
        pos = m.end()
        args, cmd = m.group(1), m.group(2)
        # shortcut: only SGR and cursor-forward are interpreted, add cursor positioning for animated .ans files
        if cmd == 'C':
            x += int(args) if args.isdigit() else 1
        elif cmd == 'm':
            params = [int(p) if p.isdigit() else 0 for p in args.split(';')] if args else [0]
            i = 0
            while i < len(params):
                p = params[i]
                if p == 0:
                    fg = bg = None; bold = False; base_fg = None
                elif p == 1:
                    bold = True
                    if base_fg is not None:
                        fg = ANSI16[base_fg + 8]
                elif p == 22:
                    bold = False
                elif 30 <= p <= 37:
                    base_fg = p - 30
                    fg = ANSI16[base_fg + (8 if bold else 0)]
                elif 90 <= p <= 97:
                    fg = ANSI16[p - 90 + 8]
                elif 40 <= p <= 47:
                    bg = ANSI16[p - 40]
                elif 100 <= p <= 107:
                    bg = ANSI16[p - 100 + 8]
                elif p == 39:
                    fg = None; base_fg = None
                elif p == 49:
                    bg = None
                elif p in (38, 48):
                    c, i = _ext_color(params, i)
                    if p == 38:
                        fg, base_fg = c, None
                    else:
                        bg = c
                    continue
                i += 1
    if row:
        rows.append(row)
    rows = rows or [{}]
    _check(len(rows) <= MAX_DIM, f'ANSI art taller than {MAX_DIM} lines')
    w = max(1, max((max(r) + 1 for r in rows if r), default=1))
    g = Grid(w, len(rows))
    for y, r in enumerate(rows):
        for cx, cell in r.items():
            g.cells[y * w + cx] = cell
    return g


# ---- HTML / players / frames ----

def frames_composited(doc):
    return [(f.duration_ms, composite(doc.layers, f)) for f in doc.frames]


def _hex(c):
    return f'#{c:06x}'


def grid_html(grid):
    """Inner <pre> markup: one span per run of identical colors."""
    out = []
    for y in range(grid.h):
        row = grid.cells[y * grid.w:(y + 1) * grid.w]
        run, cur = [], None
        for ch, fg, bg in row + [(None, ..., ...)]:
            if (fg, bg) != cur and run:
                text = html.escape(''.join(run))
                style = ';'.join(s for s in ((f'color:{_hex(cur[0])}' if cur[0] is not None else ''),
                                             (f'background:{_hex(cur[1])}' if cur[1] is not None else '')) if s)
                out.append(f'<span style="{style}">{text}</span>' if style else text)
                run = []
            if ch is not None:
                run.append(ch)
                cur = (fg, bg)
        out.append('\n')
    return ''.join(out)


_PAGE = '''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{background:{paper};color:{ink};margin:2em}}
pre{{font-family:"DejaVu Sans Mono","Fira Code",monospace;font-size:14px;line-height:1.2;margin:0}}
button{{margin-top:1em}}</style></head>
<body>{body}</body></html>
'''


def export_html(grid, ink='#d0d0d0', paper='#1b1d21', title='ASCII Studio'):
    return _PAGE.format(title=html.escape(title), ink=ink, paper=paper, body='<pre>' + grid_html(grid) + '</pre>')


def export_html_player(doc, ink='#d0d0d0', paper='#1b1d21', title='ASCII Studio animation'):
    frames = [[d, grid_html(g)] for d, g in frames_composited(doc)]
    data = json.dumps(frames).replace('</', '<\\/')  # never let frame text close the script tag
    body = ('<pre id="s"></pre><button id="b">Pause</button>'
            '<script>const F=' + data + ';let i=0,on=true,t;const s=document.getElementById("s"),'
            'b=document.getElementById("b");function show(){s.innerHTML=F[i][1];}'
            'function tick(){show();t=setTimeout(()=>{i=(i+1)%F.length;tick();},F[i][0]);}'
            'b.onclick=()=>{on=!on;b.textContent=on?"Pause":"Play";if(on)tick();else clearTimeout(t);};tick();</script>')
    return _PAGE.format(title=html.escape(title), ink=ink, paper=paper, body=body)


_PLAYER = '''#!/usr/bin/env python3
"""Terminal player generated by ASCII Studio. Run it with python3; add --once to play a single loop."""
import json
import sys
import time

FRAMES = json.loads({data})


def main():
    out = sys.stdout
    out.write('\\x1b[?25l\\x1b[2J')
    try:
        while True:
            for dur, art in FRAMES:
                out.write('\\x1b[H' + art)
                out.flush()
                time.sleep(dur / 1000)
            if '--once' in sys.argv:
                break
    except KeyboardInterrupt:
        pass
    finally:
        out.write('\\x1b[0m\\x1b[?25h\\n')


main()
'''


def export_player_py(doc, mode='truecolor'):
    frames = [[d, export_ansi(g, mode).replace('\n', '\x1b[K\n')] for d, g in frames_composited(doc)]
    return _PLAYER.format(data=repr(json.dumps(frames)))  # the file name stays out: it could inject code


def export_frames_txt(doc, dirpath, base='frame'):
    paths = []
    for i, (_, g) in enumerate(frames_composited(doc)):
        p = os.path.join(dirpath, f'{base}_{i + 1:04d}.txt')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(export_txt(g))
        paths.append(p)
    return paths
