"""The mechanism for putting our own UI on the viewport, described in Python.

How to add a control, and what not to break doing it: `docs/panel.md`.

`joint_editor.frontend` buys the *page*: our stylesheet and our script,
loaded same-origin with the `compas_threejs` app. This module is what that
page renders. `joint_editor.ui` is what this project actually puts in it -
mechanism here, policy there.

The overlay in the browser is a renderer and nothing else: it asks what
elements exist, draws them, and posts back what the developer did to one.
Every decision about what an element *means* stays here, on the same side as
the Worker and the ghosting fuse - the same split ADR-0005 draws for the VS
Code extension, for the same reason. A new element *type* is a class here
plus a renderer in `overlay/overlay.js`; a new *use* of an existing type is
Python only, and that is the case this is built to make cheap.

Two channels, both plain HTTP on the viewer's own port (`install`):

- `GET STATE_URL` - the whole panel. The overlay polls it and re-renders only
  when `version` changes.
- `POST EVENT_URL` - `{"id": ..., "value": ...}` from an interaction. Runs
  that element's handler and answers with the resulting state, so a renderer
  learns the authoritative value immediately rather than a poll later.

Polling rather than a push socket because the viewer's own websocket speaks
`compas_threejs`'s protocol and is not ours to extend, and because a second
socket is the thing most likely to fail in the VS Code Simple Browser, where
this has to work. The cost is that a change made in Python takes up to one
poll interval to show; nothing here needs better than that. Note the cost is
one-directional: an *interaction* is not polled, so dragging a `Slider`
reaches Python at once - which is what makes a Sweep viable on this
transport even though a Sweep is what would eventually want a real push
channel for the other direction.

Why not `compas_threejs.ui` (ADR-0012): its six widget types are inputs, and
the frontend appends them to its own bar with no update-in-place, no
removal, and no say in placement. A `Readout` has no expression there at all.
"""

from __future__ import annotations

import builtins
import logging
import threading
from abc import ABC
from abc import abstractmethod
from contextlib import nullcontext
from typing import TYPE_CHECKING
from typing import Any
from typing import TypeVar

from fastapi import HTTPException

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

logger = logging.getLogger(__name__)

# Both are ordinary API routes rather than static mounts, so unlike the asset
# mount in `joint_editor.frontend` they may nest without shadowing anything.
# They stay clear of that mount's path all the same, so a reader does not
# have to know which of the two kinds a path is to know what answers it.
STATE_URL = "/joint-editor/panel"
EVENT_URL = "/joint-editor/panel/event"

# A panel not yet added to anything still has to accept `set()`, and has no
# lock to take. Reusable and reentrant, which is what this needs.
_UNHELD = nullcontext()


# The group an element is in unless `Panel.add` says otherwise.
MAIN_GROUP = "main"

# Where on the viewport a group is drawn. The renderer has one container per
# slot (`overlay.js`), and draws a type differently where the slot needs it -
# a toggle is an icon button in the toolbar and a checkbox in the card.
SLOTS = ("toolbar", "status", "card")


class Group:
    """Where a group of elements is drawn, and what the card heads it with.

    `title` and `detail` are only drawn in the card: the title as the
    section's heading, the detail as a chip beside it ("line 119").
    """

    def __init__(self, name: str, slot: str = "card", title: str | None = None) -> None:
        if slot not in SLOTS:
            message = f"unknown slot {slot!r}, expected one of {SLOTS}"
            raise ValueError(message)
        self.name = name
        self.slot = slot
        self.title = title
        self.detail: str | None = None

    def as_dict(self) -> dict:
        """The group as the renderer sees it; absent fields are left out."""
        extra = {key: value for key, value in (("title", self.title), ("detail", self.detail)) if value is not None}
        return {"name": self.name, "slot": self.slot, **extra}


