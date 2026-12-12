```text
╭──────────────────────────────────────────────────────────────────────────────────────╮
│                                                                                      │
│      ███    ████   ███    ███    ███   █   █  █████   ███   █   █  █████  ████       │
│     █ ░░█  █ ░░░░ █ ░░█    █░░    █░░  █░  █░ █░░░░░ █ ░░█  █░  █░ █░░░░░ █░░░█      │
│     █░  █░ █░     █░   ░   █░     █░   █░  █░ █░     █░  █░ █░  █░ █░     █░  █░     │
│     █████░  ███   █░       █░     █░   █░█ █░ ████   █████░ █░  █░ ████   ████ ░     │
│     █░░░█░   ░░█  █░       █░     █░   █░█░█░ █░░░░  █░░░█░ █░  █░ █░░░░  █░█░░      │
│     █░  █░     █░ █░  █    █░     █░   █░█░█░ █░     █░  █░  █ █ ░ █░     █░ █       │
│     █░  █░ ████ ░  ███ ░  ███    ███    █ █ ░ █████  █░  █░   █ ░  █████  █░  █      │
│      ░   ░  ░░░░    ░░░    ░░░    ░░░    ░ ░   ░░░░░  ░   ░    ░    ░░░░░  ░   ░     │
│                                                                                      │
│         draw  ·  transcribe  ·  animate  ·  particles  ·  interactive ascii          │
│                                                                                      │
╰──────────────────────────────────────────────────────────────────────────────────────╯
```

# AsciiWeaver

A desktop studio for ASCII and ANSI art: draw, convert images and GIFs into text, animate, generate particle effects, and build **interactive ASCII animations** that you can export as HTML/JS, Python or C#.

![The eye follows the cursor and blinks](docs/eye.gif)

![Editor with colorful art, frames and layers](docs/hero.png)

## Features

- **Drawing:** pencil, eraser, line, rectangle, ellipse, fill, spray, shade, a half-block "pixel" pencil, gradient, dither and pattern fills, symmetry, and painting only the character, foreground or background.
- **Diagrams:** box-drawing lines that join automatically, arrows, text boxes, tables (also built from pasted CSV/TSV), and templates.
- **Selection:** rectangle and magic wand, add or subtract, move, rotate, scale, flip, and find-and-replace.
- **Transcribe:** turn images and animated GIFs into ASCII (character ramp, half-block, braille or edge modes), make big banner text, and load FIGlet fonts.
- **Animation:** layers, frames, onion skin, frame tags with loop or ping-pong, a preview window, and tweening (move, slide, fade, typewriter).
- **Particles:** fire, smoke, rain, snow, sparks, explosion, matrix rain and more. Preview them live, then bake them into frames.
- **Interactive:** "When … Do …" rules, such as an eye that follows the cursor or clickable regions. Try them in Interactive Play (F5).
- **Feature Guide:** Help → Feature Guide… explains every tool in plain English, with search and a "Try it" button; the same text shows in tooltips and the command palette.
- **Workspace:** tabs, a command palette (Ctrl+K), autosave with crash recovery, editable shortcuts, saved panel layouts, and 4 themes.
- **Export:** TXT, ANSI, HTML, PNG, GIF, APNG, sprite sheet, HTML player, terminal player, and interactive HTML/JS, Python (curses) or C#.

| Start screen | Transcribe (half-block color) |
|---|---|
| ![Start screen](docs/start.png) | ![Transcribe](docs/transcribe.png) |

| Particles | Feature Guide |
|---|---|
| ![Particles](docs/particles.png) | ![Feature Guide](docs/guide.png) |

## How interactive rules work

A rule reads **When** something happens (mouse move, hover, click, key, timer), **Do** an action (look at the cursor, follow, play a frame tag, show/hide/toggle a layer, set text, go to a frame), and the **layer** it acts on. The eye demo uses a `mouse_move` → `look_at` rule per pupil layer, a `timer` → `play_tag "blink"` rule, and a `click` → `toggle_layer` rule for the speech bubble. Open File → New from Template → eye-follows-cursor, press **F5** (a banner on the canvas confirms Play is running), and move the mouse. Esc stops. Playing never changes your drawing.

## Install and run

Tested with Python 3.14 on Linux (X11). PySide6 also runs on macOS and Windows, but those platforms are untested.

```sh
git clone https://github.com/Kokusabo/asciiweaver.git
cd asciiweaver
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
