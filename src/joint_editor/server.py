"""The extension's Python-side bridge (issue 07).

A long-lived process the VS Code extension spawns with the interpreter
selected in VS Code, speaking newline-delimited JSON over stdio. Everything that decides anything - the
Worker, the ghosting fuse, diagnostics formatting - lives here and in
`joint_editor.loop`, not in the TypeScript extension, per ADR-0005: "no
product logic" in the extension means the extension's only job is to relay
buffer text and file-save events in, and forward what comes back out.

This module is deliberately *not* the primary or secondary test seam (the
PRD's own "Not automated in v1: the extension" applies to this glue as much
as to the TypeScript side) - it is a thin composition of already-tested
pieces: `Worker` (issue 06) for the wall-clock leash and crash recovery,
`Viewport` (issue 01/03) for pushing results and opening the browser window
once at startup, and `joint_editor.loop`'s pure functions for the parts
worth testing in isolation, which they already are.

Wire protocol, one JSON object per line:

    -> {"id": 1, "cmd": "run", "module_path": str, "module_source": str,
        "fixture_path": str, "fuse_seconds": float}

`fixture_path` is where the module's own Fixture would be. It need not
exist: without one, the Run uses a Stock Fixture (ADR-0015,
`joint_editor.stock`), and which one is this side's call.
    <- {"id": 1, "ok": true, "pushed": bool,
        "diagnostics": [{"message": str, "severity": "error"|"warning", "line": int|null}]}

    -> {"id": 2, "cmd": "cursor", "module_path": str, "module_source": str,
        "fixture_path": str, "line": int}
    <- {"id": 2, "ok": true, "knob": {"name": str, "line": int} | null,
        "probe": {"name": str, "line": int} | null}

    -> {"id": 3, "cmd": "panel"}
    <- {"id": 3, "ok": true, "state": {...}}

    -> {"id": 4, "cmd": "panel_event", "element": str, "value": any}
    <- {"id": 4, "ok": true, "state": {...}}

`panel` and `panel_event` are the overlay's poll and interaction
(`joint_editor.panel`), relayed by the extension from its webview, which has
no HTTP server to reach them on (ADR-0017).

    -> {"id": 5, "cmd": "agent_evaluate", "expression": str}
    <- {"id": 5, "ok": true, "value": str, "drawn": bool}

    -> {"id": 6, "cmd": "agent_show", "geometry": {...}, "label": str,
        "color": "#rrggbb" | null}
    <- {"id": 6, "ok": true}

    -> {"id": 7, "cmd": "agent_clear"}
    <- {"id": 7, "ok": true}

The `agent_` commands are an agent's MCP tool calls (ADR-0018), relayed by
the extension. `agent_evaluate` evaluates `expression` against a joint of its
own, run once against the current Fixture (`run.evaluate`), and draws the
value when it is geometry; `agent_show` draws COMPAS geometry given as its
JSON data. Both draw into the agent's own layer, which Runs leave alone and
`agent_clear` empties. An expression that raises answers `ok: false`, its
`error` what was raised.

    -> {"id": 8, "cmd": "timeline", "action": str, "data": {...}}
    <- {"id": 8, "ok": true, "notice": str | null, "pick": {"ref": str | null, "label": str} | null}

`timeline` is the viewport's panels: the Fixtures the joint is tried against
(ADR-0019), and the timeline of a module that has one (ADR-0020). `notice` is
why an action could not be done, in words. What it changed comes back as
events, since the same things change when the file is edited instead:

    <- {"event": "timeline", "state": {...}}
    <- {"event": "rewrite", "path": str, "source": str}
    <- {"event": "highlight", "path": str, "lines": [int, int] | null}
    <- {"event": "show_code", "path": str}

`state` is everything the panels show. `rewrite` is the module's whole new
text; the extension changes only the lines that differ. `highlight` is the
selected step's lines, 1-based and inclusive. `show_code` asks for the
module's text to be brought up: the viewport was put in expert mode (ADR-0022).

    -> {"id": 9, "cmd": "shutdown"}
    <- {"id": 9, "ok": true}

Two messages travel the other way with no request behind them, both from a
Knob being dragged in the viewport (`joint_editor.knobs`) rather than from
anything the extension asked for:

    <- {"event": "edit", "path": str, "line": int, "start": int, "end": int,
        "text": str}
    <- {"event": "diagnostics", "path": str, "diagnostics": [...]}

`edit` is a replacement the extension applies to the buffer: `line` is
1-based like a diagnostic's, `start` and `end` are UTF-16 code unit offsets
into it, as VS Code counts columns. `diagnostics` is the same list a Run response carries, for the Runs a
drag causes that the extension never asked for - and, since ADR-0014, for
the Runs a cursor move causes as well, arriving in another module included.

At most one of `knob` and `probe` is ever set: they are the two outcomes of
"which variable is the cursor on", and a Knob wins wherever there is one.
Both are reported for the extension's benefit rather than for anything it
must do - the control and the readout are both drawn by the Panel, in the
viewport.

A malformed request or an exception outside the Run contract itself (a bad
Fixture file, an ambiguous/missing Joint class - neither of which is a
`RunResult`) comes back as `{"id": ..., "ok": true, "pushed": false,
"diagnostics": [...]}` too: from the extension's perspective these are just
more diagnostics to show, not a different kind of response. Only a broken
request (unparseable JSON, an unknown `cmd`) gets `{"ok": false, "error": str}`.
Immediately on startup, before any request, a line with no `id` announces
readiness, and says which `compas_timber` the Runs will import (ADR-0016,
`joint_editor.environment`):

    <- {"event": "ready", "compas_timber": {"kind": str, "version": str|null,
        "location": str|null, "source": str|null, "summary": str}}
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any

from compas import json_loads
from compas.colors import Color

from joint_editor import fixture_file
from joint_editor import logs
from joint_editor import trials
from joint_editor.environment import compas_timber_origin
from joint_editor.fixture import BeamSpec
from joint_editor.fixture import Fixture
from joint_editor.fixture import NamedFixture
from joint_editor.knobs import find_knob
from joint_editor.knobs import range_diagnostics
from joint_editor.knobs import turn
from joint_editor.loader import AmbiguousJointClassError
from joint_editor.loader import NoJointClassFoundError
from joint_editor.loop import DEFAULT_FUSE_SECONDS
from joint_editor.loop import FuseState
from joint_editor.loop import decide_push
from joint_editor.loop import diagnostics_from_result
from joint_editor.probes import find_probe
from joint_editor.result import DRAWABLE_TYPES
from joint_editor.result import DebugMark
from joint_editor.situation import arrange
from joint_editor.situation import situation
from joint_editor.situation import with_beams
from joint_editor.stock import FixtureChoice
from joint_editor.stock import choose_fixture
from joint_editor.stock import fixtures_for
from joint_editor.stock import stock_fixtures
from joint_editor.stock import trial_fixtures
from joint_editor.timeline.edits import WITH_TWO_BEAMS
from joint_editor.timeline.edits import EditError
from joint_editor.timeline.session import TIMELINE
from joint_editor.timeline.session import TimelineSession
from joint_editor.timeline.session import handles
from joint_editor.ui import REF_SIDES
from joint_editor.ui import EditorPanel
from joint_editor.viewport import DEFAULT_HOST
from joint_editor.viewport import DEFAULT_PORT
from joint_editor.viewport import Viewport
from joint_editor.worker import Worker

if TYPE_CHECKING:
    from collections.abc import Sequence

    from joint_editor.knobs import Knob
    from joint_editor.probes import Probe
    from joint_editor.timeline.view import TimelineView

# Named explicitly rather than from `__name__`: this module is started as
# `python -m joint_editor.server`, so `__name__` is `"__main__"` here - which
# would put its logger outside the `joint_editor` namespace and hence outside
# the level `logs.configure` sets for it.
logger = logging.getLogger("joint_editor.server")

# Generous against a warm Run (single-digit ms), tight against a hang - this
# is the live-loop leash (v1-scope.md: "2 s wall-clock timeout"), distinct
# from `Worker.DEFAULT_TIMEOUT`, which is sized for the CLI's one-shot use.
LIVE_LOOP_TIMEOUT = 2.0


def _with_newlines(source: str) -> str:
    """`source` with the line endings everything here writes, whatever the file's are."""
    return source.replace("\r\n", "\n")


