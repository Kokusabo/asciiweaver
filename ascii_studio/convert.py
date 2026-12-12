"""Transcribe: image/GIF to cells, banners (built-in 5x7 font and FIGlet .flf). Uses Pillow, no Qt."""
import math

from PIL import Image, ImageSequence

from . import draw
from .model import EMPTY, Grid

RAMPS = {
    'Standard': ' .:-=+*#%@',
    'Detailed': " .'`^\",:;Il!i><~+_-?][}{1)(|\\/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$",
    'Blocks': ' ░▒▓█',
    'Simple': ' .oO@',
    'Binary': ' #',
}
MODES = ['ramp', 'halfblock', 'braille', 'edges']
MAX_GIF_FRAMES = 1000


def load_image(path):
    """Open an untrusted image file; ValueError on anything Pillow can't safely decode."""
    try:
        img = Image.open(path)
        img.load()
        if img.width < 1 or img.height < 1:
            raise ValueError('empty image')
        return img
    except Image.DecompressionBombError:
        raise ValueError('image is too large') from None
    except Exception as e:  # untrusted input: decoders raise many exception types on malformed files
        raise ValueError(f'cannot read image: {e}') from None


def _rgb(img):
    """RGBA → RGB over black, so transparent areas become blank."""
    img = img.convert('RGBA')
    bg = Image.new('RGBA', img.size, (0, 0, 0, 255))
    return Image.alpha_composite(bg, img).convert('RGB')


def _adjust(v, brightness, contrast, invert):
    v = (v - 128) * contrast + 128 + brightness
    v = 0 if v < 0 else 255 if v > 255 else v
    return 255 - v if invert else v


def _pack(r, g, b):
    return (int(r) << 16) | (int(g) << 8) | int(b)


def _quantize(vals, w, h, levels, dither):
    """vals 0-255 floats -> level indices 0..levels-1, optional Floyd–Steinberg."""
    n = levels - 1
    if n < 1:  # a one-char ramp has a single level
        return [0] * len(vals)
    if not dither:
        return [round(v / 255 * n) for v in vals]
    vals = list(vals)
    out = [0] * len(vals)
    for y in range(h):
        for x in range(w):
            i = y * w + x
            q = max(0, min(n, round(vals[i] / 255 * n)))
            out[i] = q
            err = vals[i] - q * 255 / n
            if x + 1 < w:
                vals[i + 1] += err * 7 / 16
            if y + 1 < h:
                if x > 0:
                    vals[i + w - 1] += err * 3 / 16
                vals[i + w] += err * 5 / 16
                if x + 1 < w:
                    vals[i + w + 1] += err * 1 / 16
    return out


def image_to_grid(img, width=80, mode='ramp', ramp=RAMPS['Standard'], invert=False, brightness=0, contrast=1.0,
                  dither=False, color=True):
    if mode not in MODES:
        raise ValueError(f'unknown mode {mode}')
    ramp = ramp or RAMPS['Standard']
    width = max(1, min(1000, int(width)))
    rgb = _rgb(img)
    # cells are ~2x taller than wide; every mode lands on the same row count
    rows = max(1, min(1000, round(width * rgb.height / rgb.width / 2)))
    sx, sy = {'ramp': (1, 1), 'edges': (1, 1), 'halfblock': (1, 2), 'braille': (2, 4)}[mode]
    pw, ph = width * sx, rows * sy
    small = rgb.resize((pw, ph), Image.Resampling.BOX if pw < rgb.width else Image.Resampling.NEAREST)
    px = list(small.get_flattened_data())
    gray = [_adjust(0.299 * r + 0.587 * g + 0.114 * b, brightness, contrast, invert) for r, g, b in px]
    g = Grid(width, rows)

    def col(i):
        return _pack(*px[i]) if color else None

    if mode == 'ramp':
        q = _quantize(gray, pw, ph, len(ramp), dither)
        g.cells = [(ramp[k], col(i) if ramp[k] != ' ' else None, None) for i, k in enumerate(q)]
    elif mode == 'halfblock':
        def c(i):
            if color:
                return _pack(*(_adjust(v, brightness, contrast, invert) for v in px[i]))
            v = int(gray[i])
            return _pack(v, v, v)
        g.cells = [('▀', c((y * 2) * pw + x), c((y * 2 + 1) * pw + x)) for y in range(rows) for x in range(width)]
    elif mode == 'braille':
        on = _quantize(gray, pw, ph, 2, dither)
        bits = draw._BRAILLE_COLS
        cells = []
        for y in range(rows):
            for x in range(width):
                b = 0
                rs = gs = bs = n = 0
                for dy in range(4):
                    for dx in range(2):
                        i = (y * 4 + dy) * pw + x * 2 + dx
                        if on[i]:
                            b |= bits[dy][dx]
                            r_, g_, b_ = px[i]
                            rs += r_; gs += g_; bs += b_; n += 1
                cells.append((chr(0x2800 + b), _pack(rs / n, gs / n, bs / n) if color else None, None) if b else EMPTY)
        g.cells = cells
    else:
        g.cells = _edges(gray, pw, ph, px if color else None)
    return g


