"""Pays a fresh Environment's first-import cost while it is being built (ADR-0016).

The first process to import from a newly built environment is slow, for
reasons that have nothing to do with this tool: bytecode nobody has compiled
yet, and macOS checking every native library the first time it is loaded
from a new file - OCCT above all. Measured on 2026-10-07 in a fresh Managed
Environment: the bridge's imports took 9 s and the Worker's first Run 20 s,
against 0.5 s and 0.3 s the second time. Left alone, all of that lands on
the first Joint Module the developer opens, with nothing on screen to say
why the viewport is not there yet.

So the build ends by doing one of everything a session does - the bridge's
imports, then a Run of the Starter against its own Fixture, which is what
loads OCCT - behind the progress notification that is already showing.
Nothing it produces is kept: a Run is pure (ADR-0002), and the cost being
paid is per file on disk, not per process, so a later bridge and Worker both
benefit.

Run as `python -m joint_editor.warm`.
"""

from __future__ import annotations

import sys
from importlib import resources
from typing import TYPE_CHECKING

import joint_editor.server  # noqa: F401 - imported for what it loads: everything the bridge does
from joint_editor.fixture import Fixture
from joint_editor.run import run

if TYPE_CHECKING:
    from joint_editor.result import RunResult

STARTER_MODULE = "t_butt.py"
STARTER_FIXTURE = "t_butt.fixture.json"


def warm() -> RunResult:
    """Runs the Starter once, so the next process to do it finds everything already loaded once.

    Returns
    -------
    The Run's result - of no use to anyone but a test checking that the
    Run got as far as geometry, which is the part that loads OCCT.
    """
    starters = resources.files("joint_editor") / "starters"
    source = (starters / STARTER_MODULE).read_text(encoding="utf-8")
    with resources.as_file(starters / STARTER_FIXTURE) as path:
        fixture = Fixture.from_json(path)
    return run(source, fixture, filename=STARTER_MODULE)


def main() -> int:
    """Warms the environment this interpreter belongs to.

    Returns
    -------
    The process exit status.
    """
    warm()
    return 0


if __name__ == "__main__":
    sys.exit(main())