# How often a run of trials says how far it has got.
TRIALS_SEND_SECONDS = 0.3
# Submitted to stop a run of trials: anything newer makes the running one give up.
TRIALS_STOP = "stop"


def _section(fixture: Fixture | None) -> float | None:
    """The largest beam section in `fixture`, mm: the scale a parameter at zero is moved on."""
    return max((max(beam.width, beam.height) for beam in fixture.beams), default=None) if fixture else None


def _no_trials() -> dict:
    """The trials state before any have run."""
    return {"status": "idle", "done": 0, "total": 0, "rows": [], "columns": [], "cells": {}}


def _drawn_beams(design: dict, fixtures: tuple[NamedFixture, ...]) -> NamedFixture | None:
    """The beams in a design from before they were the Fixture's (ADR-0023); none if an own Fixture has them."""
    if not all("start" in beam for beam in design["beams"]):
        return None
    beams = tuple(
        BeamSpec.from_dict({**beam, "centerline": [beam["start"], beam["end"]], "z_vector": beam.get("normal")})
        for beam in design["beams"]
    )
    if any(named.own and named.fixture.beams == beams for named in fixtures):
        return None
    return NamedFixture("As drawn", Fixture(beams=beams))


def _for_roles(named: NamedFixture, roles: list[str]) -> NamedFixture:
    """`named` with a beam for each of a timeline's roles: by Role Binding where it has any, in order otherwise."""
    fixture = named.fixture
    return replace(
        named,
        fixture=replace(
            fixture,
            beams=with_beams(fixture.beams, len(roles)),
            role_bindings={role: fixture.role_bindings.get(role, index) for index, role in enumerate(roles)},
        ),
    )


def _diagnostic_dict(message: str, severity: str, line: int | None = None) -> dict:
    """One `Diagnostic` as the plain values the wire carries."""
    return {"message": message, "severity": severity, "line": line}


def _claim_protocol_stream() -> Any:
    """Take this process's real stdout aside, so only the wire protocol writes to it.

    `compas_threejs`'s `Viewport` dependencies (`rich.Console`, in
    particular - see `App`/`Remote`/`Workspace`) print banners straight to
    stdout, and this process's stdout *is* the wire protocol. The real
    stdout file descriptor is duplicated aside before anything downstream
    can write to it, then fd 1 is pointed at stderr - so any such write
    lands wherever the extension sends the child's stderr (its own output
    channel) instead of corrupting a JSON line. Must run before `Bridge` is
    constructed, since that's what pulls those libraries in.
    """
    sys.stdout.flush()
    protocol_fd = os.dup(sys.stdout.fileno())
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    # UTF-8 whatever the locale: on Windows it is cp950 or cp1252, and a non-ASCII path would
    # come back to the extension as one it has no document for.
    return os.fdopen(protocol_fd, "w", buffering=1, encoding="utf-8")


class Wire:
    """The stdio protocol stream, serialized.

    Responses are written from the stdio thread; a Knob's `edit` and
    `diagnostics` events are written from whichever thread the drag reached
    (the viewer's own server thread, and the Knob runner). Two threads
    writing JSON lines to one pipe without this produce a line neither of
    them sent.
    """

    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, message: dict) -> None:
        """Write `message` as one JSON line, atomically against other senders."""
        line = json.dumps(message)
        with self._lock:
            self._stream.write(line + "\n")
            self._stream.flush()


class KnobRuns:
    """Run the Joint Module again for each value a Knob drag produces.

    On its own thread, and only ever for the newest value.

    Two reasons it is not done inline in the drag's handler. A handler runs
    while holding the panel's lock (`docs/panel.md`), so a Run in one blocks
    every poll for as long as it takes - up to the whole two-second leash if
    the joint hangs at some value, which is exactly the value a developer
    drags to. And a drag posts every 60 ms while a Run costs single-digit
    milliseconds to low tens: without coalescing, letting go of the slider
    would leave a queue of Runs for values nobody is looking at any more.

    Dropping intermediate values is the right thing rather than a
    concession: a Sweep is a way of looking (CONTEXT.md), and what you are
    looking at is where the thumb is now.
    """

    def __init__(self, run: Any) -> None:
        self._run = run
        self._pending: Any = None
        self._changed = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(target=self._loop, name="joint-editor-knob", daemon=True)
        self._thread.start()

    @property
    def superseded(self) -> bool:
        """Whether something newer is waiting, so that what is running may as well stop."""
        return self._pending is not None or self._closed

    def submit(self, source: Any) -> None:
        """Queue `source` as the only thing worth running.

        Replaces whatever had not started yet.
        """
        with self._changed:
            self._pending = source
            self._changed.notify()

    def close(self) -> None:
        """Stop the run thread after whatever it is doing now."""
        with self._changed:
            self._closed = True
            self._changed.notify()

    def _loop(self) -> None:
        while True:
            with self._changed:
                while self._pending is None and not self._closed:
                    self._changed.wait()
                if self._closed:
                    return
                source, self._pending = self._pending, None
            try:
                self._run(source)
            except Exception:
                # A Knob Run has no request to fail: nobody is waiting on a
                # response for it, so an exception that escaped here would
                # take the thread down and stop the slider working with no
                # sign of why.
                logger.exception("knob run failed")


