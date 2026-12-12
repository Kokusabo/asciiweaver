"""Stamps: reusable blocks of cells. Built-ins are .txt resources, user stamps are JSON in the XDG data dir.
Every stamp file is untrusted input: size-capped, validated, control characters cleaned."""
import json
import os
import re
import tempfile

from . import fileio
from .model import EMPTY, Grid

FORMAT = 'ascii-studio-stamp'
MAX_FILE = 256 * 1024
MAX_DIM = 200
MAX_STAMPS = 500
BUILTIN = os.path.join(os.path.dirname(__file__), 'stamps')


def user_dir():
    return os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'ascii-studio', 'stamps')


def _read(path):
    with open(path, 'rb') as f:
        data = f.read(MAX_FILE + 1)
    fileio._check(len(data) <= MAX_FILE, 'stamp file too large')
    return data.decode('utf-8')


def load_txt(path):
    """(w, h, cells) from a text file."""
    lines = _read(path).expandtabs(4).splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    w = max(map(len, lines), default=0)
    fileio._check(0 < w <= MAX_DIM and len(lines) <= MAX_DIM, f'stamp must be 1-{MAX_DIM} cells each way')
    return w, len(lines), [(fileio.clean_char(ch), None, None) if ch != ' ' else EMPTY for l in lines for ch in l.ljust(w)]


def load_json(path):
    try:
        d = json.loads(_read(path))
    except (json.JSONDecodeError, RecursionError) as e:
        raise ValueError(f'bad stamp file: {e}')
    fileio._check(isinstance(d, dict) and d.get('format') == FORMAT, 'not a stamp file')
    w, h = d.get('width'), d.get('height')
    fileio._check(type(w) is int and type(h) is int and 1 <= w <= MAX_DIM and 1 <= h <= MAX_DIM, 'bad stamp size')
    g = fileio._grid_from_dict(d.get('grid'), w, h)
    return w, h, g.cells


def all_stamps():
    """[{name, user, path, w, h, cells}] of every readable stamp; broken files are skipped."""
    out = []
    for user, d, ext, load in ((False, BUILTIN, '.txt', load_txt), (True, user_dir(), '.json', load_json)):
        try:
            names = sorted(n for n in os.listdir(d) if n.endswith(ext))[:MAX_STAMPS]
        except OSError:
            continue
        for n in names:
            path = os.path.join(d, n)
            try:
                w, h, cells = load(path)
            except (OSError, ValueError):
                continue
            out.append(dict(name=n[:-len(ext)].replace('-', ' ').title() if not user else n[:-len(ext)], user=user,
                            path=path, w=w, h=h, cells=cells))
    return out


def save_user(name, w, h, cells):
    """Write a user stamp; returns its path."""
    name = re.sub(r'[^\w -]', '', name).strip()[:40]
    fileio._check(name, 'stamp needs a name')
    fileio._check(w <= MAX_DIM and h <= MAX_DIM, f'stamps are at most {MAX_DIM} cells each way')
    d = user_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    path = os.path.join(d, name + '.json')
    data = {'format': FORMAT, 'width': w, 'height': h, 'grid': fileio._grid_to_dict(Grid(w, h, list(cells)))}
    fd, tmp = tempfile.mkstemp(dir=d, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    return path
