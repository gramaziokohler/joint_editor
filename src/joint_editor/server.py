"""The extension's Python-side bridge (issue 07): a long-lived process the
VS Code extension spawns with the interpreter selected in VS Code, speaking
newline-delimited JSON over stdio. Everything that decides anything - the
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
    <- {"id": 1, "ok": true, "pushed": bool,
        "diagnostics": [{"message": str, "severity": "error"|"warning", "line": int|null}]}

    -> {"id": 2, "cmd": "shutdown"}
    <- {"id": 2, "ok": true}

A malformed request or an exception outside the Run contract itself (a bad
Fixture file, an ambiguous/missing Joint class - neither of which is a
`RunResult`) comes back as `{"id": ..., "ok": true, "pushed": false,
"diagnostics": [...]}` too: from the extension's perspective these are just
more diagnostics to show, not a different kind of response. Only a broken
request (unparseable JSON, an unknown `cmd`) gets `{"ok": false, "error": str}`.
Immediately on startup, before any request, a line with no `id` announces
readiness: `{"event": "ready"}`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from typing import Any, Optional, Sequence

from .fixture import Fixture
from .loader import AmbiguousJointClass, NoJointClassFound
from .loop import DEFAULT_FUSE_SECONDS, FuseState, decide_push, diagnostics_from_result
from .viewport import DEFAULT_HOST, DEFAULT_PORT, Viewport
from .worker import Worker

# Generous against a warm Run (single-digit ms), tight against a hang - this
# is the live-loop leash (v1-scope.md: "2 s wall-clock timeout"), distinct
# from `Worker.DEFAULT_TIMEOUT`, which is sized for the CLI's one-shot use.
LIVE_LOOP_TIMEOUT = 2.0


def _diagnostic_dict(message: str, severity: str, line: Optional[int] = None) -> dict:
    return {"message": message, "severity": severity, "line": line}


def _claim_protocol_stream() -> Any:
    """`compas_threejs`'s `Viewport` dependencies (`rich.Console`, in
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
    return os.fdopen(protocol_fd, "w", buffering=1)


class Bridge:
    """Owns the one Worker and one Viewport this bridge process serves for
    its whole lifetime, plus the ghosting fuse's state across Runs."""

    def __init__(self, host: str, port: int, open_browser: bool = True) -> None:
        self._worker = Worker(timeout=LIVE_LOOP_TIMEOUT)
        self._viewport = Viewport.connect(host=host, port=port)
        self._fuse_state = FuseState()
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
        fixture_path = request["fixture_path"]
        try:
            fixture = Fixture.from_json(fixture_path)
        except Exception as exc:
            return {"pushed": False, "diagnostics": [_diagnostic_dict(f"fixture: {exc}", "error")]}

        try:
            result = self._worker.run(
                request["module_source"], fixture, filename=request["module_path"]
            )
        except (AmbiguousJointClass, NoJointClassFound) as exc:
            return {"pushed": False, "diagnostics": [_diagnostic_dict(str(exc), "error")]}

        fuse_seconds = float(request.get("fuse_seconds", DEFAULT_FUSE_SECONDS))
        self._fuse_state, pushed = decide_push(self._fuse_state, result, now=time.monotonic(), fuse_seconds=fuse_seconds)
        if pushed:
            self._viewport.push(result)

        diagnostics = [
            _diagnostic_dict(d.message, d.severity, d.line) for d in diagnostics_from_result(result)
        ]
        return {"pushed": pushed, "diagnostics": diagnostics}

    def close(self) -> None:
        self._worker.close()


def _serve(bridge: Bridge, stdin: Any, stdout: Any) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            stdout.write(json.dumps({"ok": False, "error": f"invalid JSON: {exc}"}) + "\n")
            stdout.flush()
            continue

        request_id = request.get("id")
        cmd = request.get("cmd")

        if cmd == "shutdown":
            stdout.write(json.dumps({"id": request_id, "ok": True}) + "\n")
            stdout.flush()
            return

        if cmd == "run":
            try:
                response = bridge.handle_run(request)
                response.update(id=request_id, ok=True)
            except Exception as exc:  # a bridge bug, not a Run failure - surfaces rather than hangs
                response = {"id": request_id, "ok": False, "error": str(exc)}
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
            continue

        stdout.write(json.dumps({"id": request_id, "ok": False, "error": f"unknown cmd: {cmd!r}"}) + "\n")
        stdout.flush()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="joint-editor-server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Serve the viewport without launching a browser window - for a caller that shows it itself.",
    )
    args = parser.parse_args(argv)

    protocol_out = _claim_protocol_stream()
    bridge = Bridge(host=args.host, port=args.port, open_browser=not args.no_browser)
    protocol_out.write(json.dumps({"event": "ready"}) + "\n")
    protocol_out.flush()
    try:
        _serve(bridge, sys.stdin, protocol_out)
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