class Element(ABC):
    """One thing in the panel, identified by an id the renderer echoes back.

    Subclasses supply `TYPE` - which renderer draws it - and `props()`, the
    fields that renderer needs. `id` and `label` are common to all of them
    and composed in here, so a new type is a small class rather than a
    repeat of the envelope.
    """

    TYPE: str

    def __init__(self, id: str, label: str) -> None:
        self.id = id
        self.label = label
        # Set by `Panel.add`. Until then this element has no version to bump,
        # which is what lets one be configured before it is added.
        self._panel: Panel | None = None
        # Which group this is drawn in (`Panel.add`), and so which slot.
        # Elements in one group stay in declaration order.
        self.group = MAIN_GROUP

    @abstractmethod
    def props(self) -> dict:
        """The type-specific half of what the renderer needs."""

    def as_dict(self) -> dict:
        """Represent this element and its current value as the renderer sees it."""
        grouped = {} if self.group == MAIN_GROUP else {"group": self.group}
        return {"type": self.TYPE, "id": self.id, "label": self.label, **grouped, **self.props()}

    def handle(self, value: Any) -> None:  # noqa: B027 - output-only elements ignore interactions
        """Apply an interaction from the renderer.

        Output-only elements ignore it, which is why this is not abstract.
        """

    def _set(self, **fields: Any) -> None:
        """Apply changed fields and mark the panel changed.

        Both under the panel's lock, so a poll arriving mid-update sees the
        old element or the new one and never half of each. A no-op change
        does not bump the version: a renderer re-posting the value it already
        holds must not cost every other renderer a re-render, and must not
        yank focus out of a control someone is still using.
        """
        panel = self._panel
        with panel._lock if panel is not None else _UNHELD:
            if all(getattr(self, name) == value for name, value in fields.items()):
                return
            for name, value in fields.items():
                setattr(self, name, value)
            if panel is not None:
                panel._bump()


class Readout(Element):
    """Output only: a line of text with a tone, for state the developer cannot set.

    `tone` is a name, not a colour - what "warn" looks like is the
    stylesheet's business.
    """

    TYPE = "readout"
    TONES = ("ok", "warn", "bad", "muted")

    def __init__(
        self,
        id: str,
        label: str,
        value: str = "",
        tone: str = "muted",
        *,
        icon: str | None = None,
        mono: str | None = None,
    ) -> None:
        super().__init__(id, label)
        self._check_tone(tone)
        self.value = value
        self.tone = tone
        # Drawn instead of the tone dot where the slot has room for an icon.
        self.icon = icon
        # Which of the two texts is a Python name - "label" or "value" - and
        # so set in mono. In the status bar a readout shows its value with
        # the label as a tooltip, unless the label is that name.
        self.mono = mono

    @classmethod
    def _check_tone(cls, tone: str) -> None:
        if tone not in cls.TONES:
            message = f"unknown tone {tone!r}, expected one of {cls.TONES}"
            raise ValueError(message)

    def set(self, value: str, tone: str | None = None) -> None:
        """Set the text, and the tone when one is given.

        Omitting the tone keeps the current one rather than resetting it, so
        a caller updating only the number does not have to restate what the
        number means.
        """
        if tone is not None:
            self._check_tone(tone)
        self._set(value=str(value), tone=self.tone if tone is None else tone)

    def props(self) -> dict:
        """The text and its tone, and how to draw them when that was said."""
        extra = {key: value for key, value in (("icon", self.icon), ("mono", self.mono)) if value is not None}
        return {"value": self.value, "tone": self.tone, **extra}


class Toggle(Element):
    """A boolean the developer can flip.

    `on_change` is called with the new value, and only when the value
    actually changes - a renderer that re-posts the state it already has
    should not re-run anything.
    """

    TYPE = "toggle"

    def __init__(
        self,
        id: str,
        label: str,
        *,
        value: bool = True,
        on_change: Callable[[bool], None] | None = None,
        icon: str | None = None,
    ) -> None:
        super().__init__(id, label)
        self.value = value
        self._on_change = on_change
        # A name from the renderer's own icon set, drawn where the slot
        # wants an icon; one it doesn't know falls back to the label.
        self.icon = icon

    def set(self, value: bool) -> None:  # noqa: FBT001 - the bool is the value, not a flag
        """Set the value from Python, without calling `on_change`.

        That handler is what an *interaction* means, and code that just set
        the value already knows it did.
        """
        self._set(value=bool(value))

    def handle(self, value: Any) -> None:
        """Flip to `value`, calling `on_change` only if that actually changed it."""
        before = self.value
        self._set(value=bool(value))
        if self.value != before and self._on_change is not None:
            self._on_change(self.value)

    def props(self) -> dict:
        """The current state of the toggle, and its icon when it has one."""
        return {"value": self.value, **({"icon": self.icon} if self.icon else {})}


