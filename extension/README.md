# Joint Editor

A VS Code extension for writing new `compas_timber` joints, with a live loop:
you edit the Python file, and the beam geometry it produces redraws in a
browser viewport as you type.

## Before it can do anything

The extension is the thin half. The Runs happen in a Python process it
spawns, so the interpreter you select must have `joint_editor` installed —
along with the `compas_timber` you're developing against:

```bash
uv pip install /path/to/joint_editor   # or: pip install -e .
```

Point the extension at that interpreter either by selecting it with the
Python extension, or by setting `jointEditor.pythonPath` outright.

## Then

Open a `my_joint.py` with a `my_joint.fixture.json` beside it, and start
typing. The viewport opens in a tab next to the code after the first Run;
**Joint Editor: Open Viewport** reopens it, and **Joint Editor: Show Log**
is where both halves of the loop write.

Full docs — what a Fixture is, what the viewport's UI can do, how to drag a
value or probe one — live in the repository's own README.
