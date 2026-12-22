"""The pieces of the bridge that are mechanism rather than glue.

`joint_editor.server` is deliberately not the primary test seam - it is a
thin composition of already-tested parts, and the extension it talks to is
unautomated in v1. These are the exception: what a Knob drag does to the
Run queue, the fact that two threads share one pipe, and which module and
Fixture a switch of editor tab leaves the bridge on, are decided here and
nowhere else.
"""
from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path

import pytest

from joint_editor import server
from joint_editor.result import RunResult
from joint_editor.result import SyntaxFailure
from joint_editor.server import Bridge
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


# --- Switching between open Joint Modules ---------------------------------


class _FakeViewport:
    def __init__(self):
        self.pushed: list = []
        self.forgotten = 0

    def push(self, result):
        self.pushed.append(result)

    def forget_beams(self):
        self.forgotten += 1

    def show(self, **_):
        pass

    def color_by_role(self, on):
        pass

    def show_timeline(self, marks):
        pass


class _FakeWorker:
    """Records every Run; `broken` sources fail the way a module that does not load does."""

    def __init__(self, **_):
        self.runs: list[tuple[str, float]] = []
        self.before_run = lambda: None

    def start(self):
        pass

    def close(self):
        pass

    def run(self, source, fixture, *, filename, probe=None):
        self.runs.append((filename, fixture.beams[0].width))
        self.before_run()
        failure = SyntaxFailure(message="broken", line=1) if "broken" in source else None
        return RunResult(beams=(), load_failure=failure)

    def check(self, source, fixture, *, filename):
        return None


class _Editor:
    """What the extension would send for modules `a` and `b`, each with a Fixture of its own beam width."""

    def __init__(self, bridge, folder):
        self.bridge = bridge
        self.folder = folder
        self.sources = {"a": "x = object()\n\n", "b": "y = object()\n\n"}
        for name, width in (("a", 10.0), ("b", 20.0)):
            fixture = {"beams": [{"centerline": [[0, 0, 0], [100, 0, 0]], "width": width, "height": 5}]}
            (folder / f"{name}.fixture.json").write_text(json.dumps({**fixture, "role_bindings": {}}))

    def _request(self, name, **more):
        return {
            "module_path": str(self.folder / f"{name}.py"),
            "module_source": self.sources[name],
            "fixture_path": str(self.folder / f"{name}.fixture.json"),
            **more,
        }

    def run(self, name):
        return self.bridge.handle_run(self._request(name, fuse_seconds=1))

    def cursor(self, name, line=2):
        return self.bridge.handle_cursor(self._request(name, line=line))

    def ran(self):
        return [(Path(path).name, width) for path, width in self.bridge._worker.runs]


class _Wire:
    """Keeps what the Runs send; the panels' own state follows every one of them, and is tested in `test_timeline`."""

    def __init__(self):
        self.sent: list[dict] = []
        self.arrived = threading.Event()

    def send(self, message):
        if message["event"] == "timeline":
            return
        self.sent.append(message)
        self.arrived.set()

    def wait(self):
        assert self.arrived.wait(timeout=5)
        self.arrived.clear()


@pytest.fixture
def editor(monkeypatch, tmp_path):
    viewport = _FakeViewport()
    monkeypatch.setattr(server.Viewport, "connect", lambda **_: viewport)
    monkeypatch.setattr(server, "Worker", _FakeWorker)
    bridge = Bridge(_Wire(), host="", port=0)
    yield _Editor(bridge, tmp_path)
    bridge.close()


def test_a_cursor_in_another_module_runs_it_against_its_own_fixture(editor):
    # All a switch to an already open tab sends is the cursor, on a line with
    # no Probe to have caused a Run by itself.
    editor.run("a")
    editor.cursor("b")
    editor.bridge._wire.wait()

    assert editor.ran() == [("a.py", 10.0), ("b.py", 20.0)]
    assert editor.bridge._wire.sent[-1]["path"].endswith("b.py")


def test_a_cursor_moving_within_the_module_that_ran_causes_no_run(editor):
    editor.run("a")
    editor.cursor("a", line=2)
    editor.cursor("a", line=3)

    editor.bridge._knob_runs.close()
    editor.bridge._knob_runs._thread.join(timeout=5)
    assert editor.ran() == [("a.py", 10.0)]


