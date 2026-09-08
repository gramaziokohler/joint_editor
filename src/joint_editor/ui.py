"""The Joint Editor's own panel.

Which elements the viewport shows, and what each one says.

`joint_editor.panel` is the mechanism - element types, state, interactions,
routes. This is the one panel this project builds out of it, and the place
every future addition goes: a Debug Value strip, a toggle for the indexed
`ref_sides`. Keeping the two apart is what makes those additions Python-only
edits in one file rather than changes to a transport.

The bridge owns one of these for its lifetime and tells it two things: about
each Run it pushed, and about where the cursor is. Pushes rather than Runs on
purpose - a Run withheld by the ghosting fuse changed nothing on screen, and
a panel that announced it would be describing geometry nobody is looking at.

The two elements differ in kind, and `show_knob` is where that shows: the
geometry readout is added once and lives as long as the bridge, while the
Knob (`joint_editor.knobs`, docs/knobs.md) comes and goes with the cursor and
must survive being dragged while it does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any

from joint_editor.panel import Panel
from joint_editor.panel import Readout

if TYPE_CHECKING:
    from collections.abc import Callable

    from joint_editor.knobs import Knob
    from joint_editor.result import RunResult

# The elements this panel can hold, named because tests and any future
# caller should reach them by the same names the renderer echoes back.
GEOMETRY = "geometry"
KNOB = "knob"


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
        # The Knob, when the cursor is on a variable that has one. Unlike
        # every other element here it comes and goes, so what it is *now* has
        # to be remembered to know whether the next one replaces it.
        self._knob: Knob | None = None

    def show_run(self, result: RunResult) -> None:
        """Report a Run that reached the viewport."""
        value, tone = _describe(result)
        self._geometry.set(value, tone)

    def show_knob(self, knob: Knob | None, on_change: Callable[[Any], None]) -> None:
        """Offer a control for the variable the cursor is on, or take the last one away.

        Taken away when the cursor moved somewhere without one.

        Three cases, and the middle one is the whole point: the same variable
        with a new value *updates* the existing element rather than replacing
        it, because a control rebuilt underneath a drag loses the drag. The
        Knob's `shape` is what "the same" means - it excludes the value, which
        changes on every tick of one.

        Under the panel's lock, so a swap is one version to a poll rather than
        two with an empty panel in between.
        """
        with self._lock:
            if knob is None:
                if self._knob is not None:
                    self.remove(KNOB)
                    self._knob = None
                return

            if self._knob is not None and self._knob.shape == knob.shape:
                knob.control.update(self[KNOB], knob.value)
                self._knob = knob
                return

            if self._knob is not None:
                self.remove(KNOB)
            self._knob = knob
            # Appended, so the Knob sits under the geometry readout: the thing
            # you are doing, below the thing that says whether it worked.
            self.add(knob.element(KNOB, on_change))