def _edges(gray, w, h, px):
    def at(x, y):
        return gray[min(h - 1, max(0, y)) * w + min(w - 1, max(0, x))]
    mags = []
    for y in range(h):
        for x in range(w):
            gx = (at(x + 1, y - 1) + 2 * at(x + 1, y) + at(x + 1, y + 1)) - (at(x - 1, y - 1) + 2 * at(x - 1, y) + at(x - 1, y + 1))
            gy = (at(x - 1, y + 1) + 2 * at(x, y + 1) + at(x + 1, y + 1)) - (at(x - 1, y - 1) + 2 * at(x, y - 1) + at(x + 1, y - 1))
            mags.append((math.hypot(gx, gy), gx, gy))
    thresh = max(48.0, 0.25 * max(m for m, _, _ in mags))
    out = []
    for i, (m, gx, gy) in enumerate(mags):
        if m < thresh:
            out.append(EMPTY)
            continue
        a = math.degrees(math.atan2(gy, gx)) % 180  # gradient angle; the edge runs perpendicular to it
        ch = '|' if a < 22.5 or a >= 157.5 else '/' if a < 67.5 else '-' if a < 112.5 else '\\'
        out.append((ch, _pack(*px[i]) if px else None, None))
    return out


def gif_to_frames(img, **opts):
    """[(duration_ms, Grid)] for every frame of an (animated) image."""
    frames = []
    for i, fr in enumerate(ImageSequence.Iterator(img)):
        if i >= MAX_GIF_FRAMES:
            break
        dur = fr.info.get('duration') or 100
        dur = max(10, min(60000, int(dur)))
        frames.append((dur, image_to_grid(fr.copy(), **opts)))
    if not frames:
        raise ValueError('image has no frames')
    w, h = frames[0][1].w, frames[0][1].h  # the document needs one size; pad or crop odd frames to frame 0
    return [(d, g if (g.w, g.h) == (w, h) else g.resized(w, h)) for d, g in frames]


