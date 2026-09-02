"""The Joint Editor's own panel: which elements the viewport shows, and what
each one says.

`joint_editor.panel` is the mechanism - element types, state, interactions,
routes. This is the one panel this project builds out of it, and the place
every future addition goes: a Sweep `Slider`, a Debug Value strip, a toggle
for the indexed `ref_sides`. Keeping the two apart is what makes those
additions Python-only edits in one file rather than changes to a transport.

The bridge owns one of these for its lifetime and tells it about each Run it
pushed. It is told about pushes rather than Runs on purpose: a Run withheld
by the ghosting fuse changed nothing on screen, and a panel that announced
it would be describing geometry nobody is looking at.
"""

from __future__ import annotations

from .panel import Panel, Readout
from .result import RunResult

# The one element there is today. Named because tests and any future caller
# should reach it by the same name the renderer echoes back.
GEOMETRY = "geometry"


def _describe(result: RunResult) -> tuple[str, str]:
    """What the geometry readout says about a Run, as (value, tone).

    Live and Stale are the domain's own words (CONTEXT.md), so this uses them
    rather than inventing a third vocabulary for the same state. Separated
    from the panel itself because this - and not the plumbing - is the part
    with a rule in it.
    """
    beams = len(result.beams)
    if beams == 0:
        return "no geometry", "muted"

    live = sum(1 for beam in result.beams if beam.live)
    stale = beams - live
    if stale == 0:
        return f"{beams} beam{'' if beams == 1 else 's'} live", "ok"
    if live == 0:
        # Every beam ghosted: the fuse has burned through and what is on
        # screen is entirely from an older Run. A worse state than "some of
        # this is out of date", and the tone vocabulary exists to say so.
        return f"{stale} stale", "bad"
    return f"{live} live · {stale} stale", "warn"


class EditorPanel(Panel):
    """The panel the bridge installs on its viewport.

    A `Panel` subclass rather than a wrapper around one, so it can be handed
    straight to `Viewport.connect` - there is nothing about it the transport
    needs to know.
    """

    def __init__(self) -> None:
        super().__init__()
        # Whether what you are looking at is Live or Stale - a per-beam
        # property the viewport shows by ghosting but never states.
        self._geometry = self.add(
            Readout(GEOMETRY, "Geometry", value="waiting for a Run", tone="muted")
        )

    def show_run(self, result: RunResult) -> None:
        """Reports a Run that reached the viewport."""
        value, tone = _describe(result)
        self._geometry.set(value, tone)
