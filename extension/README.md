# Joint Editor

A VS Code extension for writing new `compas_timber` joints, with a live loop:
you edit the Python file, and the beam geometry it produces redraws in a
browser viewport as you type.

## Before it can do anything

Nothing. The Runs happen in a Python process the extension starts, and the
first time you open a Joint Module it sets up the environment for that
itself: it fetches [uv](https://docs.astral.sh/uv/), and with it Python and a
pinned `compas_timber`, into its own storage. That needs the network and a
few minutes, once. To do it ahead of time - before a workshop, or before going
offline - run **Joint Editor: Install Python Environment** from the Command
Palette. The status bar then always says which `compas_timber`
your joints run against.

Working on `compas_timber` itself, and want your own checkout to be the one
that runs? Set `jointEditor.environment` to `custom` and point
`jointEditor.pythonPath` at an interpreter that has it and `joint_editor`
installed. The extension never installs into that one.

## Then

**Joint Editor: New Joint from Starter** writes a `my_joint.py` that already
runs, with its `my_joint.fixture.json` beside it, and opens it. Or open any
Python file that defines a `Joint` subclass - one of `compas_timber`'s own
included - and start typing: without a Fixture of its own it runs against a
stock L, T or X one, picked by its `SUPPORTED_TOPOLOGY`. The viewport opens in a tab next to the code after the first Run;
**Joint Editor: Open Viewport** reopens it, and **Joint Editor: Show Log**
is where both halves of the loop write.

Full docs — what a Fixture is, what the viewport's UI can do, how to drag a
value or probe one — are at <https://gramaziokohler.github.io/joint_editor/>.