# ---- banners: original 5x7 bitmap font ----
_GLYPHS = {
    'A': '.###. #...# #...# ##### #...# #...# #...#',
    'B': '####. #...# #...# ####. #...# #...# ####.',
    'C': '.###. #...# #.... #.... #.... #...# .###.',
    'D': '####. #...# #...# #...# #...# #...# ####.',
    'E': '##### #.... #.... ####. #.... #.... #####',
    'F': '##### #.... #.... ####. #.... #.... #....',
    'G': '.###. #...# #.... #.### #...# #...# .####',
    'H': '#...# #...# #...# ##### #...# #...# #...#',
    'I': '.###. ..#.. ..#.. ..#.. ..#.. ..#.. .###.',
    'J': '..### ...#. ...#. ...#. ...#. #..#. .##..',
    'K': '#...# #..#. #.#.. ##... #.#.. #..#. #...#',
    'L': '#.... #.... #.... #.... #.... #.... #####',
    'M': '#...# ##.## #.#.# #.#.# #...# #...# #...#',
    'N': '#...# #...# ##..# #.#.# #..## #...# #...#',
    'O': '.###. #...# #...# #...# #...# #...# .###.',
    'P': '####. #...# #...# ####. #.... #.... #....',
    'Q': '.###. #...# #...# #...# #.#.# #..#. .##.#',
    'R': '####. #...# #...# ####. #.#.. #..#. #...#',
    'S': '.#### #.... #.... .###. ....# ....# ####.',
    'T': '##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..',
    'U': '#...# #...# #...# #...# #...# #...# .###.',
    'V': '#...# #...# #...# #...# #...# .#.#. ..#..',
    'W': '#...# #...# #...# #.#.# #.#.# #.#.# .#.#.',
    'X': '#...# #...# .#.#. ..#.. .#.#. #...# #...#',
    'Y': '#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..',
    'Z': '##### ....# ...#. ..#.. .#... #.... #####',
    '0': '.###. #...# #..## #.#.# ##..# #...# .###.',
    '1': '..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.',
    '2': '.###. #...# ....# ...#. ..#.. .#... #####',
    '3': '####. ....# ....# .###. ....# ....# ####.',
    '4': '...#. ..##. .#.#. #..#. ##### ...#. ...#.',
    '5': '##### #.... ####. ....# ....# #...# .###.',
    '6': '..##. .#... #.... ####. #...# #...# .###.',
    '7': '##### ....# ...#. ..#.. .#... .#... .#...',
    '8': '.###. #...# #...# .###. #...# #...# .###.',
    '9': '.###. #...# #...# .#### ....# ...#. .##..',
    ' ': '..... ..... ..... ..... ..... ..... .....',
    '!': '..#.. ..#.. ..#.. ..#.. ..#.. ..... ..#..',
    '?': '.###. #...# ....# ...#. ..#.. ..... ..#..',
    '.': '..... ..... ..... ..... ..... ..... ..#..',
    ',': '..... ..... ..... ..... ..... ..#.. .#...',
    ':': '..... ..#.. ..... ..... ..... ..#.. .....',
    ';': '..... ..#.. ..... ..... ..... ..#.. .#...',
    "'": '..#.. ..#.. ..... ..... ..... ..... .....',
    '"': '.#.#. .#.#. ..... ..... ..... ..... .....',
    '-': '..... ..... ..... .###. ..... ..... .....',
    '+': '..... ..#.. ..#.. ##### ..#.. ..#.. .....',
    '=': '..... ..... ##### ..... ##### ..... .....',
    '/': '....# ....# ...#. ..#.. .#... #.... #....',
    '(': '...#. ..#.. .#... .#... .#... ..#.. ...#.',
    ')': '.#... ..#.. ...#. ...#. ...#. ..#.. .#...',
    '*': '..... #.#.# .###. ##### .###. #.#.# .....',
    '#': '.#.#. .#.#. ##### .#.#. ##### .#.#. .#.#.',
    '_': '..... ..... ..... ..... ..... ..... #####',
    '<': '...#. ..#.. .#... #.... .#... ..#.. ...#.',
    '>': '.#... ..#.. ...#. ....# ...#. ..#.. .#...',
    '@': '.###. #...# #.### #.#.# #.### #.... .###.',
    '&': '.##.. #..#. #.#.. .#... #.#.# #..#. .##.#',
    '%': '##... ##..# ...#. ..#.. .#... #..## ...##',
}
FONT = {k: [r.replace('.', ' ') for r in v.split()] for k, v in _GLYPHS.items()}
STYLES = ['solid', 'shade', 'hash', 'shadow', 'outline', 'half-block', 'braille', 'double']


def bitmap(text):
    """Text -> list of '#'/' ' rows using the built-in font. Lines stack with one blank row between."""
    out = []
    for n, line in enumerate(text.split('\n') or ['']):
        glyphs = [FONT.get(ch.upper(), FONT['?']) for ch in line] or [FONT[' ']]
        rows = [' '.join(g[r] for g in glyphs) for r in range(7)]
        if n:
            out.append('')
        out += rows
    w = max(len(r) for r in out)
    return [r.ljust(w) for r in out]