class Slider(Element):
    """A number the developer can drag - the Sweep affordance (CONTEXT.md).

    `step` is passed to the renderer as a hint and is deliberately not
    enforced here: a renderer is free to send any value in range, and a
    handler that cares about the grid should quantize it. What *is* enforced
    is the range, because a handler receiving a value it never offered is a
    bug that surfaces far from here.
    """

    TYPE = "slider"

    def __init__(
        self,
        id: str,
        label: str,
        min: float,
        max: float,
        step: float = 0.01,
        value: float | None = None,
        on_change: Callable[[float], None] | None = None,
    ) -> None:
        super().__init__(id, label)
        if not max > min:
            message = f"slider {id!r} needs max > min, got min={min} max={max}"
            raise ValueError(message)
        self.min = float(min)
        self.max = float(max)
        self.step = float(step)
        self.value = self.min if value is None else self._clamped(value)
        self._on_change = on_change

    def _clamped(self, value: Any) -> float:
        return min(self.max, max(self.min, float(value)))

    def set(self, value: float) -> None:
        """Move the slider from Python, clamped to its range and without calling `on_change`."""
        self._set(value=self._clamped(value))

    def reshape(self, min: float, max: float, step: float) -> None:
        """Give the slider a new range and grid, keeping its value where the new range allows."""
        if not max > min:
            message = f"slider {self.id!r} needs max > min, got min={min} max={max}"
            raise ValueError(message)
        value = builtins.min(float(max), builtins.max(float(min), self.value))
        self._set(min=float(min), max=float(max), step=float(step), value=value)

    def handle(self, value: Any) -> None:
        """Move the slider to `value`, calling `on_change` only if that changed it."""
        before = self.value
        # An out-of-range value is clamped rather than refused, and the clamp
        # changes the version - which is how the renderer finds out its
        # control moved somewhere the panel would not follow.
        self._set(value=self._clamped(value))
        if self.value != before and self._on_change is not None:
            self._on_change(self.value)

    def props(self) -> dict:
        """The slider's range, grid and current position."""
        return {"min": self.min, "max": self.max, "step": self.step, "value": self.value}