def test_a_broken_module_shows_at_once_when_switched_to_and_ghosts_no_other_joint(editor):
    # Nothing Runs it again until it is edited, so a fuse it had to wait out
    # would leave the other joint on screen.
    editor.sources["b"] = "broken"
    editor.run("a")
    forgotten = editor.bridge._viewport.forgotten

    assert editor.run("b")["pushed"] is True
    assert editor.bridge._viewport.forgotten == forgotten + 1


def test_the_fuse_still_holds_back_a_module_that_breaks_while_being_typed(editor):
    editor.run("a")
    forgotten = editor.bridge._viewport.forgotten
    editor.sources["a"] = "broken"

    assert editor.run("a")["pushed"] is False
    assert editor.bridge._viewport.forgotten == forgotten


def test_a_module_left_broken_ghosts_once_the_fuse_is_out_without_another_run(editor):
    editor.run("a")
    pushes = len(editor.bridge._viewport.pushed)
    editor.sources["a"] = "broken"

    assert editor.bridge.handle_run(editor._request("a", fuse_seconds=0.05))["pushed"] is False
    editor.bridge._wire.wait()  # the fuse's own Run reports its diagnostics as an event

    assert len(editor.bridge._viewport.pushed) == pushes + 1
    assert editor.bridge._viewport.pushed[-1].load_failure is not None


def test_an_own_fixture_written_from_outside_is_the_one_drawn_on(editor):
    # Grasshopper's export: the joint is on a Fixture already, and the file gains another.
    editor.run("a")
    path = editor.folder / "a.fixture.json"
    data = json.loads(path.read_text())
    beam = {"centerline": [[0, 0, 0], [100, 0, 0]], "width": 30.0, "height": 5}
    path.write_text(json.dumps({**data, "fixtures": [{"name": "from grasshopper", "beams": [beam]}]}))

    editor.run("a")
    editor.run("a")  # and it stays chosen

    assert editor.ran()[-2:] == [("a.py", 30.0), ("a.py", 30.0)]


def test_fixture_fields_committed_before_a_run_rereads_the_file_all_stay(editor):
    # Tab, Tab, Tab through the form: each commit comes before the Run that the last one caused.
    editor.run("a")
    editor.bridge._knob_runs.close()
    editor.bridge._change_fixture("fixture_set", {"field": "width", "value": 30, "index": 0})
    editor.bridge._change_fixture("fixture_set", {"field": "height", "value": 7, "index": 0})

    (beam,) = json.loads((editor.folder / "a.fixture.json").read_text())["beams"]
    assert (beam["width"], beam["height"]) == (30, 7)


def test_trials_that_finished_go_stale_when_the_code_changes(editor):
    editor.run("a")
    editor.bridge._trial_action("trials_run", {})
    for _ in range(500):
        if editor.bridge._trials["status"] == "done":
            break
        time.sleep(0.01)
    assert editor.bridge._trials["status"] == "done"

    editor.run("a")  # the same code: still current
    assert editor.bridge._trials["status"] == "done"

    editor.sources["a"] = "x = object()  # changed\n"
    editor.run("a")
    assert editor.bridge._trials["status"] == "stale"


def test_a_run_the_editor_moved_on_from_does_not_happen(editor):
    # Queued for `a`, reached after the editor is already on `b`: it would
    # draw a's source against b's Fixture, over b.
    editor.run("a")
    editor.run("b")
    editor.bridge._knob_run(editor.sources["a"])

    assert editor.ran() == [("a.py", 10.0), ("b.py", 20.0)]
    assert editor.bridge._wire.sent == []


def test_a_run_outlived_by_a_switch_reports_its_diagnostics_on_its_own_module(editor):
    editor.run("a")

    def switch():
        editor.bridge._module_path = "elsewhere.py"

    editor.bridge._worker.before_run = switch
    editor.bridge._knob_run(editor.sources["a"])

    assert editor.bridge._wire.sent[-1]["path"].endswith("a.py")


def test_a_run_says_where_a_range_comment_cannot_be_used(editor):
    editor.sources["a"] = "depth = 500.0  # [0..40]\n"

    diagnostics = editor.run("a")["diagnostics"]

    assert {"message": "500.0 is outside [0..40].", "severity": "warning", "line": 1} in diagnostics