class Bridge:
    """The one Worker, Viewport and Panel this bridge process serves for its lifetime.

    Also holds the ghosting fuse's state across Runs and the Knob the cursor
    is currently on.
    """

    def __init__(
        self,
        wire: Wire,
        host: str,
        port: int,
        *,
        open_browser: bool = True,
        custom_frontend: bool = True,
    ) -> None:
        logger.info("bridge starting (host=%s port=%s open_browser=%s)", host, port, open_browser)
        self._wire = wire
        self._worker = Worker(timeout=LIVE_LOOP_TIMEOUT)
        # Now rather than on the first Run, so its imports happen while the
        # viewer comes up and the extension asks for that Run.
        self._worker.start()
        # The viewport draws the geometry; the panel says what the geometry
        # *is*. Both are served on the same port, and both are decided here
        # rather than in the browser - same split as everything else in this
        # module (ADR-0005).
        # The ref-sides toggle reaches the viewport through `self`, which has
        # one by the time anyone can flip it.
        self._panel = EditorPanel(
            on_ref_sides=self._show_ref_sides,
            # Lambdas because the viewport they reach is made after the panel.
            on_features=lambda shown: self._viewport.show_features(shown),  # noqa: PLW0108
            on_render_mode=lambda mode: self._viewport.set_render_mode(mode),  # noqa: PLW0108
            on_param=self._turn_param,
            on_analysis=lambda name: self._viewport.set_analysis(name),  # noqa: PLW0108
            on_labels=lambda shown: self._viewport.show_labels(shown),  # noqa: PLW0108
            on_save_params=self._save_params,
            on_clear_agent=self.handle_agent_clear,
        )
        # How many marks agents have drawn since they last cleared (ADR-0018).
        self._agent_marks = 0
        # Joint parameter values dragged in the Panel and not yet saved to
        # the Fixture, for the module they were dragged on. Laid over the
        # Fixture's own `params` on every Run, so typing in the module keeps
        # them; saving or switching module drops them.
        self._param_overrides: dict[str, Any] = {}
        self._param_module: str | None = None
        # Which `compas_timber` the Worker will import. Asked once: the
        # Worker shares this interpreter and `sys.path`, and neither changes
        # under a running bridge.
        self.origin = compas_timber_origin()
        logger.info(
            "compas_timber: %s, importing from %s", self.origin.summary, self.origin.location or "nowhere"
        )
        self._panel.show_environment(self.origin)
        self._viewport = Viewport.connect(
            host=host, port=port, custom_frontend=custom_frontend, panel=self._panel
        )
        self._fuse_state = FuseState()
        # Fires the Run that ghosts a failure nothing else Runs again once the fuse is out.
        self._fuse_timer: threading.Timer | None = None
        # The module the last Run was of: what the fuse and the ghosts are about.
        self._run_module: str | None = None
        # Runs happen on two threads - the stdio one for what the extension
        # asks for, the Knob one for what a drag causes - and the Worker is
        # one subprocess behind one pipe. Serialized here rather than in
        # `Worker`, which is a one-Run-at-a-time object by construction and
        # has no reason to grow a lock for this bridge's benefit.
        self._run_lock = threading.Lock()
        # What the last message said the editor is looking at. A Knob is
        # resolved against this - the buffer as of the last keystroke, which
        # is newer than the last Run whenever the debounce is still running.
        self._module_path: str | None = None
        self._source: str | None = None
        self._fixture_path: str | None = None
        self._fuse_seconds = DEFAULT_FUSE_SECONDS
        # The Fixture each module last ran against, for a buffer that does
        # not parse: its topology is unreadable for the moment, but not
        # changed, and the beams it was showing should stay the ones ghosted.
        self._last_choice: dict[str, FixtureChoice] = {}
        self._cursor_line: int | None = None
        self._knob: Knob | None = None
        self._probe: Probe | None = None
        self._knob_runs = KnobRuns(self._knob_run)
        # The open module's timeline, if it has one (ADR-0020), and what it last came to.
        self._timeline = TimelineSession()
        self._view: TimelineView | None = None
        # The last beam each role had in each of a module's own Fixtures, for when Undo brings one back.
        self._beams_held: dict[tuple[str, str], dict[str, BeamSpec]] = {}
        # What each thing drawn for the timeline is called by its steps, by guid.
        self._refs: dict[str, str] = {}
        self._hid_ref_sides = False
        # Every Fixture the open module is tried against, the one each module
        # is drawn on, and how the joint came out on each (ADR-0019).
        self._fixtures: tuple[NamedFixture, ...] = ()
        self._chosen: dict[str, str] = {}
        # The module's own Fixtures as last offered: one that turns up after is drawn on (ADR-0019 tries own first).
        self._own_seen: dict[str, set[str]] = {}
        self._current: Fixture | None = None
        self._roles: list[str | None] = []
        self._outcomes: dict[str, str | None] = {}
        self._checked: Any = None
        # In a Worker of its own: one Fixture the joint hangs or crashes on
        # must not cost the live loop its warm one, at every keystroke.
        self._checker = Worker(timeout=LIVE_LOOP_TIMEOUT)
        self._checks = KnobRuns(self._check_all)
        # Trials (ADR-0025): on request, on a Worker of their own again, so a
        # long run of them holds up neither the live loop nor the strip.
        self._run_params: tuple = ()
        self._trials: dict = _no_trials()
        self._trial_source: str | None = None
        self._trial_fixtures: tuple[NamedFixture, ...] = ()
        self._trial_columns: tuple[trials.Column, ...] = ()
        self._trial_view: tuple[str, str] | None = None
        self._trialer = Worker(timeout=LIVE_LOOP_TIMEOUT)
        self._trial_runs = KnobRuns(self._run_trials)
        # `Viewport.show()` blocks forever if it spawned the server (it runs
        # the poll loop that keeps the background websocket thread alive);
        # this bridge's own stdio loop is what keeps the process alive
        # instead, so that blocking call runs on a daemon thread. For the
        # attach case `show()` returns immediately - see its own docstring -
        # so the thread here just exits.
        #
        # `open_browser=False` is what the extension passes: it puts the
        # viewport where it wants it (an editor tab), and a browser window
        # launching from here too would mean two viewports for one Run.
        self._viewport_thread = threading.Thread(
            target=lambda: self._viewport.show(open_browser=open_browser), daemon=True
        )
        self._viewport_thread.start()

    def handle_run(self, request: dict) -> dict:
        """Run the buffer in `request` against its Fixture and answer with the outcome."""
        self._look_at(request)
        self._fuse_seconds = float(request.get("fuse_seconds", DEFAULT_FUSE_SECONDS))
        logger.debug("run: %s against %s", self._module_path, self._fixture_path)
        # Before the Run rather than after it: the source just changed, so
        # the Knob's literal has probably moved even when the Run itself
        # fails - and a Knob on source that no longer parses is no Knob. The
        # Probe moves with it, and this Run is the one that observes it.
        self._refresh_cursor()

        assert self._source is not None  # noqa: S101 - `_look_at` set it
        pushed, diagnostics = self._run(self._source)
        return {"pushed": pushed, "diagnostics": diagnostics or []}

    def _look_at(self, request: dict) -> None:
        """Take the module, its text and its Fixture's path from a message that says what the editor is on."""
        if request["module_path"] != self._module_path:
            # Trials are of the module they ran on: another one is drawn on its own Fixtures, with no grid.
            self._trial_runs.submit(TRIALS_STOP)
            self._trial_view, self._trials = None, _no_trials()
        self._module_path = request["module_path"]
        self._source = _with_newlines(request["module_source"])
        self._fixture_path = request["fixture_path"]
        self._follow_timeline()

    def _follow_timeline(self) -> None:
        """Give the timeline the module's text and the design in its Fixture file, which an undo in the editor parts."""
        module_path, source, path = self._module_path, self._source, self._fixture_path
        if module_path is None or source is None or path is None:
            return
        try:
            stored = fixture_file.read_timeline(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("no timeline read from %s: %s", path, exc)
            stored = None  # a Fixture file that is broken altogether is the Run's to report
        if self._timeline.follow(module_path, source, stored) and self._timeline.design is not None:
            fixture_file.set_timeline(path, self._timeline.design)

    def handle_cursor(self, request: dict) -> dict:
        """Note where the cursor is, and offer the Panel a Knob for the variable there.

        See `joint_editor.knobs` for what counts as a variable with a Knob.

        Where there is no Knob, a `Probe` may be offered instead
        (`joint_editor.probes`, ADR-0014) - a variable whose value only a Run
        can say. That one costs a Run, which a cursor move never used to.

        The buffer comes with it rather than being remembered from the last
        Run: the cursor moves on every keystroke and the Run behind it is
        300 ms of idle away, so the source a Knob's span points into has to
        be the one the editor is showing right now, not the one that was
        last drawn.
        """
        switched = request["module_path"] != self._module_path
        self._look_at(request)
        self._cursor_line = request.get("line")
        previous = self._probe
        knob = self._refresh_cursor()

        # Arriving on a probed variable, and leaving one, both change what
        # the viewport should be showing - so a cursor move is a reason to
        # Run (ADR-0014), which it never was before. Only when the Probe
        # actually changed: the caret moving within one line, or between two
        # lines that have no Probe, changes nothing to draw. The Run goes
        # through `KnobRuns` so that scrolling the caret down a file
        # coalesces to wherever it stopped, exactly as a drag does.
        # A cursor in another module is the developer switching to it, which
        # nothing else reports for a file that was already open.
        if (switched or self._probe != previous) and self._source is not None:
            self._knob_runs.submit(self._source)

        return {
            "knob": None if knob is None else {"name": knob.name, "line": knob.line},
            "probe": None if self._probe is None else {"name": self._probe.name, "line": self._probe.line},
        }

    def handle_panel(self, request: dict) -> dict:  # noqa: ARG002 - a poll carries nothing
        """The whole panel, for the overlay's poll - relayed by the extension's webview (ADR-0017)."""
        return {"state": self._panel.state()}

    def handle_panel_event(self, request: dict) -> dict:
        """Apply an interaction the overlay relayed, and answer with the state it produced."""
        self._panel.handle(request["element"], request.get("value"))
        return {"state": self._panel.state()}

    def handle_agent_evaluate(self, request: dict) -> dict:
        """An agent's `evaluate`: the value's `repr`, drawn as well when it is geometry (ADR-0018).

        On the stdio thread, so it waits behind a Run the extension asked
        for, and takes the run lock against a Knob's.
        """
        expression = request["expression"]
        source, module_path = self._source, self._module_path
        if source is None or module_path is None:
            message = "no Joint Module has run yet: open one in the editor"
            raise RuntimeError(message)
        fixture, diagnostics = self._fixture(module_path, source)
        if fixture is None:
            raise RuntimeError(diagnostics[0]["message"])
        with self._run_lock:
            evaluation = self._worker.evaluate(source, fixture, expression, filename=module_path)
        if not evaluation.ok:
            raise RuntimeError(evaluation.text)
        if evaluation.geometry is not None:
            self._show_agent_mark(DebugMark(label=expression, geometry=evaluation.geometry), None)
        return {"value": evaluation.text, "drawn": evaluation.geometry is not None}

    def handle_agent_show(self, request: dict) -> dict:
        """An agent's `show`: COMPAS geometry, as its JSON data, drawn under `label`."""
        try:
            geometry = json_loads(json.dumps(request["geometry"]))
        except Exception as exc:
            message = f'geometry must be COMPAS JSON, {{"dtype": ..., "data": ...}}: {exc}'
            raise ValueError(message) from exc
        if not isinstance(geometry, DRAWABLE_TYPES):
            message = f"not COMPAS geometry: {type(geometry).__name__}"
            raise TypeError(message)
        color = request.get("color")
        self._show_agent_mark(DebugMark(label=request.get("label") or "", geometry=geometry), color)
        return {}

    def handle_agent_clear(self, request: dict | None = None) -> dict:  # noqa: ARG002 - carries nothing
        """Take away everything agents drew - asked by an agent, or pressed in the Panel."""
        self._viewport.clear_agent_marks()
        self._agent_marks = 0
        self._panel.show_agent_marks(0)
        return {}

    def _show_agent_mark(self, mark: DebugMark, color: str | None) -> None:
        if color:
            self._viewport.show_agent_mark(mark, Color.from_hex(color))
        else:
            self._viewport.show_agent_mark(mark)
        self._agent_marks += 1
        self._panel.show_agent_marks(self._agent_marks)

    def close(self) -> None:
        """Shut down the Knob run thread and the Worker."""
        logger.info("bridge closing")
        if self._fuse_timer is not None:
            self._fuse_timer.cancel()
        self._knob_runs.close()
        self._checks.close()
        self._trial_runs.close()
        self._worker.close()
        self._checker.close()
        self._trialer.close()

    # ---- Runs ---------------------------------------------------------------------------------

    def _run(self, source: str) -> tuple[bool, list[dict] | None]:
        """One Run of `source` against the current Fixture, as (pushed, diagnostics).

        Pushed to the viewport only if the ghosting fuse allows. The
        diagnostics are `None` if the Run never happened, the editor having
        moved on before its turn.

        Shared by the two things that cause a Run - the extension asking for
        one and a Knob being dragged - so a value reached by dragging is
        drawn, ghosted and reported exactly like one reached by typing.
        """
        module_path = self._module_path
        if module_path is None or self._fixture_path is None:
            # A Knob can be dragged before the first Run has told this bridge
            # which Fixture the module is paired with. Nothing to run against.
            return False, []
        if self._trials["status"] in ("done", "stopped") and source != self._trial_source:
            # Results of other code: still shown, but not as this code's (a running grid sees it itself).
            self._trials = {**self._trials, "status": "stale"}
        fixture, problems = self._fixture(module_path, source)
        if fixture is None:
            self._send_timeline()
            return False, problems
        runs = self._timeline.run_source(source)

        with self._run_lock:
            if source != self._source or module_path != self._module_path:
                # The editor moved on while this waited; what it shows now has a Run of its own.
                return False, None
            if module_path != self._run_module:
                # Another joint, not a typo mid-keystroke: no fuse to wait out, and no beams of its own to ghost.
                self._run_module = module_path
                self._fuse_state = FuseState(failing_since=float("-inf"))
                self._viewport.forget_beams()
                self._outcomes = {}
            self._dress_viewport()
            started = time.monotonic()
            try:
                probe = self._probe
                result = self._worker.run(runs, fixture, filename=module_path, probe=probe)
            except (AmbiguousJointClassError, NoJointClassFoundError) as exc:
                logger.info("no single Joint class in %s: %s", module_path, exc)
                return False, [_diagnostic_dict(str(exc), "error")]
            elapsed_ms = (time.monotonic() - started) * 1000

            self._fuse_state, pushed = decide_push(
                self._fuse_state, result, now=time.monotonic(), fuse_seconds=self._fuse_seconds
            )
            if pushed:
                self._viewport.push(result)
                # Told about the push rather than the Run: a Run the fuse
                # withheld changed nothing on screen, and a panel announcing
                # it would be describing geometry nobody is looking at.
                self._panel.show_run(result)
                # A timeline has its own panel for these, which writes them into the joint.
                params = () if self._timeline.active else result.params
                self._panel.show_params(params, unsaved=len(self._param_overrides), zero_reach=_section(fixture))
                self._roles = [beam.role for beam in result.beams]
                self._run_params = result.params
                # Against the Probe this Run was given, not the one the
                # cursor is on now: the cursor may have moved on while the
                # Run was in flight, and that move has a Run of its own
                # coming. Reporting these observations under the new name
                # would put one variable's value beside another's label.
                if probe is not None and probe == self._probe:
                    self._panel.show_probe(probe, result.probes)
            else:
                # ADR-0004 ghosts after the fuse without another keystroke, so the fuse Runs it again itself.
                self._ghost_later(self._fuse_state.failing_since + self._fuse_seconds - time.monotonic())
            self._current = fixture
            self._view_timeline()
        self._send_timeline()
        self._check_fixtures(runs)

        diagnostics = [
            _diagnostic_dict(d.message, d.severity, d.line) for d in diagnostics_from_result(result)
        ]
        # With every Run's, since a Run's diagnostics replace the file's: a
        # range comment the Knob cannot use says so where it was written.
        diagnostics += [_diagnostic_dict(message, "warning", line) for line, message in range_diagnostics(source)]
        # One line per Run at INFO, because "which edit was it that stopped
        # pushing" is the question a log of the live loop exists to answer.
        logger.info(
            "run: %s in %.1f ms, pushed=%s, %d diagnostic(s)",
            Path(module_path).name,
            elapsed_ms,
            pushed,
            len(diagnostics),
        )
        for diagnostic in diagnostics:
            logger.debug("  %s: %s", diagnostic["severity"], diagnostic["message"])
        return pushed, diagnostics

    def _ghost_later(self, delay: float) -> None:
        """Run the buffer again in `delay` seconds, as it is then, replacing any such Run not yet due."""
        if self._fuse_timer is not None:
            self._fuse_timer.cancel()
        self._fuse_timer = threading.Timer(max(delay, 0.0), lambda: self._knob_runs.submit(self._source))
        self._fuse_timer.daemon = True
        self._fuse_timer.start()

    def _fixture(self, module_path: str, source: str) -> tuple[Fixture | None, list[dict]]:
        """The Fixture `source` runs against, dragged parameters laid over it; or why there is none."""
        fixture_path = self._fixture_path
        if fixture_path is None:
            return None, [_diagnostic_dict("no Fixture to run against", "error")]
        try:
            choice = self._choose_fixture(module_path, source, fixture_path)
        except Exception as exc:  # noqa: BLE001 - any unreadable Fixture is one diagnostic
            logger.warning("fixture %s did not load: %s", fixture_path, exc)
            return None, [_diagnostic_dict(f"fixture: {exc}", "error")]
        self._panel.show_fixture(choice)
        fixture = choice.fixture
        if fixture is None:
            logger.info("no fixture for %s: %s", Path(module_path).name, choice.problem)
            return None, [_diagnostic_dict(choice.problem or "no Fixture to run against", "error")]
        if fixture.beams:
            self._last_choice[module_path] = choice
        if module_path != self._param_module:
            self._param_module, self._param_overrides = module_path, {}
        if self._timeline.active:
            # Its parameters are the timeline's to say, and are in the module already.
            fixture = replace(fixture, params={})
        elif self._param_overrides:
            fixture = replace(fixture, params={**fixture.params, **self._param_overrides})
        viewed = self._viewed_trial()
        if viewed is not None:
            fixture = replace(fixture, params={**fixture.params, **viewed[1].params})
        return fixture, []

    def _choose_fixture(self, module_path: str, source: str, fixture_path: str) -> FixtureChoice:
        """The Fixture to draw the joint on: the one picked in the viewport, or the first there is (ADR-0019)."""
        last = self._last_choice.get(module_path)
        choice = choose_fixture(source, fixture_path, fallback=last)
        if choice is last:
            return choice  # mid-keystroke: nothing about it can be read, and nothing has changed
        wanted = self._chosen.get(module_path)
        offered, drawn = self._for_design(fixtures_for(source, fixture_path))
        self._fixtures = offered
        own = [one.id for one in offered if one.own]
        seen = self._own_seen.get(module_path)
        self._own_seen[module_path] = set(own)
        arrived = [one for one in own if seen is not None and one not in seen]
        if arrived:  # written from outside, by Grasshopper's export, or by a copy here
            wanted = self._chosen[module_path] = arrived[0]
        viewed = self._viewed_trial()
        if viewed is not None:
            named, column = viewed
            (named, *_), _ = self._for_design((named,))  # a beam may have been added since the trials ran
            where = "own" if named.own else "preset" if named.preset else "stock"
            shown = "" if column.id == trials.AS_IS else f" \u00b7 {column.label}"
            return FixtureChoice(named.fixture, f"trial \u00b7 {where} \u00b7 {named.name}{shown}")
        if not offered:
            return choice
        named = next((one for one in offered if one.id == wanted), offered[0])
        if self._chosen.get(module_path) == wanted:  # and not another one, picked while this read the file
            self._chosen[module_path] = named.id
        where = Path(fixture_path).name if named.own else "stock"
        if drawn is not None and named.id == drawn.id:
            where = "timeline"
        unnamed = named.own and named.name == fixture_file.UNNAMED
        return FixtureChoice(named.fixture, where if unnamed else f"{where} \u00b7 {named.name}")

    def _for_design(self, offered: tuple[NamedFixture, ...]) -> tuple[tuple[NamedFixture, ...], NamedFixture | None]:
        """`offered` as the open timeline needs them, a beam for each role; and the one its design has drawn, if any."""
        design = self._timeline.design
        if design is None:
            return offered, None
        drawn = _drawn_beams(design, offered)
        if drawn is not None:
            offered = (*offered, drawn)
        if self._timeline.mode == TIMELINE or not offered:
            # Three beams or more have no Stock Fixture: two that do, and the rest made up.
            pair = f"TOPO_{WITH_TWO_BEAMS.get(design['topology'], 'T')}"
            offered = tuple(_for_roles(one, design["roles"]) for one in offered or stock_fixtures(pair))
        return offered, drawn

    # ---- Fixtures, all of them (ADR-0019) -----------------------------------------------------

    def _check_fixtures(self, source: str) -> None:
        """Try `source` on every Fixture, in the background, unless that is what was last tried."""
        wanted = (source, self._fixtures, self._param_overrides.copy(), self._module_path)
        if self._fixtures and wanted != self._checked:
            self._checked = wanted
            self._checks.submit(wanted)

    def _check_all(self, wanted: tuple) -> None:
        source, fixtures, overrides, module_path = wanted
        outcomes = {}
        for named in fixtures:
            fixture = replace(named.fixture, params={**named.fixture.params, **overrides})
            if self._timeline.active:
                fixture = replace(fixture, params={})
            outcomes[named.id] = self._checker.check(source, fixture, filename=module_path)
            if self._checks.superseded:
                return
        self._outcomes = outcomes
        self._send_timeline()

    def _fixtures_state(self) -> dict:
        """The Fixtures as the viewport lists them, and the form for the one the joint is drawn on."""
        chosen = self._chosen.get(self._module_path or "")
        rows, form = [], None
        for named in self._fixtures:
            checked = named.id in self._outcomes
            problem = self._outcomes.get(named.id)
            status = "pending" if not checked else "ok" if problem is None else "error"
            rows.append({"id": named.id, "name": named.name, "own": named.own, "status": status, "message": problem})
            if named.id == chosen:
                beams = named.fixture.beams
                meeting = situation(beams)
                roles = [*self._roles, *[None] * len(beams)]
                form = {
                    "id": named.id,
                    "name": named.name,
                    "own": named.own,
                    "angle": None if meeting is None else meeting.angle,
                    "slope": None if meeting is None else meeting.slope,
                    "beams": [
                        {"role": roles[i] or f"beam {i}", "width": beam.width, "height": beam.height}
                        for i, beam in enumerate(beams)
                    ],
                }
        return {"list": rows, "chosen": chosen, "form": form}

    def _change_fixture(self, action: str, data: dict) -> None:
        """One action of the Fixtures' own panel. Only the module's own are ever written to."""
        module_path, path = self._module_path, self._fixture_path
        if module_path is None or path is None or self._source is None:
            return
        if action == "fixture":
            self._chosen[module_path] = data["id"]
            self._trial_view = None  # back on the strip
        else:
            named = next((one for one in self._fixtures if one.id == self._chosen.get(module_path)), None)
            if named is None:
                return
            name = named.name
            if action == "fixture_copy":
                name = fixture_file.add_fixture(path, f"{named.name} copy", named.fixture.beams)
            elif not named.own:
                message = "this Fixture ships with Joint Editor: duplicate it to change it"
                raise ValueError(message)
            elif action == "fixture_rename":
                name = fixture_file.rename_fixture(path, named.name, str(data["name"]))
            elif action == "fixture_remove":
                fixture_file.remove_fixture(path, named.name)
            elif action == "fixture_set":
                # The file's beams, not the last Run's: a field committed before the Run
                # re-reads the file would undo the one before.
                stored = next((one for one in fixture_file.own_fixtures(path) if one.name == name), named)
                beams = with_beams(stored.fixture.beams, len(named.fixture.beams))
                fixture_file.set_beams(path, name, _changed_beams(beams, data))
            self._chosen[module_path] = f"own:{name}"
        # The choice made for this module is out of date, and so is how it came out.
        self._last_choice.pop(module_path, None)
        self._knob_runs.submit(self._source)

    # ---- Trials (ADR-0025) ----------------------------------------------------------------------

    def _trial_action(self, action: str, data: dict) -> None:
        """Start trials, stop them, or draw one of them."""
        if action == "trials_run":
            self._start_trials()
        elif action == "trials_stop":
            self._trials = {
                **self._trials,
                "status": "stopped" if self._trials["status"] == "running" else self._trials["status"],
            }
            self._trial_runs.submit(TRIALS_STOP)
            self._send_timeline()
        elif action == "trials_view":
            row, column = str(data["row"]), str(data["column"])
            if not any(named.id == row for named in self._trial_fixtures) or not any(
                c.id == column for c in self._trial_columns
            ):
                message = "that trial is not in the grid any more: run them again"
                raise ValueError(message)
            self._trial_view = (row, column)
            self._rerun()
        elif action == "trials_back":
            self._trial_view = None
            self._rerun()
        else:
            message = f"unknown action {action!r}"
            raise ValueError(message)

    def _rerun(self) -> None:
        """Run the open module again, as it is, on whatever it is to be drawn on now."""
        if self._module_path is not None:
            self._last_choice.pop(self._module_path, None)
        if self._source is not None:
            self._knob_runs.submit(self._source)
        self._send_timeline()

    def _viewed_trial(self) -> tuple[NamedFixture, trials.Column] | None:
        """The trial being drawn instead of a Fixture from the strip, if one is."""
        if self._trial_view is None:
            return None
        row, column = self._trial_view
        named = next((one for one in self._trial_fixtures if one.id == row), None)
        found = next((one for one in self._trial_columns if one.id == column), None)
        return None if named is None or found is None else (named, found)

    def _trial_params(self) -> tuple[trials.TrialParam, ...]:
        """What trials can move: a timeline's exposed parameters, or the ones the last Run reported."""
        design = self._timeline.design
        if self._timeline.active and design is not None:
            return trials.from_design(design)
        return trials.from_run(self._run_params)

    def _start_trials(self) -> None:
        """Plan the grid for the module as it is now, and set it running in the background."""
        module_path, source, fixture_path = self._module_path, self._source, self._fixture_path
        if module_path is None or source is None or fixture_path is None:
            message = "open a Joint Module to try it"
            raise ValueError(message)
        rows, _ = self._for_design(trial_fixtures(source, fixture_path))
        if not rows:
            message = "there are no Fixtures to try this joint on"
            raise ValueError(message)
        params = self._trial_params()
        columns = trials.columns(params, zero_reach=_section(self._current))
        self._trial_fixtures, self._trial_columns, self._trial_source = rows, columns, source
        self._trials = {
            "status": "running",
            "done": 0,
            "total": len(rows) * len(columns),
            "rows": [
                {
                    "id": named.id,
                    "name": named.name,
                    "kind": "own" if named.own else "preset" if named.preset else "stock",
                }
                for named in rows
            ],
            "columns": [{"id": column.id, "label": column.label} for column in columns],
            "cells": {},
        }
        self._send_timeline()
        overrides = {} if self._timeline.active else self._param_overrides.copy()
        self._trial_runs.submit((source, module_path, rows, columns, overrides))

    def _run_trials(self, wanted: tuple | str) -> None:
        """Every trial in the grid, one after another, given up when the code changes or another run is asked."""
        if wanted == TRIALS_STOP:
            return  # whatever was running has seen `superseded` and given up
        source, module_path, rows, columns, overrides = wanted
        cells: dict[str, dict[str, dict]] = {}
        last_sent = time.monotonic()
        for named in rows:
            base = named.fixture if not self._timeline.active else replace(named.fixture, params={})
            for column in columns:
                if self._trial_runs.superseded:
                    return
                if self._source != source:
                    self._trials = {**self._trials, "status": "stale", "cells": cells}
                    self._send_timeline()
                    return
                fixture = replace(base, params={**base.params, **overrides, **column.params})
                problem = self._trialer.check(source, fixture, filename=module_path)
                cells.setdefault(named.id, {})[column.id] = {
                    "status": "ok" if problem is None else "error",
                    "message": problem,
                }
                done = sum(len(row) for row in cells.values())
                self._trials = {**self._trials, "done": done, "cells": cells}
                if time.monotonic() - last_sent > TRIALS_SEND_SECONDS:
                    last_sent = time.monotonic()
                    self._send_timeline()
        self._trials = {**self._trials, "status": "done", "cells": cells}
        self._send_timeline()

    # ---- The timeline (ADR-0020) ----------------------------------------------------------------

    def handle_timeline(self, request: dict) -> dict:
        """One action in the viewport's panels, on the Fixtures or on the timeline."""
        action, data = request["action"], request.get("data") or {}
        try:
            if action.startswith("fixture"):
                self._change_fixture(action, data)
            elif action.startswith("trials"):
                self._trial_action(action, data)
            elif handles(action):
                self._edit_timeline(action, data)
            elif action == "select":
                self._select_step(data.get("id"))
            elif action == "beam":
                self._choose_beam(data.get("guid"))
            elif action in ("hover", "pick_hover", "pick"):
                return {"notice": None, "pick": self._point_at(action, data)}
            elif action == "ready":
                self._send_timeline()
            else:
                return {"notice": f"unknown action {action!r}", "pick": None}
        except (EditError, ValueError, KeyError) as exc:
            logger.info("timeline %s refused: %s", action, exc)
            self._send_timeline()  # puts back what the panels show of it
            return {"notice": str(exc.args[0] if exc.args else exc), "pick": None}
        return {"notice": None, "pick": None}

    def _edit_timeline(self, action: str, data: dict) -> None:
        """Change the design, keep it in the Fixture file, put the module it makes in the editor's buffer, and Run it.

        The same path as a Knob's (ADR-0013): the bridge's own copy of the
        text first, because the next action cannot wait for the editor to
        send it back.
        """
        if self._source is None or self._module_path is None or self._fixture_path is None:
            return
        # A Knob writes to the source here before the editor sends it back.
        self._follow_timeline()
        was_active, before = self._timeline.active, self._timeline.design
        drawn = None
        if before is not None and "start" in before["beams"][0]:
            drawn = _drawn_beams(before, fixture_file.own_fixtures(self._fixture_path))
        after = self._timeline.edit(action, data)
        if action == "expert":
            self._wire.send({"event": "show_code", "path": self._module_path})
        if after is not None and self._timeline.design is not None:
            if drawn is not None:
                # The text about to be written no longer has them.
                was_chosen = self._chosen.get(self._module_path) == drawn.id
                name = fixture_file.add_fixture(self._fixture_path, drawn.name, drawn.fixture.beams)
                if was_chosen:
                    self._chosen[self._module_path] = f"own:{name}"
            fixture_file.set_timeline(self._fixture_path, self._timeline.design)
            if after != self._source:
                self._wire.send({"event": "rewrite", "path": self._module_path, "source": after})
                self._source = after
            self._follow_timeline()
            if before is not None:
                self._fit_fixtures(self._fixture_path, before["roles"], self._timeline.design["roles"])
        elif self._timeline.active == was_active:
            self._send_timeline()
            return
        if self._timeline.active != was_active:
            # Between no-code and expert (ADR-0022): the Knob and the Probe are the code's.
            self._refresh_cursor()
        self._highlight_step()
        self._knob_runs.submit(self._source)

    def _fit_fixtures(self, path: str, before: list[str], after: list[str]) -> None:
        """Give the module's own Fixtures a beam for each role, once a beam was added to the joint or removed."""
        if len(before) == len(after):
            return
        for named in fixture_file.own_fixtures(path):
            if named.fixture.role_bindings:
                continue  # it says itself which beam is whose
            held = self._beams_held.setdefault((path, named.name), {})
            held.update(zip(before, named.fixture.beams, strict=False))
            kept = tuple(held[role] for role in after if role in held)
            fixture_file.set_beams(path, named.name, with_beams(kept, len(after)))

    def _choose_beam(self, guid: str | None) -> None:
        """Take the beam clicked in the view as the one new steps are for; without a guid, none."""
        design = self._timeline.design
        if self._timeline.active and design is not None:
            index = None if guid is None else self._viewport.beam_index(guid)
            if guid is None or index is not None:
                self._timeline.beam = None if index is None else design["roles"][index]
        self._send_timeline()

    def _select_step(self, step_id: str | None) -> None:
        """Show what a step does. Nothing Runs, so beams moved aside stay where they are."""
        self._timeline.selected = step_id
        self._highlight_step()
        with self._run_lock:
            self._view_timeline()
        self._send_timeline()

    def _highlight_step(self) -> None:
        lines = self._timeline.lines()
        self._wire.send(
            {"event": "highlight", "path": self._module_path, "lines": None if lines is None else list(lines)}
        )

    def _view_timeline(self) -> None:
        """Work out what the timeline shows on the Fixture last Run, and draw it. Callers hold the run lock."""
        design, fixture = self._timeline.design, self._current
        if not self._timeline.active or design is None or fixture is None:
            if self._view is not None:
                self._view, self._refs = None, {}
                self._viewport.show_timeline(())
            return
        view = self._worker.timeline_view(design, fixture, self._timeline.selected)
        if view is None:
            return  # the Worker died on it; the Run before has said so
        self._view = view
        self._refs = {str(mark.geometry.guid): mark.ref for mark in view.marks if mark.ref}
        self._viewport.show_timeline(view.marks)

    def _point_at(self, action: str, data: dict) -> dict | None:
        """Highlight what the pointer is on, in the panels or in the view; a `pick` also sets the field to it."""
        design, fixture = self._timeline.design, self._current
        if not self._timeline.active or design is None or fixture is None:
            return None
        if action == "hover":
            ref = data.get("ref")
            with self._run_lock:
                geometry = self._worker.timeline_point_at(design, fixture, ref) if ref else None
            self._viewport.point_at(geometry)
            return None
        # A hit is a guid and a point; what the guid is, only this side knows.
        hits = [
            {"beam": self._viewport.beam_index(hit["guid"]), "ref": self._refs.get(hit["guid"]), "point": hit["point"]}
            for hit in data.get("hits") or ()
        ]
        with self._run_lock:
            found = self._worker.timeline_pick(design, fixture, {**data, "hits": hits})
        self._viewport.point_at(None if found is None or action == "pick" else found.geometry)
        if action == "pick":
            if found is None or found.ref is None:
                message = "nothing there can go in that field"
                raise ValueError(message)
            self._edit_timeline("set_step", {"id": data["stepId"], "field": data["field"], "value": found.ref})
        return None if found is None else {"ref": found.ref, "label": found.label}

    def _dress_viewport(self) -> None:
        """Draw beams the way a timeline's panels speak of them, for as long as the module is one.

        Coloured by role, and without the indexed ref sides: a step names a
        side by what it faces, never by its number. The toggle still brings
        them back, and leaving the timeline puts it as it was.
        """
        active = self._timeline.active
        self._viewport.color_by_role(active)
        if active and not self._hid_ref_sides and getattr(self._panel[REF_SIDES], "value", False):
            self._panel.handle(REF_SIDES, value=False)
            self._hid_ref_sides = True
        elif not active and self._hid_ref_sides:
            self._panel.handle(REF_SIDES, value=True)
            self._hid_ref_sides = False

    def _send_timeline(self) -> None:
        """Tell the viewport's panels everything they show."""
        state = {
            **self._timeline.state(),
            "module": Path(self._module_path).name if self._module_path else None,
            "view": self._view.state if self._view is not None and self._timeline.active else None,
            "fixtures": self._fixtures_state(),
            "trials": {**self._trials, "viewing": None if self._trial_view is None else list(self._trial_view)},
        }
        self._wire.send({"event": "timeline", "state": state})

    # ---- Knobs and Probes ---------------------------------------------------------------------

    def _refresh_cursor(self) -> Knob | None:
        """Re-resolve what the cursor is on against the source in hand, and tell the Panel.

        Called whenever either half of "which variable is the cursor on"
        moves: the cursor, or the text under it. Answers with the Knob,
        which is the half a caller acts on; the Probe it also resolves is
        left on `self._probe` for the next Run to observe.
        """
        knob = None
        probe = None
        if self._source is not None and self._cursor_line is not None:
            # A number in a timeline's code is the timeline's: dragging it here would lock it (ADR-0020).
            if not self._timeline.active:
                knob = find_knob(self._source, self._cursor_line, previous=self._knob)
            # Only where there is no Knob: the two are the outcomes of one
            # question (ADR-0014), and a variable whose value the source
            # already states does not need a Run to say what it holds.
            if knob is None:
                probe = find_probe(self._source, self._cursor_line)
        self._knob = knob
        self._panel.show_knob(knob, self._turn_knob)
        # Acknowledged before it is answered: the readout appears with the
        # cursor and fills in when the Run it caused comes back, rather than
        # the variable going unmentioned until then. A Probe that is the
        # same as the one showing keeps whatever that Run already put there.
        if probe != self._probe:
            self._panel.show_probe(probe)
        self._probe = probe
        return knob

    def _show_ref_sides(self, shown: bool) -> None:  # noqa: FBT001 - the toggle's value
        """Show or hide the indexed ref-side frames, for this Run and every later one."""
        if shown:
            self._viewport.show_ref_sides()
        else:
            self._viewport.hide_ref_sides()

    def _turn_param(self, name: str, value: Any) -> None:
        """One tick of a drag on a joint parameter: hold the value and run with it.

        Held here rather than written to the Fixture on every tick - a file
        save per tick would be a Run per tick from the extension's watcher as
        well - until `_save_params`. On the panel's thread, so the Run goes
        through `KnobRuns`, as a Knob's does.
        """
        self._param_overrides[name] = value
        if self._source is not None:
            self._knob_runs.submit(self._source)

    def _save_params(self) -> None:
        """Write the dragged parameter values into the module's Fixture file.

        A Stock Fixture is written out too, which gives the module a Fixture
        of its own - the one place a dragged value can be kept.
        """
        module_path, fixture_path, source = self._module_path, self._fixture_path, self._source
        if not self._param_overrides or module_path is None or fixture_path is None or source is None:
            return
        fixture = choose_fixture(source, fixture_path, fallback=self._last_choice.get(module_path)).fixture
        if fixture is None:
            logger.warning("no fixture to save parameters into for %s", module_path)
            return
        if fixture_file.own_fixtures(fixture_path):
            fixture_file.set_params(fixture_path, self._param_overrides)
        else:
            fixture = replace(fixture, params={**fixture.params, **self._param_overrides})
            fixture_file.set_fixture(fixture_path, fixture)
        logger.info("saved %s to %s", ", ".join(sorted(self._param_overrides)), fixture_path)
        self._param_overrides = {}
        self._knob_runs.submit(source)

    def _turn_knob(self, value: Any) -> None:
        """One tick of a drag: rewrite the literal, tell the editor, run it.

        On the viewer's server thread, holding the panel's lock, so it does
        the two cheap things itself and hands the Run to `KnobRuns`. The
        source it rewrites is this bridge's own copy, which is what makes a
        drag work at all: VS Code only hears about the edit afterwards, and
        the next tick cannot wait for the buffer to come back.
        """
        knob, source, line = self._knob, self._source, self._cursor_line
        if knob is None or source is None or line is None:
            return

        rewritten, edit = turn(source, knob, value)
        if rewritten == source:
            return
        self._source = rewritten
        # The new literal may be shorter or longer than the old one, so the
        # span the next tick rewrites has moved. Re-resolved rather than
        # adjusted, and `previous` keeps the slider's range from being
        # recomputed out from under the drag producing it.
        self._knob = find_knob(rewritten, line, previous=knob) or knob

        self._wire.send({"event": "edit", "path": self._module_path, **edit.as_dict()})
        self._knob_runs.submit(rewritten)

    def _knob_run(self, source: str) -> None:
        """A Run caused by a drag rather than by a request, on `KnobRuns`'s thread.

        Its diagnostics have no response to ride back on, so they go as an
        event - otherwise a value dragged into an error would leave the last
        Run's squiggles standing until the developer typed something.
        """
        module_path = self._module_path  # before the Run: the editor may switch module during it
        _, diagnostics = self._run(source)
        if diagnostics is not None:
            self._wire.send({"event": "diagnostics", "path": module_path, "diagnostics": diagnostics})


# Every request the extension can send, and the method that answers it. A
# `cmd` absent from here is a broken request rather than a failed one, and
# is answered as such.
HANDLERS = {
    "run": Bridge.handle_run,
    "cursor": Bridge.handle_cursor,
    "panel": Bridge.handle_panel,
    "panel_event": Bridge.handle_panel_event,
    "agent_evaluate": Bridge.handle_agent_evaluate,
    "agent_show": Bridge.handle_agent_show,
    "agent_clear": Bridge.handle_agent_clear,
    "timeline": Bridge.handle_timeline,
}


def _changed_beams(beams: tuple[BeamSpec, ...], data: dict) -> tuple[BeamSpec, ...]:
    """`beams` after one field of the Fixture form: the angle, the slope, or one beam's width or height."""
    field, value = data["field"], float(data["value"])
    if field in ("angle", "slope"):
        meeting = situation(beams)
        if meeting is None:
            message = "these beams do not meet at an angle"
            raise ValueError(message)
        return arrange(beams, **{"angle": meeting.angle, "slope": meeting.slope, field: value})
    if field not in ("width", "height"):
        message = f"unknown field {field!r}"
        raise ValueError(message)
    if value <= 0:
        message = f"a beam's {field} has to be more than 0"
        raise ValueError(message)
    index = int(data["index"])
    return tuple(replace(beam, **{field: value}) if i == index else beam for i, beam in enumerate(beams))


def _serve(bridge: Bridge, stdin: Any, wire: Wire) -> None:
    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            logger.exception("invalid JSON from the extension")
            wire.send({"ok": False, "error": f"invalid JSON: {exc}"})
            continue

        request_id = request.get("id")
        cmd = request.get("cmd")

        if cmd == "shutdown":
            logger.info("shutdown requested")
            wire.send({"id": request_id, "ok": True})
            return

        handler = HANDLERS.get(cmd)
        if handler is None:
            logger.error("unknown cmd %r", cmd)
            wire.send({"id": request_id, "ok": False, "error": f"unknown cmd: {cmd!r}"})
            continue

        try:
            response = handler(bridge, request)
            response.update(id=request_id, ok=True)
        except Exception as exc:  # a bridge bug, not a Run failure - surfaces rather than hangs
            logger.exception("bridge error handling %s #%s", cmd, request_id)
            response = {"id": request_id, "ok": False, "error": str(exc)}
        wire.send(response)


def main(argv: Sequence[str] | None = None) -> int:
    """Start the bridge and serve stdio until the extension closes it.

    Parameters
    ----------
    argv
        Arguments to parse, defaulting to `sys.argv[1:]`.

    Returns
    -------
    The process exit status.
    """
    parser = argparse.ArgumentParser(prog="joint-editor-server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Serve the viewport without launching a browser window - for a caller that shows it itself.",
    )
    parser.add_argument(
        "--stock-frontend",
        action="store_true",
        help="Serve compas_threejs's own frontend, without this tool's overlay or its hiding of "
        "stock UI. The A/B control for anything that looks wrong in the viewport.",
    )
    args = parser.parse_args(argv)

    # Before anything else has a chance to log, and before
    # `_claim_protocol_stream` moves fd 1 - the handler binds to stderr, which
    # neither step touches.
    logs.configure()

    wire = Wire(_claim_protocol_stream())
    bridge = Bridge(
        wire,
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
        custom_frontend=not args.stock_frontend,
    )
    wire.send({"event": "ready", "compas_timber": bridge.origin.as_dict()})
    logger.info("ready")
    try:
        # The extension writes UTF-8; Windows would read stdin in its locale encoding.
        sys.stdin.reconfigure(encoding="utf-8")
        _serve(bridge, sys.stdin, wire)
    finally:
        bridge.close()
    # The Viewport's background server thread (compas_threejs's own uvicorn
    # thread, when this bridge spawned it) does not exit on its own even
    # once every daemon flag is set correctly - force the process down
    # rather than hang the extension's shutdown. All product-relevant state
    # (the Worker subprocess) is already closed above.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
