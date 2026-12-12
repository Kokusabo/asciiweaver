# Developer notes

These notes are for contributors and coding agents picking up the project. The user-facing docs are in `README.md`.

## Layout

The core modules have no Qt imports, so their tests run without a display:

| Module | Contents |
|---|---|
| `model.py` | `Grid`, `Layer`, `Frame`, `Tag`, `Document`, `composite()`, palettes |
| `draw.py` | Shapes, flood fill, box-drawing auto-join, mirror/rotate maps, text layout, fills |
| `convert.py` | Image and GIF → cells, banner font, FIGlet `.flf` parser |
| `particles.py` | Emitters, simulation, bake |
| `animate.py` | Tweens and tag sequences |
| `interact.py` | Interactive rules: `Runtime`, `explain()` |
| `interact_export.py` | HTML/JS, Python (curses) and C# runtimes |
| `fileio.py` | `.astudio` (gzip JSON, format v2; v1 still loads), TXT, ANSI, HTML, players |
| `table.py`, `palettes.py`, `stamps.py`, `guide.py` | Tables, palettes and `.gpl` files, stamps, feature-guide text |

The Qt layer:

| Module | Contents |
|---|---|
| `editor.py` | `Editor` and `Session`, one per tab; undo through `QUndoGroup` |
| `tools.py` | Canvas tools |
| `canvas.py` | Rendering, input, pick mode, Interactive Play |
| `panels.py` | Dock panels |
| `dialogs.py` | Dialogs |
| `start.py` | Start screen |
| `theme.py` | 4 themes and glyph icons |
| `window.py` | `MainWindow`: menus, actions, tabs, autosave, exports |

The launcher is `./ascii-studio`. The app was renamed to AsciiWeaver, but internal names stay `ascii-studio`/`ascii_studio`: the package, the settings folder and the `.astudio` format id. Keep them, so existing user files and settings keep working.

## Rules for changes

- **Undo.** Cell edits go `Editor.begin()` → `put()` → `end()`, which records a `CellsCommand`. Structural changes go through `Editor.doc_op(name, fn)`, which records a `DocCommand`.
- **Untrusted input.** Every file loader is a trust boundary: validate, raise `ValueError`, cap sizes, never use pickle or eval. This covers `.astudio`, ANSI, `.flf`, images, `.gpl`, stamps, templates and autosaves.
- **Exports.** User text is embedded as escaped JSON (`repr(json.dumps(...))`, and `</` is escaped in HTML). There are injection tests for all 3 interactive exporters.
- **Rule parity.** A new rule trigger or action must be added to `interact.py` **and** all 3 runtimes in `interact_export.py`. There are parity tests for Python and node.
- **Guide coverage.** Every `QAction` needs an entry in `guide.py`; a test enforces this.

## Tests

Run each file on its own with a time limit:

```sh
for f in test_core test_gui_smoke test_features test_workspace; do timeout 150 .venv/bin/python -m unittest tests.$f; done
```

- **GUI tests run offscreen** (`QT_QPA_PLATFORM=offscreen`) and point `XDG_CONFIG_HOME`, `XDG_STATE_HOME` and `XDG_DATA_HOME` at temp dirs.
- **Patch every modal dialog** in tests (`QMessageBox`, `QInputDialog`, `QFileDialog`, custom `.exec()`), or the run hangs.
- **Offscreen is not X11.** Hiding a modal dialog ends `exec()` on X11 but not offscreen; that is how the "Pick on canvas" bug slipped through. Check dialog and focus flows on a real display (`DISPLAY=:0`) when you can. Cloud sessions have no display, so they can only run the offscreen tests.

## Open items

- **C# export:** never compiled, because no `dotnet` was available.
- **Python terminal export:** a `leave` rule can't fire when the mouse exits the terminal.
- **Not built:** editable shape objects (cut), video import (needs ffmpeg), FIGlet smushing.

## Publishing

- The repo is `github.com/Kokusabo/asciiweaver`, branch `main`.
- Commits use the GitHub no-reply email, because the author's email is private.
