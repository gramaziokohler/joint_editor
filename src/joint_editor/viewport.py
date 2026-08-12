"""Pushes a Run result to a `compas_threejs` viewport.

Attach, don't fight: if a server is already listening on the expected port,
connect to it as another Remote rather than spawning a second one. A stale
server from a crashed session is then self-healing, and this has no
dependency on an upstream port-configurability change (ADR-0009).

Stale beams (ADR-0004) are ghosted, not withheld: a Run that produces no
geometry has nothing new to push, so ghosting re-sends whatever mesh this
Viewport last showed for that beam under a translucent material, expressed
in the viewer's own terms per ADR-0010 rather than a bespoke "ghost" concept
`compas_threejs` doesn't have. A beam ghosted before it ever had geometry has
nothing to re-send and is simply skipped.
"""

from __future__ import annotations

import socket

from compas.colors import Color
from compas.datastructures import Mesh
from compas_threejs.materials import Material
from compas_threejs.viewer import App, Remote

from .result import RunResult

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 9001

GHOST_MATERIAL = Material(color=Color.grey(), transparent=True, opacity=0.25)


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
        self._last_mesh_by_index: dict[int, Mesh] = {}

    @classmethod
    def connect(cls, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> "Viewport":
        if _server_listening(host, port):
            remote = Remote(host=host, port=port)
            remote.connect()
            return cls(remote, spawned=False)

        app = App(host=host, websocket_port=port)
        return cls(app, spawned=True)

    def push(self, result: RunResult) -> None:
        """Pushes a Run's beam geometry to the viewport, leaving the camera untouched.

        A Live beam's mesh is pushed plainly and remembered. A Stale beam has
        no mesh of its own this Run - the last mesh this Viewport showed for
        it, if any, is re-sent under `GHOST_MATERIAL` so it visibly dims
        rather than silently freezing; a beam that was never shown has
        nothing to ghost and is skipped.
        """
        for index, beam in enumerate(result.beams):
            if beam.mesh is not None:
                self._last_mesh_by_index[index] = beam.mesh
                self._connection.add_geometry(beam.mesh)
            else:
                stale_mesh = self._last_mesh_by_index.get(index)
                if stale_mesh is not None:
                    self._connection.add_geometry(stale_mesh, material=GHOST_MATERIAL)

    def show(self) -> None:
        """Opens the viewport in a browser.

        If this Viewport spawned its own server, blocks to keep serving it
        until interrupted - an already-running server it attached to instead
        keeps serving on its own after this process exits.
        """
        if self.spawned:
            self._connection.start(show=True)
