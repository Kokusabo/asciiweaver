"""Plain-English help text for every action (keyed by QAction objectName) and a few concept topics. No Qt.
tests/test_features.py fails when an action has no entry here, so new actions cannot be forgotten."""

_BY_CATEGORY = {
    'Drawing tools': {
        'Select (M)': 'Drag a box around part of the picture so you can move, copy, flip or change just that part.',
        'Magic Wand (W)': 'Click a cell to select every touching cell that looks the same.',
        'Pencil (B)': 'Draw by dragging. It paints the character and colors you picked.',
        'Pixel Pencil (U)': 'Draw smooth, tiny "pixels" using half-height blocks, so a cell holds two dots.',
        'Eraser (E)': 'Rub out cells by dragging over them.',
        'Line (L)': 'Drag to draw a straight line between two points.',
        'Rectangle (R)': 'Drag to draw a rectangle outline, or a filled one.',
        'Ellipse (O)': 'Drag to draw an oval or a circle.',
        'Arrow (A)': 'Draw lines made of box characters that join into neat corners, with an arrow head. Good for diagrams.',
        'Fill (G)': 'Click to pour the current character and colors into a whole area.',
        'Text (T)': 'Click, then type to write text straight onto the canvas.',
        'Text Box (Shift+T)': 'Drag out a box and type a paragraph that wraps inside it, with an optional border.',
        'Picker (I)': 'Click any cell to pick up its character and colors and draw with them.',
        'Spray (S)': 'Scatter characters randomly around the pointer, like a spray can.',
        'Shade (H)': 'Drag to make cells darker or lighter by stepping along a ramp of characters.',
        'Place Emitter (K)': 'Click the canvas to put a particle emitter, a spot that shoots out fire, snow or sparks.',
        'Swap Colors': 'Trade the text color and the background color.',
        'Default Colors': 'Go back to the plain default text and background colors.',
        'Brush Smaller': 'Make the brush one cell smaller.',
        'Brush Bigger': 'Make the brush one cell bigger.',
    },
    'File': {
        'New': 'Start a new, empty drawing and choose its size.',
        'New from Template': 'Start from a ready-made example, such as a flowchart or the eye that follows your mouse.',
        'New Window': 'Open a second AsciiWeaver window.',
        'Open': 'Open a saved drawing, or a plain text or ANSI file.',
        'Save': 'Save your work to a file so you can come back to it.',
        'Save As': 'Save your work under a new name or in a new place.',
        'Start Screen': 'Go back to the welcome screen with recent files and quick starts.',
        'Quit': 'Close AsciiWeaver. It asks first if you have unsaved work.',
    },
    'Export': {
        'Plain Text': 'Save the picture as a simple text file with no colors.',
        'ANSI': 'Save the picture with its colors as a text file that terminals can show.',
        'HTML': 'Save the picture as a web page that keeps the colors.',
        'PNG Image': 'Save the picture as an image file you can share anywhere.',
        'Animated GIF': 'Save the animation as a GIF that plays in chats and web pages.',
        'Animated PNG (APNG)': 'Save the animation as a PNG that moves, with better colors than GIF.',
        'Sprite Sheet': 'Save every frame side by side in one image, handy for games.',
        'HTML Player': 'Save the animation as a self-playing web page.',
        'Terminal Player (.py)': 'Save the animation as a small Python program that plays in a terminal.',
        'Frames as TXT': 'Save each frame as its own text file.',
        'HTML / JavaScript': 'Save an interactive web page where your rules react to the mouse and clicks. Put it on any website.',
        'Python (curses)': 'Save an interactive program for the terminal. It reacts to the mouse.',
        'C# console': 'Save an interactive C# console program. The arrow keys act as the mouse.',
    },
    'Edit': {
        'Undo': 'Take back your last change.',
        'Redo': 'Put back a change you just undid.',
        'Cut': 'Remove the selected part and keep a copy to paste somewhere else.',
        'Copy': 'Keep a copy of the selected part so you can paste it.',
        'Paste': 'Drop what you copied onto the canvas. You can move it before it sticks.',
        'Delete': 'Clear the selected part.',
        'Replace': 'Find one character and swap it for another, everywhere or only in the selection.',
        'Replace Color': 'Swap one color for another across the picture.',
        'Colorize Selection': 'Paint the selected part with a color or a gradient.',
        'Fill Selection': 'Fill the selected part with the current character and colors.',
        'Pattern Fill': 'Fill the selected part with a repeating pattern, such as dots or stripes.',
        'Command Palette': 'Press Ctrl+K and type a few words to find and run any command.',
        'Preferences': 'Change defaults such as the canvas size, font and autosave.',
        'Keyboard Shortcuts Editor': 'Pick your own keys for any command.',
        'Symmetry X': 'Mirror everything you draw left to right, great for faces and patterns.',
        'Symmetry Y': 'Mirror everything you draw top to bottom.',
    },
    'Selection': {
        'Select All': 'Select the whole canvas.',
        'Deselect': 'Clear the selection.',
        'Flip Horizontal': 'Mirror the selected part left to right.',
        'Flip Vertical': 'Mirror the selected part upside down.',
        'Select Same Char': 'Select every cell that has the same character as the one you picked.',
        'Select Same Color': 'Select every cell that has the same color as the one you picked.',
        'Rotate 90° CW': 'Turn the selected part a quarter turn clockwise.',
        'Rotate 90° CCW': 'Turn the selected part a quarter turn counter-clockwise.',
        'Scale': 'Make the selected part bigger or smaller.',
        'Use Selection as Brush': 'Turn the selected part into a brush you can stamp by clicking.',
        'Clear Brush': 'Go back to drawing with the normal single-character brush.',
        'Save Selection as Stamp': 'Keep the selected part in the Stamps panel so you can reuse it later.',
    },
    'View': {
        'Zoom In': 'Make the canvas bigger on screen.',
        'Zoom Out': 'Make the canvas smaller on screen.',
        'Actual Size': 'Show the canvas at normal size.',
        'Zoom to Fit': 'Zoom so the whole canvas fits in the window.',
        'Rulers': 'Show or hide the rulers along the canvas edges.',
        'Grid': 'Show or hide the grid lines between cells.',
        'Onion Skin': 'Show the neighboring frames faintly, so you can line up an animation.',
        'Canvas Font': 'Choose the font used to draw the canvas.',
        'Save Layout As': 'Remember where your panels are, under a name you choose.',
        'Delete Layout': 'Forget a saved panel layout.',
    },
    'Themes': {
        'Midnight': 'A dark blue color scheme for the whole app.',
        'Phosphor': 'A green-on-black color scheme like an old terminal.',
        'Synthwave': 'A neon purple and pink color scheme.',
        'Paper': 'A light color scheme.',
    },
    'Canvas': {
        'Resize': 'Change the canvas size and choose which side grows or shrinks.',
        'Crop to Selection': 'Cut the canvas down to just the selected part.',
        'Clear Layer': 'Empty the current layer. The other layers stay.',
    },
    'Layers': {
        'Add Layer': 'Add a transparent sheet on top. Draw on it without touching what is below.',
        'Duplicate Layer': 'Make a copy of the current layer.',
        'Delete Layer': 'Remove the current layer.',
        'Merge Down': 'Join the current layer into the one below it.',
        'Move Up': 'Bring the current layer in front of the one above.',
        'Move Down': 'Send the current layer behind the one below.',
        'Rename': 'Give the current layer a new name. Rules find layers by name.',
    },
    'Animation': {
        'Add Frame': 'Add a new, empty frame to the animation.',
        'Duplicate Frame': 'Copy the current frame, a quick way to start the next step of a movement.',
        'Delete Frame': 'Remove the current frame.',
        'Move Frame Left': 'Make the current frame play earlier.',
        'Move Frame Right': 'Make the current frame play later.',
        'Previous Frame': 'Go back one frame.',
        'Next Frame': 'Go forward one frame.',
        'Play / Pause': 'Play the animation on the canvas, or stop it.',
        'Tween': 'Fill in the frames between two poses automatically, to move, slide, fade or type text.',
        'Preview Window': 'Open a small floating window that plays the animation.',
    },
    'Interactive': {
        'Interactive Play': 'Try your rules for real: move the mouse, click and press keys. Esc stops.',
    },
    'Transcribe': {
        'Text Box': 'Type a paragraph inside a box on the canvas.',
        'Image / GIF → ASCII': 'Turn a photo or an animated GIF into text art, with colors if you like.',
        'Banner Text': 'Turn a word into big letters, using one of many fonts.',
        'Table': 'Draw a table with neat borders and type into its cells.',
        'Paste CSV/TSV as Table': 'Turn spreadsheet data from your clipboard into a bordered table.',
    },
    'Particles': {
        'Particles Panel': 'Open the panel where you tune fire, snow, rain, sparks and other effects.',
        'Add Emitter': 'Add a new particle emitter, using a ready-made preset.',
        'Place Emitter': 'Click the canvas to choose where an emitter sits.',
        'Preview Play / Stop': 'Watch the particles move live, or stop the preview.',
        'Bake': 'Turn the running particle effect into ordinary frames you can edit and export.',
    },
    'Help': {
        'Keyboard Shortcuts': 'See every keyboard shortcut in one list.',
        'Feature Guide': 'Browse a plain-English explanation of every feature, with a Try it button.',
        'About': 'Show what AsciiWeaver is.',
    },
}

