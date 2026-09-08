"""The two pieces of the bridge that are mechanism rather than glue.

`joint_editor.server` is deliberately not the primary test seam - it is a
thin composition of already-tested parts, and the extension it talks to is
unautomated in v1. These two are the exception: what a Knob drag does to the
Run queue, and the fact that two threads share one pipe, are both decided
here and nowhere else.
"""
from __future__ import annotations

import io
import json
import threading

from joint_editor.server import KnobRuns
from joint_editor.server import Wire


def test_a_drag_runs_the_value_it_ended_on_and_not_the_ones_it_passed():
    # A drag posts every 60 ms and a Run costs longer than nothing, so
    # without coalescing letting go of the slider leaves a queue of Runs for
    # values nobody is looking at any more.
    running = threading.Event()
    finish = threading.Event()
    ran = []

    def run(source):
        ran.append(source)
        running.set()
        finish.wait(timeout=5)

    runs = KnobRuns(run)
    try:
        runs.submit("first")
        assert running.wait(timeout=5)

        # Three more values arrive while the first Run is still going.
        runs.submit("second")
        runs.submit("third")
        runs.submit("fourth")

        running.clear()
        finish.set()
        assert running.wait(timeout=5)
    finally:
        runs.close()

    assert ran == ["first", "fourth"]


def test_a_failing_run_does_not_take_the_thread_down_with_it():
    # Nobody is waiting on a response for a Knob Run, so an exception that
    # escaped would stop the slider working with no sign of why.
    failed = threading.Event()
    succeeded = threading.Event()

    def run(source):
        if source == "boom":
            failed.set()
            raise RuntimeError("a Run that did not survive its own value")
        succeeded.set()

    runs = KnobRuns(run)
    try:
        runs.submit("boom")
        assert failed.wait(timeout=5)
        runs.submit("fine")
        assert succeeded.wait(timeout=5)
    finally:
        runs.close()


def test_closing_stops_the_thread():
    runs = KnobRuns(lambda source: None)

    runs.close()

    runs._thread.join(timeout=5)
    assert not runs._thread.is_alive()


def test_the_wire_writes_one_json_line_per_message():
    stream = io.StringIO()

    Wire(stream).send({"event": "edit", "line": 3})

    assert json.loads(stream.getvalue().rstrip("\n")) == {"event": "edit", "line": 3}
    assert stream.getvalue().endswith("\n")
