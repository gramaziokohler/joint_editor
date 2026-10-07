# Joint Editor

A VS Code extension for writing new `compas_timber` joints, with a live loop:
you edit the Python file, and the beam geometry it produces redraws in a
browser viewport as you type.

## Before it can do anything

The extension is the thin half. The Runs happen in a Python process it
spawns from the interpreter you have selected, so `joint_editor` has to be
installed *there* — next to the `compas_timber` you're developing against,
which is the whole point of running in your interpreter rather than one of
ours.

You don't have to go and do that yourself. Open a Joint Module with an
interpreter that lacks it and the extension offers to install it, from
wheels it carries; **Joint Editor: Install the Python Half into the Selected
Interpreter** does the same thing on demand. Either way it installs into the
interpreter VS Code has selected — the Python extension picks that, or
`jointEditor.pythonPath` names it outright.

The install needs the network and `git`: most of what it pulls is
`compas_timber`, which comes from git rather than PyPI.

## Then

**Joint Editor: New Joint from Starter** writes a `my_joint.py` that already
runs, with its `my_joint.fixture.json` beside it, and opens it. Or open any
Python file that defines a `Joint` subclass - one of `compas_timber`'s own
included - and start typing: without a Fixture of its own it runs against a
stock L, T or X one, picked by its `SUPPORTED_TOPOLOGY`. The viewport opens in a tab next to the code after the first Run;
**Joint Editor: Open Viewport** reopens it, and **Joint Editor: Show Log**
is where both halves of the loop write.

Full docs — what a Fixture is, what the viewport's UI can do, how to drag a
value or probe one — live in the repository's own README.
