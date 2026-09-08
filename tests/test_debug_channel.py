"""The `debug` package's own contract (issue 05, ADR-0003): a real,
importable module whose `show()` is a no-op unless something has activated
a `Sink` via `listen()` for the current call. `joint_editor.run` is the only
thing that ever calls `listen()` in this codebase (see `test_run.py`'s
Debug Mark tests); these tests cover the channel in isolation, standing in
for "imported outside a Worker" since that's exactly the state this test
process is in before any `listen()` call.
"""
from __future__ import annotations

import debug


class _Recorder:
    def __init__(self):
        self.calls = []

    def record(self, geometry, label):
        self.calls.append((geometry, label))


def test_show_is_a_no_op_with_no_sink_listening():
    debug.show("some geometry", "unheard")  # must not raise


def test_show_reaches_a_listening_sink():
    sink = _Recorder()

    with debug.listen(sink):
        debug.show("geometry", "label")

    assert sink.calls == [("geometry", "label")]


def test_show_is_a_no_op_again_once_listening_ends():
    sink = _Recorder()

    with debug.listen(sink):
        debug.show("geometry", "label")
    debug.show("more geometry", "label")  # after the `with` block: no sink active

    assert sink.calls == [("geometry", "label")]


def test_a_label_shown_twice_is_recorded_twice():
    sink = _Recorder()

    with debug.listen(sink):
        debug.show("first", "loop")
        debug.show("second", "loop")

    assert sink.calls == [("first", "loop"), ("second", "loop")]
