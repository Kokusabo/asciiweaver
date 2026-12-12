# ASCII Studio

A desktop studio for ASCII and ANSI art: draw, convert images and GIFs into text, animate, generate particle effects, and build **interactive ASCII animations** that you can export as HTML/JS, Python or C#.

![Start screen](docs/start.png)

## Features

- **Drawing:** pencil, eraser, line, rectangle, ellipse, fill, spray, shade, a half-block "pixel" pencil, gradient, dither and pattern fills, symmetry, and painting only the character, foreground or background.
- **Diagrams:** box-drawing lines that join automatically, arrows, text boxes, tables (also built from pasted CSV/TSV), and templates.
- **Selection:** rectangle and magic wand, add or subtract, move, rotate, scale, flip, and find-and-replace.
- **Transcribe:** turn images and animated GIFs into ASCII (character ramp, half-block, braille or edge modes), make big banner text, and load FIGlet fonts.
- **Animation:** layers, frames, onion skin, frame tags with loop or ping-pong, a preview window, and tweening (move, slide, fade, typewriter).
- **Particles:** fire, smoke, rain, snow, sparks, explosion, matrix rain and more. Preview them live, then bake them into frames.
- **Interactive:** "When … Do …" rules, such as an eye that follows the cursor or clickable regions. Try them in Interactive Play (F5).
- **Workspace:** tabs, a command palette (Ctrl+K), autosave with crash recovery, editable shortcuts, saved panel layouts, and 4 themes.
- **Export:** TXT, ANSI, HTML, PNG, GIF, APNG, sprite sheet, HTML player, terminal player, and interactive HTML/JS, Python (curses) or C#.

| Interactive eye | Flowchart template |
|---|---|
| ![Interactive eye](docs/interactive-eye.png) | ![Flowchart](docs/flowchart.png) |

## Install and run

Tested with Python 3.14 on Linux (X11). PySide6 also runs on macOS and Windows, but those platforms are untested.

```sh
git clone <this repo>
cd ascii-studio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./ascii-studio            # or: PYTHONPATH=. .venv/bin/python -m ascii_studio
```

Press F1 in the app to see every shortcut.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests
```

## License

MIT. See [LICENSE](LICENSE).