def render_banner(text, style='solid'):
    bm = bitmap(text)
    h, w = len(bm), len(bm[0])
    on = lambda x, y: 0 <= y < h and 0 <= x < w and bm[y][x] == '#'
    if style in ('solid', 'shade', 'hash'):
        c = {'solid': '█', 'shade': '▓', 'hash': '#'}[style]
        return [r.replace('#', c) for r in bm]
    if style == 'double':
        return [''.join('██' if c == '#' else '  ' for c in r) for r in bm]
    if style == 'shadow':
        return [''.join('█' if on(x, y) else '░' if on(x - 1, y - 1) else ' ' for x in range(w + 1)) for y in range(h + 1)]
    if style == 'half-block':
        return [''.join(' ▀▄█'[on(x, y) + 2 * on(x, y + 1)] for x in range(w)) for y in range(0, h, 2)]
    if style == 'braille':
        rows = []
        for y in range(0, h, 4):
            r = ''
            for x in range(0, w, 2):
                b = sum(bit for dy, pair in enumerate(draw._BRAILLE_COLS) for dx, bit in enumerate(pair) if on(x + dx, y + dy))
                r += chr(0x2800 + b) if b else ' '
            rows.append(r)
        return rows
    if style == 'outline':
        # scale 2x so strokes have an interior, then trace the boundary with box lines
        big = lambda x, y: on(x // 2, y // 2) if x >= 0 and y >= 0 else False
        edge = lambda x, y: big(x, y) and not all(big(x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1))
        rows = []
        for y in range(h * 2):
            r = ''
            for x in range(w * 2):
                if edge(x, y):
                    m = (edge(x, y - 1) and draw.N) | (edge(x + 1, y) and draw.E) | (edge(x, y + 1) and draw.S) | (edge(x - 1, y) and draw.W)
                    r += draw.box_char('rounded', m) if m else '·'
                else:
                    r += ' '
            rows.append(r)
        return rows
    raise ValueError(f'unknown banner style {style}')


# ---- FIGlet ----
def parse_flf(text):
    """Parse a user-supplied FIGlet font. Returns {'height': n, 'chars': {ch: [rows]}}."""
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    head = lines[0].split() if lines else []
    if not head or not head[0].startswith('flf2a') or len(head[0]) < 6 or len(head) < 6:
        raise ValueError('not a FIGlet font (bad header)')
    hardblank = head[0][5]
    try:
        height, comments = int(head[1]), int(head[5])
    except ValueError:
        raise ValueError('bad FIGlet header numbers') from None
    if not (1 <= height <= 100 and 0 <= comments <= 10000):
        raise ValueError('FIGlet header values out of range')
    pos = 1 + comments
    chars = {}
    # shortcut: only ASCII 32-126 are read (no German extras or code-tagged chars), add them if users need them
    for code in range(32, 127):
        block = lines[pos:pos + height]
        if len(block) < height:
            break
        pos += height
        rows = []
        for l in block:
            l = l.rstrip()
            end = l[-1] if l else ''
            l = l.rstrip(end) if end else l
            rows.append(''.join(c if c.isprintable() else ' ' for c in l.replace(hardblank, ' ')[:1000]))
        w = max(len(r) for r in rows)
        chars[chr(code)] = [r.ljust(w) for r in rows]
    if 'A' not in chars and len(chars) < 2:
        raise ValueError('FIGlet font has no characters')
    return {'height': height, 'chars': chars}


def render_figlet(font, text):
    # shortcut: full-width layout only (no kerning/smushing), implement smushing rules if users ask
    out = []
    for line in text.split('\n'):
        glyphs = [font['chars'].get(ch) or font['chars'].get(' ') or [''] * font['height'] for ch in line]
        out += [''.join(g[r] for g in glyphs) for r in range(font['height'])]
    w = max((len(r) for r in out), default=0)
    return [r.ljust(w) for r in out]
