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

Reference-side frames (issue 04) are drawn the same way: as ordinary
`compas.geometry.Line`s (one per axis, colour-coded x/y/z) and `TextTag`s,
`compas_threejs`'s own vocabulary rather than a bespoke "frame" concept -
mirroring how ghosting reuses `Material` instead of inventing one.
"""

from __future__ import annotations

import socket

from compas.colors import Color
from compas.datastructures import Mesh
from compas.geometry import Line
from compas_threejs.materials import LineMaterial, Material
from compas_threejs.tag import TextTag
from compas_threejs.viewer import App, Remote

from .result import RunResult

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 9001

GHOST_MATERIAL = Material(color=Color.grey(), transparent=True, opacity=0.25)

# How far each reference-side axis line reaches from its frame's origin.
# Fixed rather than scaled to a beam's cross-section: simple, and legible
# across the range of member sizes this tool is used against.
REF_SIDE_AXIS_LENGTH = 40.0

# x/y/z, matching the red/green/blue convention `compas_threejs` itself uses
# for its own axes helper.
X_AXIS_MATERIAL = LineMaterial(color=Color.red())
Y_AXIS_MATERIAL = LineMaterial(color=Color.green())
Z_AXIS_MATERIAL = LineMaterial(color=Color.blue())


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
        self._ref_side_lines: list[Line] = []
        self._ref_side_tags: list[TextTag] = []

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

        self._push_ref_sides(result)

    def _push_ref_sides(self, result: RunResult) -> None:
        """Draws every beam's reference sides as oriented, indexed frames -
        present regardless of Run outcome, since a beam's `ref_sides` are
        `BeamResult.ref_sides`, always populated (see `joint_editor.run`).

        Each axis is a colour-coded `Line` (x/y/z) sitting at the frame's
        origin - on the face it indexes - and pointing along that side's own
        axes rather than an arbitrary world orientation. The index is a
        `TextTag`, a screen-space label that stays legible from any camera
        angle, lifted slightly off the face along its normal so it reads in
        front of the beam rather than embedded in it.
        """
        for beam in result.beams:
            for ref_side in beam.ref_sides:
                frame = ref_side.frame
                origin = frame.point
                x_line = Line(origin, origin + frame.xaxis * REF_SIDE_AXIS_LENGTH)
                y_line = Line(origin, origin + frame.yaxis * REF_SIDE_AXIS_LENGTH)
                z_line = Line(origin, origin + frame.zaxis * REF_SIDE_AXIS_LENGTH)
                self._connection.add_geometry(x_line, material=X_AXIS_MATERIAL)
                self._connection.add_geometry(y_line, material=Y_AXIS_MATERIAL)
                self._connection.add_geometry(z_line, material=Z_AXIS_MATERIAL)
                self._ref_side_lines.extend((x_line, y_line, z_line))

                tag = TextTag(point=origin + frame.zaxis * (REF_SIDE_AXIS_LENGTH * 0.25), text=str(ref_side.index))
                self._connection.add_tag(tag)
                self._ref_side_tags.append(tag)

    def hide_ref_sides(self) -> None:
        """Hides every reference-side frame drawn so far, leaving beam geometry untouched."""
        for line in self._ref_side_lines:
            self._connection.hide_geometry(line)
        for tag in self._ref_side_tags:
            self._connection.hide_tag(tag)

    def show_ref_sides(self) -> None:
        """Shows reference-side frames hidden by `hide_ref_sides`, leaving beam geometry untouched."""
        for line in self._ref_side_lines:
            self._connection.show_geometry(line)
        for tag in self._ref_side_tags:
            self._connection.show_tag(tag)

    def show(self) -> None:
        """Opens the viewport in a browser.

        If this Viewport spawned its own server, blocks to keep serving it
        until interrupted - an already-running server it attached to instead
        keeps serving on its own after this process exits.
        """
        if self.spawned:
            self._connection.start(show=True)
