"""The debug-draw channel, per ADR-0003.

A Joint Module imports this package directly, from inside `add_features()`,
to draw its own intermediate reasoning - a bisector plane, a candidate frame
- into the viewport:

    import debug
    debug.show(bisector_plane, "bisector")

This is deliberately a real, ordinary import rather than an injected
builtin or something stripped at export time: the file a developer exports
must stay byte-identical to the file that was tested, and it must keep
working when dropped into an installed package (e.g.
`compas_timber/connections/`) with no workbench anywhere. `show()` is a
no-op unless something has activated a `Sink` for the current Run via
`listen()` - which is how a Worker "listens" without this package needing
to know anything about `joint_editor`, sockets, or a viewport.

`debug.value()` (a marked value reaching the Sweep strip) is v2 and not
provided here.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING
from typing import Any
from typing import Protocol

if TYPE_CHECKING:
    from collections.abc import Iterator


class Sink(Protocol):
    """Whatever a Worker (or a test) supplies to `listen()` to receive marks."""

    def record(self, geometry: Any, label: str) -> None:
        """Take one `debug.show()` call: its Drawable and the label it came under."""
        ...


_sink: ContextVar[Sink | None] = ContextVar("_debug_sink", default=None)


def show(geometry: Any, label: str) -> None:
    """Draw `geometry` in the viewport under `label`.

    A no-op whenever no `Sink` is active for the current Run - in
    particular, whenever this module is imported outside a Worker at all.
    Safe to call from anywhere, including module import time.
    """
    sink = _sink.get()
    if sink is not None:
        sink.record(geometry, label)


@contextmanager
def listen(sink: Sink) -> Iterator[None]:
    """Activates `sink` for the duration of one Run.

    Not part of the debug-call surface a Joint Module uses - this is the
    other end of the channel, used by whatever is running the Joint Module
    to receive the marks it draws.
    """
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)
