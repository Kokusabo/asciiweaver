"""Palette presets and GIMP .gpl files. A .gpl is untrusted input: size-capped, every value validated. No Qt."""
from .model import ANSI16, XTERM256

MAX_BYTES = 64 * 1024
MAX_COLORS = 1024

PRESETS = {
    'ANSI 16': ANSI16,
    'xterm 256': XTERM256,
    'CGA 16': [0x000000, 0x0000aa, 0x00aa00, 0x00aaaa, 0xaa0000, 0xaa00aa, 0xaa5500, 0xaaaaaa,
               0x555555, 0x5555ff, 0x55ff55, 0x55ffff, 0xff5555, 0xff55ff, 0xffff55, 0xffffff],
    'Solarized 16': [0x002b36, 0x073642, 0x586e75, 0x657b83, 0x839496, 0x93a1a1, 0xeee8d5, 0xfdf6e3,
                     0xb58900, 0xcb4b16, 0xdc322f, 0xd33682, 0x6c71c4, 0x268bd2, 0x2aa198, 0x859900],
    'Handheld Green 4': [0x0f380f, 0x306230, 0x8bac0f, 0x9bbc0f],
    'Fantasy 16': [0x1a1c2c, 0x5d275d, 0xb13e53, 0xef7d57, 0xffcd75, 0xa7f070, 0x38b764, 0x257179,
                   0x29366f, 0x3b5dc9, 0x41a6f6, 0x73eff7, 0xf4f4f4, 0x94b0c2, 0x566c86, 0x333c57],
}


def parse_gpl(data):
    """bytes -> (name, [0xrrggbb, ...]). Raises ValueError on anything that is not a sane palette."""
    if len(data) > MAX_BYTES:
        raise ValueError('palette file too large')
    try:
        lines = data.decode('utf-8').splitlines()
    except UnicodeDecodeError:
        raise ValueError('palette is not UTF-8 text') from None
    if not lines or lines[0].strip() != 'GIMP Palette':
        raise ValueError('not a GIMP palette')
    name, colors = 'Palette', []
    for line in lines[1:]:
        line = line.strip()
        if line.lower().startswith('name:'):
            name = ''.join(ch for ch in line[5:].strip() if ch.isprintable())[:40] or name
        elif not line or line[0] == '#' or line.lower().startswith('columns:'):
            continue
        else:
            parts = line.split(None, 3)  # the 4th part is the colour's name, ignored
            if len(parts) < 3 or not all(p.isascii() and p.isdigit() and len(p) <= 3 and int(p) <= 255 for p in parts[:3]):
                raise ValueError(f'bad palette line {line[:40]!r}')
            if len(colors) >= MAX_COLORS:
                raise ValueError(f'more than {MAX_COLORS} colors')
            r, g, b = map(int, parts[:3])
            colors.append(r << 16 | g << 8 | b)
    if not colors:
        raise ValueError('palette has no colors')
    return name, colors


def to_gpl(name, colors):
    rows = ''.join(f'{c >> 16 & 255:3d} {c >> 8 & 255:3d} {c & 255:3d} #{c:06x}\n' for c in colors)
    return f'GIMP Palette\nName: {name}\nColumns: 8\n#\n{rows}'.encode()
