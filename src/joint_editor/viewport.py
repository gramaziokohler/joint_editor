"""Pushes a Run result to a `compas_threejs` viewport.

Attach, don't fight: if a server is already listening on the expected port,
connect to it as another Remote rather than spawning a second one. A stale
server from a crashed session is then self-healing, and this has no
dependency on an upstream port-configurability change (ADR-0009).
"""

from __future__ import annotations

import socket

from compas_threejs.viewer import App, Remote

from .result import RunResult

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 9001


def _server_listening(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class Viewport:
    """A connection to a `compas_threejs` viewport - either attached to a
    server already listening on `host`/`port`, or one freshly spawned here."""

    def __init__(self, connection, *, spawned: bool):
        self._connection = connection
        self.spawned = spawned

    @classmethod
    def connect(cls, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> "Viewport":
        if _server_listening(host, port):
            remote = Remote(host=host, port=port)
            remote.connect()
            return cls(remote, spawned=False)

        app = App(host=host, websocket_port=port)
        return cls(app, spawned=True)

    def push(self, result: RunResult) -> None:
        """Pushes a Run's beam geometry to the viewport, leaving the camera untouched."""
        for beam in result.beams:
            self._connection.add_geometry(beam.mesh)

    def show(self) -> None:
        """Opens the viewport in a browser.

        If this Viewport spawned its own server, blocks to keep serving it
        until interrupted - an already-running server it attached to instead
        keeps serving on its own after this process exits.
        """
        if self.spawned:
            self._connection.start(show=True)