class Choice(Element):
    """One of a few named options, all shown at once - a segmented control.

    Like `Toggle`, `on_change` fires only on an actual change. A value that
    is not one of the options is refused rather than clamped: there is no
    nearest option to a name the panel never offered.
    """

    TYPE = "choice"

    def __init__(
        self,
        id: str,
        label: str,
        options: Sequence[str],
        *,
        value: str | None = None,
        on_change: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(id, label)
        self.options = tuple(options)
        if not self.options:
            message = f"choice {id!r} needs at least one option"
            raise ValueError(message)
        self.value = self.options[0] if value is None else self._checked(value)
        self._on_change = on_change

    def _checked(self, value: Any) -> str:
        if value not in self.options:
            message = f"choice {self.id!r} has no option {value!r}, expected one of {self.options}"
            raise ValueError(message)
        return str(value)

    def set(self, value: str) -> None:
        """Select `value` from Python, without calling `on_change`."""
        self._set(value=self._checked(value))

    def handle(self, value: Any) -> None:
        """Select `value`, calling `on_change` only if that changed it."""
        before = self.value
        self._set(value=self._checked(value))
        if self.value != before and self._on_change is not None:
            self._on_change(self.value)

    def props(self) -> dict:
        """The options, in order, and which one is selected."""
        return {"options": list(self.options), "value": self.value}


class Button(Element):
    """A press, with no state of its own.

    Which is why pressing one never changes `Panel.version`. Anything it
    wants to say back it says by changing some other element.
    """

    TYPE = "button"

    def __init__(self, id: str, label: str, on_press: Callable[[], None] | None = None) -> None:
        super().__init__(id, label)
        self._on_press = on_press

    def handle(self, value: Any) -> None:  # noqa: ARG002 - a press carries no value
        """Run the press handler. A button has no value, so `value` is ignored."""
        if self._on_press is not None:
            self._on_press()

    def props(self) -> dict:
        """Nothing: a button has no state to render."""
        return {}


E = TypeVar("E", bound=Element)


class UnknownElementError(KeyError):
    """Raised for an interaction naming an element this panel does not have.

    Its own type rather than a bare `KeyError` because a handler's *own* bug
    is very often a `KeyError` - a dict lookup that missed - and the endpoint
    has to tell the two apart. Catching `KeyError` there would report a real
    handler bug as "no such element", which is both the wrong status and a
    log line pointing at the wrong thing entirely. Still a `KeyError`
    subclass, so callers that catch that keep working.
    """


class Panel:
    """The elements the overlay renders, in the order they were added.

    `version` is what makes polling cheap: it changes whenever any element
    does, so the renderer can skip a re-render - and skip stealing focus from
    a control mid-interaction - when nothing has.

    Interactions arrive on the server's thread while Runs are being pushed
    from the bridge's, so the lock covers reading and mutating the element
    set. It does *not* extend into whatever a handler then does to the
    viewport; a handler that talks to the viewer is racing a Run that is
    doing the same, and keeping handlers to a single quick call is what
    currently makes that safe rather than any guarantee here. The lock is
    reentrant because the common handler *does* re-enter: it sets a `Readout`
    to say what it just did.
    """

    def __init__(self) -> None:
        self._elements: list[Element] = []
        self._by_id: dict[str, Element] = {}
        self._groups: dict[str, Group] = {MAIN_GROUP: Group(MAIN_GROUP)}
        self._version = 0
        self._lock = threading.RLock()

    @property
    def version(self) -> int:
        """A counter that changes whenever any element in this panel does."""
        with self._lock:
            return self._version

    def add_group(self, name: str, slot: str = "card", title: str | None = None) -> Group:
        """Say where `name`'s elements are drawn. Groups are drawn in the order they were added."""
        group = Group(name, slot, title)
        with self._lock:
            if name in self._groups:
                message = f"duplicate group {name!r}"
                raise ValueError(message)
            self._groups[name] = group
            self._bump()
        return group

    def set_detail(self, name: str, detail: str | None) -> None:
        """Set the chip beside a group's title, or take it away with `None`."""
        with self._lock:
            group = self._groups[name]
            if group.detail == detail:
                return
            group.detail = detail
            self._bump()

    def add(self, element: E, group: str = MAIN_GROUP) -> E:
        """Add `element` to `group` and return it.

        Returned so the caller can keep the typed handle it needs to update
        later. A group nobody declared with `add_group` is drawn in the card,
        untitled.
        """
        element.group = group
        with self._lock:
            if group not in self._groups:
                self._groups[group] = Group(group)
            if element.id in self._by_id:
                message = f"duplicate element id {element.id!r}"
                raise ValueError(message)
            if element._panel is not None:
                message = f"element {element.id!r} is already in a panel"
                raise ValueError(message)
            element._panel = self
            self._elements.append(element)
            self._by_id[element.id] = element
            self._bump()
        return element

    def remove(self, element_id: str) -> None:
        """Remove an element, so a panel can hold something that comes and goes.

        A Knob follows the cursor onto a variable and off it again.

        An unknown id raises rather than passing quietly, for the same
        reason `handle` does: it means this list and whatever is tracking
        it have drifted apart. The removed element is released rather than
        left pointing at a panel it is no longer in, so it could be added
        again; nothing does, because rebuilding one is cheaper than
        remembering which panel it belonged to.
        """
        with self._lock:
            element = self._by_id.pop(element_id)
            self._elements.remove(element)
            element._panel = None
            self._bump()

    def __getitem__(self, element_id: str) -> Element:
        with self._lock:
            return self._by_id[element_id]

    def __contains__(self, element_id: object) -> bool:
        with self._lock:
            return element_id in self._by_id

    def state(self) -> dict:
        """The whole panel as the renderer polls it: its version, its groups and every element."""
        with self._lock:
            return {
                "version": self._version,
                "groups": [g.as_dict() for g in self._groups.values()],
                "elements": [e.as_dict() for e in self._elements],
            }

    def handle(self, element_id: str, value: Any) -> None:
        """Apply an interaction to the element with `element_id`.

        An unknown id is an error rather than a no-op: it means the renderer
        and this list have drifted apart, which is worth surfacing rather
        than swallowing.
        """
        with self._lock:
            element = self._by_id.get(element_id)
            if element is None:
                raise UnknownElementError(element_id)
            element.handle(value)

    def _bump(self) -> None:
        """Mark the panel changed. Callers hold `_lock`."""
        self._version += 1

    # ---- HTTP ---------------------------------------------------------------------------------

    def install(self, app: Any) -> None:
        """Hang this panel's two endpoints off the viewer's own port.

        Must be called before `App.start()`, like every other route: the
        frontend is mounted at "/" as the server starts and Starlette matches
        in registration order, so anything registered afterwards is shadowed
        by that catch-all. `Viewport.connect` is on the right side of that
        line and is where this is called from.
        """
        app.add_route(STATE_URL, self._state_endpoint, methods=("GET",))
        app.add_route(EVENT_URL, self._event_endpoint, methods=("POST",))

    def _state_endpoint(self) -> dict:
        return self.state()  # the whole panel, for the overlay's poll

    def _event_endpoint(self, event: dict) -> dict:
        """Answer with the state the interaction produced.

        A handler raising is this project's bug, not the browser's, so it is
        logged here with a traceback and only then turned into a 500 - the
        overlay renders a failed request as "offline", which on its own would
        say nothing about what actually broke.
        """
        element_id = event.get("id")
        if not isinstance(element_id, str):
            raise HTTPException(status_code=422, detail="an interaction needs a string element id")
        try:
            self.handle(element_id, event.get("value"))
        except UnknownElementError as exc:
            logger.warning("interaction for unknown panel element %r", element_id)
            raise HTTPException(status_code=404, detail=f"no panel element {element_id!r}") from exc
        except Exception as exc:
            logger.exception("panel handler for %r raised", element_id)
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return self.state()
