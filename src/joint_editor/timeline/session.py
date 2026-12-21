"""Which timeline the bridge is showing: the open module's design, and what is selected in it.

The module's text is the only copy of the joint (ADR-0020). Every message
from the editor brings it, and `follow` reads the design back out of it; an
edit in the panels answers with the text to put in its place. What is held
here is only what the file has no room for: the selected step and beam, the
designs Undo goes back to, and which modules are looked at in expert mode.

No geometry and no threads: the bridge (`joint_editor.server`) runs what this
says to run, and draws it.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from typing import Any

from joint_editor.timeline.codegen import generate
from joint_editor.timeline.edits import EDITS
from joint_editor.timeline.edits import EditError
from joint_editor.timeline.edits import edited
from joint_editor.timeline.source import carried
from joint_editor.timeline.source import design_in
from joint_editor.timeline.source import untouched

# How many edits Undo goes back.
HISTORY = 100

# What a module is to the panels: a timeline, one changed by hand since, or code that never had one.
TIMELINE = "timeline"
LOCKED = "locked"
CODE = "code"


@dataclass
class _History:
    """The designs of one module before and after the one it has now."""

    undo: list[dict] = field(default_factory=list)
    redo: list[dict] = field(default_factory=list)
    # The key of the last edit, if it merges with the next: a slider drag is one step back.
    merging: str | None = None


class TimelineSession:
    """The timeline of whichever module the editor is on."""

    def __init__(self) -> None:
        self.mode = CODE
        self.design: dict | None = None
        self.selected: str | None = None
        # The role of the beam clicked in the view: the one a new step is for.
        self.beam: str | None = None
        # Which modules are shown as code though they may be timelines (ADR-0022).
        self._expert: set[str | None] = set()
        self._module: str | None = None
        self._source: str | None = None
        self._histories: dict[str, _History] = {}

    @property
    def active(self) -> bool:
        """Whether the open module is a timeline the panels can edit, and is shown as one."""
        return self.mode == TIMELINE and not self.expert

    @property
    def expert(self) -> bool:
        """Whether the open module was put in expert mode: its code is worked on, as if it had no timeline."""
        return self._module in self._expert

    @property
    def history(self) -> _History:
        """The open module's history."""
        return self._histories.setdefault(self._module or "", _History())

    def follow(self, module_path: str, source: str) -> None:
        """Take `source` as what the module at `module_path` now says."""
        if module_path == self._module and source == self._source:
            return
        if module_path != self._module:
            self.design, self.selected, self.beam = None, None, None
        self._module, self._source = module_path, source

        design = design_in(source)
        if design is None:
            # Mid-keystroke the whole file is unreadable, its design included: that is a hand
            # edit like any other, and the design it had is still the one to go back to.
            self.mode = LOCKED if self.design is not None and "JOINT_DESIGN" in source else CODE
            return
        self.design = design
        self.mode = TIMELINE if untouched(source, design) else LOCKED
        if not any(step["id"] == self.selected for step in design["steps"]):
            self.selected = None
        if self.beam not in design["roles"]:
            self.beam = None

    def run_source(self, source: str) -> str:
        """What to Run for `source`: itself, or only its steps before the marker where the timeline is rolled back."""
        if not self.active or self.design is None or self.design.get("marker") is None:
            return source
        return generate(self.design, until_marker=True).source

    def edit(self, action: str, data: dict[str, Any]) -> str | None:
        """The module's text after an action in the panels; `None` if it changes nothing.

        Raises
        ------
        EditError
            If the design does not allow the action.
        """
        if self.design is None or not (self.active or action in ("expert", "back_to_timeline")):
            return None
        history = self.history
        if action in ("expert", "back_to_timeline"):
            return self._switch(action, drop=bool(data.get("drop")))
        if action in ("undo", "redo"):
            designs, target = (history.undo, history.redo) if action == "undo" else (history.redo, history.undo)
            if not designs:
                return None
            target.append(self.design)
            history.merging = None
            return generate(designs.pop()).source

        after, added = edited(self.design, action, data, self.selected)
        source = generate(after).source
        if design_in(source) is None:
            # Written out, it could not be read back, and the timeline would be gone with it.
            message = "that does not make valid Python, so it was not done"
            raise EditError(message)
        merge = data.get("merge")
        if after != self.design:
            if merge is None or merge != history.merging or not history.undo:
                history.undo.append(self.design)
                del history.undo[:-HISTORY]
            history.redo.clear()
        history.merging = merge
        self.selected = added or self.selected
        if after == self.design:
            return None
        # Ahead of the text it comes back in, so that `selected` already names a step of it.
        self.design = after
        return source

    def _switch(self, action: str, *, drop: bool) -> str | None:
        """Go into expert mode, or out of it (ADR-0022): with the numbers changed in the code, or `drop` all changes."""
        if action == "expert":
            self._expert.add(self._module)
            return None
        before = self.design
        if before is None or self.mode == TIMELINE:
            self._expert.discard(self._module)
            return None
        after = before if drop else carried(self._source or "", before)
        if after is None:
            message = "Only changed numbers can go back to no-code mode, and there is more than that in your code."
            raise EditError(message)
        if after != before:
            self.history.undo.append(before)
            self.history.redo.clear()
            self.history.merging = None
        self._expert.discard(self._module)
        self.design = after
        return generate(after).source

    def lines(self) -> tuple[int, int] | None:
        """The selected step's lines in the module, 1-based and inclusive."""
        if not self.active or self.design is None or self.selected is None:
            return None
        return generate(self.design).lines.get(self.selected)

    def state(self) -> dict[str, Any]:
        """The panels' half of the state: what the design is, as opposed to what it came to (`view`)."""
        history = self.history
        return {
            "mode": self.mode,
            "expert": self.expert,
            "design": self.design if self.active else None,
            "selected": self.selected,
            "beam": self.beam if self.active else None,
            "canUndo": self.active and bool(history.undo),
            "canRedo": self.active and bool(history.redo),
        }


def handles(action: str) -> bool:
    """Whether `action` is one that changes the design, and so `TimelineSession.edit`'s."""
    return action in EDITS or action in ("undo", "redo", "expert", "back_to_timeline")