GUIDE = {name: (cat, text) for cat, items in _BY_CATEGORY.items() for name, text in items.items()}

TOPICS = {
    'How rules work': (
        'A rule says: WHEN something happens, DO something to a layer. Open the Rules panel, press Add, and pick a trigger '
        '(the mouse moves, a click, a timer, a key), an action, and the layer it acts on.\n\n'
        'Example, the eye demo: WHEN the mouse moves, DO look_at on the layer PupilL. The pupil slides toward your cursor, '
        'but never farther than 2 cells, so it stays inside the eye. A timer rule plays the frame tag "blink" every 3.5 '
        'seconds, and a click rule shows or hides the speech bubble layer.\n\n'
        'To show a layer only while the mouse is over an area, use two rules: "mouse enters -> show" and "mouse leaves -> hide" '
        'on the same area. Showing a layer that is already visible changes nothing, so hide it first (eye icon in Layers).\n\n'
        'Rules only run in Interactive Play (F5) and in the interactive exports. Your drawing is never changed by playing.'),
    'Layers': (
        'Layers are transparent sheets stacked on top of each other. Draw the background on one, a character on another, '
        'and move or hide them separately. Empty cells let the layers below show through. Rules find layers by name, so '
        'give them clear names.'),
    'Frames and tags': (
        'A frame is one picture in an animation; the Timeline shows them in order, each with its own length in '
        'milliseconds. A tag gives a name to a run of frames, for example "blink" for frames 2 to 5. Tags can loop or '
        'ping-pong, can be exported on their own, and rules can play them.'),
    'Exporting for websites': (
        'Use File, Export, HTML for a still picture, HTML Player for a self-playing animation, or '
        'Interactive, HTML / JavaScript for a page that reacts to the mouse using your rules. Each is a single .html '
        'file with no dependencies: upload it, or paste it into a page of your site.'),
}


def entry(name):
    """(category, text) for an action objectName; a neutral fallback so callers never fail."""
    return GUIDE.get(name, ('Other', ''))
