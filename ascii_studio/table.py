"""Box-drawn tables from text cells. No Qt."""
import csv
import io

from . import draw

MAX_ROWS, MAX_COLS, MAX_CELL = 200, 50, 40


def build(data, style='single', header=True, widths=None):
    """data: list of rows of strings. widths: per-column inner width, or None to fit the content.
    Returns the table as equal-length strings, with correct junctions where lines meet."""
    ncols = max((len(r) for r in data), default=0)
    if not ncols or ncols > MAX_COLS or len(data) > MAX_ROWS:
        raise ValueError(f'a table is 1-{MAX_ROWS} rows by 1-{MAX_COLS} columns')
    data = [[(r[c] if c < len(r) else '')[:MAX_CELL] for c in range(ncols)] for r in data]
    ws = widths or [max(1, *(len(r[c]) for r in data)) for c in range(ncols)]
    xs = [0]
    for w in ws:
        xs.append(xs[-1] + w + 3)  # a space either side of the text, then the divider
    W = xs[-1] + 1
    seps = [0] + ([2] if header and len(data) > 1 else []) + [len(data) + 1 + (1 if header and len(data) > 1 else 0)]
    out = []
    ri = 0
    for y in range(seps[-1] + 1):
        if y in seps:
            n, s_ = (draw.N if y else 0), (draw.S if y < seps[-1] else 0)
            row = ''.join(draw.box_char(style, n | s_ | (draw.W if x else 0) | (draw.E if x < W - 1 else 0)) if x in xs
                          else draw.box_char(style, draw.E | draw.W) for x in range(W))
        else:
            cells = data[ri]
            ri += 1
            row = ''.join(draw.box_char(style, draw.N | draw.S) + ' ' + cells[c][:ws[c]].ljust(ws[c]) + ' '
                          for c in range(ncols)) + draw.box_char(style, draw.N | draw.S)
        out.append(row)
    return out


def parse_csv(text):
    """CSV or TSV text -> list of rows of cleaned strings, capped. Raises ValueError when empty."""
    text = text[:1_000_000]
    delim = '\t' if '\t' in text.split('\n', 1)[0] else ','
    try:
        rows = [r[:MAX_COLS] for _, r in zip(range(MAX_ROWS), csv.reader(io.StringIO(text), delimiter=delim))]
    except csv.Error as e:
        raise ValueError(f'bad CSV: {e}') from None
    rows = [[''.join(ch if ch.isprintable() else ' ' for ch in c.strip())[:MAX_CELL] for c in r] for r in rows if r]
    if not rows:
        raise ValueError('nothing to make a table from')
    return rows
