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

    -> {"id": 8, "cmd": "shutdown"}
    <- {"id": 8, "ok": true}

Two messages travel the other way with no request behind them, both from a
Knob being dragged in the viewport (`joint_editor.knobs`) rather than from
anything the extension asked for:

    <- {"event": "edit", "path": str, "line": int, "start": int, "end": int,
        "text": str}
    <- {"event": "diagnostics", "path": str, "diagnostics": [...]}

`edit` is a replacement the extension applies to the buffer: `line` is
1-based like a diagnostic's, `start` and `end` are character offsets into
it. `diagnostics` is the same list a Run response carries, for the Runs a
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

from joint_editor import logs
from joint_editor.environment import compas_timber_origin
from joint_editor.knobs import find_knob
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
from joint_editor.stock import choose_fixture
from joint_editor.ui import EditorPanel
from joint_editor.viewport import DEFAULT_HOST
from joint_editor.viewport import DEFAULT_PORT
from joint_editor.viewport import Viewport
from joint_editor.worker import Worker

if TYPE_CHECKING:
    from collections.abc import Sequence

    from joint_editor.fixture import Fixture
    from joint_editor.knobs import Knob
    from joint_editor.probes import Probe
    from joint_editor.stock import FixtureChoice

# Named explicitly rather than from `__name__`: this module is started as
# `python -m joint_editor.server`, so `__name__` is `"__main__"` here - which
# would put its logger outside the `joint_editor` namespace and hence outside
# the level `logs.configure` sets for it.
logger = logging.getLogger("joint_editor.server")

# Generous against a warm Run (single-digit ms), tight against a hang - this
# is the live-loop leash (v1-scope.md: "2 s wall-clock timeout"), distinct
# from `Worker.DEFAULT_TIMEOUT`, which is sized for the CLI's one-shot use.
LIVE_LOOP_TIMEOUT = 2.0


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
        self._pending: str | None = None
        self._changed = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(target=self._loop, name="joint-editor-knob", daemon=True)
        self._thread.start()

    def submit(self, source: str) -> None:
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
        self._module_path = request["module_path"]
        self._source = request["module_source"]
        self._fixture_path = request["fixture_path"]
        self._fuse_seconds = float(request.get("fuse_seconds", DEFAULT_FUSE_SECONDS))
        logger.debug("run: %s against %s", self._module_path, self._fixture_path)
        # Before the Run rather than after it: the source just changed, so
        # the Knob's literal has probably moved even when the Run itself
        # fails - and a Knob on source that no longer parses is no Knob. The
        # Probe moves with it, and this Run is the one that observes it.
        self._refresh_cursor()

        pushed, diagnostics = self._run(self._source)
        return {"pushed": pushed, "diagnostics": diagnostics or []}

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
        self._module_path = request["module_path"]
        self._source = request["module_source"]
        self._fixture_path = request["fixture_path"]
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
        self._knob_runs.close()
        self._worker.close()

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
        fixture, problems = self._fixture(module_path, source)
        if fixture is None:
            return False, problems

        with self._run_lock:
            if source != self._source or module_path != self._module_path:
                # The editor moved on while this waited; what it shows now has a Run of its own.
                return False, None
            if module_path != self._run_module:
                # Another joint, not a typo mid-keystroke: no fuse to wait out, and no beams of its own to ghost.
                self._run_module = module_path
                self._fuse_state = FuseState(failing_since=float("-inf"))
                self._viewport.forget_beams()
            started = time.monotonic()
            try:
                probe = self._probe
                result = self._worker.run(source, fixture, filename=module_path, probe=probe)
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
                self._panel.show_params(result.params, unsaved=len(self._param_overrides))
                # Against the Probe this Run was given, not the one the
                # cursor is on now: the cursor may have moved on while the
                # Run was in flight, and that move has a Run of its own
                # coming. Reporting these observations under the new name
                # would put one variable's value beside another's label.
                if probe is not None and probe == self._probe:
                    self._panel.show_probe(probe, result.probes)

        diagnostics = [
            _diagnostic_dict(d.message, d.severity, d.line) for d in diagnostics_from_result(result)
        ]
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

    def _fixture(self, module_path: str, source: str) -> tuple[Fixture | None, list[dict]]:
        """The Fixture `source` runs against, dragged parameters laid over it; or why there is none."""
        fixture_path = self._fixture_path
        if fixture_path is None:
            return None, [_diagnostic_dict("no Fixture to run against", "error")]
        try:
            choice = choose_fixture(source, fixture_path, fallback=self._last_choice.get(module_path))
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
        if self._param_overrides:
            fixture = replace(fixture, params={**fixture.params, **self._param_overrides})
        return fixture, []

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
        fixture = replace(fixture, params={**fixture.params, **self._param_overrides})
        fixture.to_json(fixture_path)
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
}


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
