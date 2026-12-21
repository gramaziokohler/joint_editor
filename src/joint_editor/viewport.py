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

Reference sides (issue 04) are drawn the same way: each as a translucent
`Mesh` patch over the whole face, its frame as ordinary `compas.geometry.
Line`s (one per axis, colour-coded x/y/z) and its name (`RS1`..`RS6`) as a `TextTag` at the
face's centre - `compas_threejs`'s own vocabulary rather than a bespoke
"frame" concept, mirroring how ghosting reuses `Material` instead of
inventing one.

Debug Marks (issue 05, ADR-0003) are pushed as-is - whatever COMPAS geometry
the Joint Module handed `debug.show()` - under a colour distinct from a
beam's own material, the ghost material, and the ref-side axis colours,
plus a `TextTag` carrying the label wherever a mark's geometry offers an
obvious anchor point. Unlike beam meshes and ref-side frames, a Run's Debug
Marks fully replace the previous Run's: a label a branch didn't take this
time must not linger from a Run that took it last time (see `RunResult.
debug_marks`'s own docstring), so every `push()` takes away whatever marks
the previous `push()` drew before adding this Run's.

Whatever a Run replaces is removed from the viewer, not hidden. A hidden
object is still in the scene, and still in the state the server replays to
every page that connects - at a Run per keystroke, a session leaves
thousands behind. Tags are the exception: `compas_threejs` can only hide
one (ADR-0009).
"""

from __future__ import annotations

import logging
import math
import socket
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID
from uuid import uuid4

from compas.colors import Color
from compas.datastructures import Mesh
from compas.geometry import Cylinder
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Polyline
from compas.geometry import Scale
from compas.geometry import Vector
from compas_threejs.materials import LineMaterial
from compas_threejs.materials import Material
from compas_threejs.materials import PointMaterial
from compas_threejs.tag import TextTag
from compas_threejs.viewer import App
from compas_threejs.viewer import Remote
from compas_threejs.viewer.remote import RemoteOutbox

from joint_editor import frontend
from joint_editor.panel import Panel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from compas.data import Data

    from joint_editor.result import DebugMark
    from joint_editor.result import RunResult
    from joint_editor.timeline.view import TimelineMark

logger = logging.getLogger(__name__)

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 9001

GHOST_MATERIAL = Material(color=Color.grey(), transparent=True, opacity=0.25)

# How a Live beam is drawn, by the Panel's render mode. `None` is the
# viewer's own default. Wireframe hides the mesh - faces and the outline
# `show_edges` draws over its triangles alike - and draws the Brep's own edges
# instead (`WIREFRAME_MATERIAL`), so a cut reads as the lines it made and not
# as its tessellation; ghosted keeps the faces, faintly, so what is behind a
# beam shows through. Neither is GHOST_MATERIAL's grey: that one means Stale,
# and a mode is a way of looking, not a state.
RENDER_MODES = ("shaded", "wireframe", "ghosted")
BEAM_MATERIALS: dict[str, Material | None] = {
    "shaded": None,
    "wireframe": Material(transparent=True, opacity=0.0),
    "ghosted": Material(color=Color(0.35, 0.7, 0.8), transparent=True, opacity=0.4),
}
WIREFRAME_MATERIAL = LineMaterial(color=Color(0.1, 0.35, 0.45))

# How far each reference-side axis line reaches from its frame's origin.
# Fixed rather than scaled to a beam's cross-section: simple, and legible
# across the range of member sizes this tool is used against.
REF_SIDE_AXIS_LENGTH = 40.0

# The patch over each ref side, one colour per index so neighbouring faces
# read as separate sides rather than one tinted beam: all six are drawn at
# once, so a single highlight colour would just recolour the beam. Translucent
# so the beam and its cuts read through; none is the ghost grey or the Debug
# Mark amber. Lifted off the face so it does not z-fight with it.
REF_SIDE_MATERIALS = {
    index: Material(color=color, transparent=True, opacity=0.5)
    for index, color in {
        1: Color(0.93, 0.35, 0.55),  # rose
        2: Color(0.55, 0.85, 0.25),  # lime
        3: Color(0.6, 0.4, 0.95),  # violet
        4: Color(0.15, 0.7, 0.6),  # teal
        5: Color(0.95, 0.95, 0.95),  # white
        6: Color(0.3, 0.3, 0.4),  # slate
    }.items()
}
REF_SIDE_PATCH_LIFT = 1.0

# x/y/z, matching the red/green/blue convention `compas_threejs` itself uses
# for its own axes helper.
X_AXIS_MATERIAL = LineMaterial(color=Color.red())
Y_AXIS_MATERIAL = LineMaterial(color=Color.green())
Z_AXIS_MATERIAL = LineMaterial(color=Color.blue())

# Amber: distinct from a beam's own default material, GHOST_MATERIAL's grey,
# and the red/green/blue ref-side axes, so a Debug Mark reads as neither.
DEBUG_MARK_COLOR = Color(1.0, 0.65, 0.0)
DEBUG_MARK_MESH_MATERIAL = Material(color=DEBUG_MARK_COLOR)
DEBUG_MARK_LINE_MATERIAL = LineMaterial(color=DEBUG_MARK_COLOR)
# Size is in viewer units (metres, see VIEWER_SCALE): the default of 1 is a
# square a metre across, which buries the beams it marks.
POINT_SIZE = 0.012
DEBUG_MARK_POINT_MATERIAL = PointMaterial(color=DEBUG_MARK_COLOR, size=POINT_SIZE)
DEBUG_MARK_MATERIALS = (DEBUG_MARK_MESH_MATERIAL, DEBUG_MARK_LINE_MATERIAL, DEBUG_MARK_POINT_MATERIAL)

# Magenta: the analysis layer (`joint_editor.analysis`) is the tool talking,
# not the Joint Module, so it is kept apart from the amber of its Debug Marks.
ANALYSIS_COLOR = Color(0.85, 0.2, 0.75)
ANALYSIS_MATERIALS = (
    Material(color=ANALYSIS_COLOR),
    LineMaterial(color=ANALYSIS_COLOR),
    PointMaterial(color=ANALYSIS_COLOR, size=POINT_SIZE),
)


# Each beam's colour in a timeline, by its position: the panels name a beam by the same one
# (`BEAM_COLORS` in extension/webview/timeline/state.ts). Code has no such names to match.
ROLE_COLORS = tuple(Color.from_hex(c) for c in ("#e1bc6a", "#8fb8de", "#9fcf8a", "#d9a0c8", "#c9a37e", "#8fd0c9"))
POINTED_AT_COLOR = "#00a5c8"


def mark_materials(color: Color) -> tuple[Material, LineMaterial, PointMaterial]:
    """One colour as the three per-type materials a mark layer is drawn with."""
    return Material(color=color), LineMaterial(color=color), PointMaterial(color=color, size=POINT_SIZE)


# Sky blue: what an agent draws (ADR-0018) is neither the Joint Module's amber
# nor the tool's magenta, and none of the ref-side colours.
AGENT_COLOR = Color(0.2, 0.6, 1.0)


# Everything is drawn scaled into the viewer's world, and this is not
# cosmetic - it is what makes the model visible at all.
#
# `compas_threejs`'s frontend builds its camera as
# `PerspectiveCamera(60, aspect, 0.1, 1000)`: near and far are baked in, and
# no scene message exposes them. A Fixture is in millimetres, so a beam is
# ~1000 units long and its bounding sphere ~585. Framing a sphere of radius
# r needs the camera at r/sin(fov/2) >= r, putting the far side of the model
# at >= 2r - past the 1000 unit far plane at any FOV. That is the clipping:
# not a field of view that is too narrow, a model too big for the world it
# is drawn in.
#
# Drawing in metres puts a Fixture-sized model about 1 unit across, which is
# what that camera is built for. Nothing else is affected: this is the only
# place geometry crosses into the viewer (ADR-0010), and the Run's own
# geometry is never touched - a scaled copy is what gets sent.
VIEWER_SCALE = 0.001


# `compas_threejs` defaults to a 60 degree FOV, wide enough that a member
# filling the frame reads as distorted; 40 is calmer at the framing distance
# below.
CAMERA_FOV = 40.0

# The direction the viewer's own default camera looks from, kept so a framed
# view is the familiar three-quarter one, just at the right distance.
CAMERA_DIRECTION = (8.0, -15.0, 15.0)

# Breathing room around the model's bounding sphere.
CAMERA_MARGIN = 1.3


# How wide a square a `Plane` or `Frame` Debug Mark is drawn as. Fixed
# rather than fitted to the model: a plane has no extent of its own, and a
# constant keeps it readable next to the beams it usually cuts.
DEBUG_PLANE_SIZE = 240.0

# How thick a `Line` or `Polyline` Debug Mark is drawn, in Fixture millimetres.
# WebGL draws every line one pixel wide whatever width it is asked for, which
# is too faint to read next to the beams, so these are drawn as thin tubes.
DEBUG_LINE_RADIUS = 2.0


def _tube(polyline: Polyline) -> Mesh:
    """A thin 8-sided tube along `polyline`, one cylinder per segment. See `DEBUG_LINE_RADIUS`."""
    tube = Mesh()
    for segment in polyline.lines:
        if segment.length > 0:
            tube.join(Mesh.from_shape(Cylinder.from_line_and_radius(segment, DEBUG_LINE_RADIUS), u=8))
    return tube


def _drawable(geometry: Data) -> Data:
    """The geometry actually sent to the viewer for a Debug Mark.

    A `Plane` and a `Frame` are unbounded - they serialize and send happily,
    and then the viewer has nothing it can draw, so the mark shows up as a
    bare label floating in space. Both are given a finite square patch at
    their origin, lying in the plane and oriented by its own axes, so the
    mark reads as the surface it stands for. A `Line` or `Polyline` becomes a
    thin tube (`DEBUG_LINE_RADIUS`). Everything else is drawn as handed over.
    """
    if isinstance(geometry, Line):
        return _tube(Polyline([geometry.start, geometry.end]))
    if isinstance(geometry, Polyline):
        return _tube(geometry)
    if isinstance(geometry, Plane):
        frame = Frame.from_plane(geometry)
    elif isinstance(geometry, Frame):
        frame = geometry
    else:
        return geometry

    half = DEBUG_PLANE_SIZE / 2.0
    corners = [
        frame.point + frame.xaxis * -half + frame.yaxis * -half,
        frame.point + frame.xaxis * half + frame.yaxis * -half,
        frame.point + frame.xaxis * half + frame.yaxis * half,
        frame.point + frame.xaxis * -half + frame.yaxis * half,
    ]
    return Mesh.from_vertices_and_faces([list(c) for c in corners], [[0, 1, 2, 3]])


# The last two groups of every beam mesh's guid. The arrange plugin (extension/webview/
# arrange.ts) keeps whatever ends in them pickable, in every render mode: see `_beam_guid`.
BEAM_GUID_TAIL = "bea3-000000000000"


def _beam_guid() -> UUID:
    """A fresh guid for a beam's mesh, ending in `BEAM_GUID_TAIL`.

    The arrange plugin lets clicks through see-through objects - the ref-side
    patches lying on a beam - but a beam is see-through too in wireframe,
    ghosted or Stale, and must still be the one a click picks. Fresh in its
    first three groups, which is what the things drawn for it share
    (`_owned_guid`).
    """
    return UUID(str(uuid4())[:19] + BEAM_GUID_TAIL)


def _owned_guid(owner: Mesh | None) -> UUID:
    """A fresh guid for something drawn for the beam `owner`, sharing its first three groups.

    That shared prefix is how the viewer's arrange plugin (extension/webview/
    arrange.ts) finds a beam's ref sides to carry along when the beam is
    dragged aside: `compas_threejs` passes no metadata or name to the browser,
    only the guid. Still fresh in its last two groups, so a ghosted beam that
    keeps its guid across Runs never hands one out twice.

    shortcut: ownership encoded in guids, upgrade to object metadata or a plugin
    channel once compas_threejs carries either to the browser.
    """
    fresh = uuid4()
    return fresh if owner is None else UUID(str(owner.guid)[:19] + str(fresh)[19:])


def _ref_side_patch(frame: Frame, center: Point, xsize: float, ysize: float) -> Mesh:
    """A quad over the whole of one ref side, lifted off the face. See `REF_SIDE_MATERIALS`.

    Wound counter-clockwise about the frame's z, which points out of the beam,
    so the patch faces the camera looking at that side.
    """
    half_x = frame.xaxis * (xsize / 2.0)
    half_y = frame.yaxis * (ysize / 2.0)
    lifted = center + frame.zaxis * REF_SIDE_PATCH_LIFT
    corners = [lifted - half_x - half_y, lifted + half_x - half_y, lifted + half_x + half_y, lifted - half_x + half_y]
    return Mesh.from_vertices_and_faces([list(c) for c in corners], [[0, 1, 2, 3]])


def _mark_material(geometry: Data, materials: tuple = DEBUG_MARK_MATERIALS) -> Material | None:
    """The `compas_threejs` material matching `geometry`'s own type.

    Materials are per-type, so this is `None` for a type (Frame, Plane, ...)
    this viewer has no dedicated material for - it still renders, just
    without a colour override.
    """
    mesh, line, point = materials
    if isinstance(geometry, Mesh):
        return mesh
    if isinstance(geometry, Line):
        return line
    if isinstance(geometry, Point):
        return point
    return None


def _see_through(geometry: Data, color: str, opacity: float) -> Material | LineMaterial:
    if isinstance(geometry, Line):
        return LineMaterial(color=Color.from_hex(color))
    return Material(color=Color.from_hex(color), transparent=opacity < 1.0, opacity=opacity)


def _mark_anchor(geometry: Data) -> Point | None:
    """A best-effort point to hang a Debug Mark's label off.

    Only for the COMPAS geometry types with an obvious one; `None` for a type
    that has none (e.g. a bare `Plane` with no natural "here" point) - the
    mark still draws, just without a `TextTag`.
    """
    # Before `.point`, which on a Line is its start: lines drawn from one spot
    # (a joint's location, say) would stack all their labels there.
    if isinstance(geometry, Line):
        return geometry.midpoint
    point = getattr(geometry, "point", None)
    if isinstance(point, Point):
        return point
    if isinstance(geometry, Point):
        return geometry
    midpoint = getattr(geometry, "midpoint", None)
    if isinstance(midpoint, Point):
        return midpoint
    centroid = getattr(geometry, "centroid", None)
    if callable(centroid):
        value = centroid()
        if isinstance(value, Point):
            return value
    return None


class _RemoteOutbox(RemoteOutbox):
    """`RemoteOutbox`, taking what `Workspace` actually hands an outbox.

    shortcut: compas_threejs 1.0.1's `RemoteOutbox` rejects the `obj_id` and
    `remove_key` keywords its own `Workspace` passes, and has no `forget` -
    so a `Remote` raises on the first camera or removal message. Both only
    steer the persistence of an in-process `App`, which a `Remote` has none
    of, so dropping them loses nothing. Delete once upstream accepts them
    (ADR-0009).
    """

    def send_bytes(self, binary_data: bytes, obj_id: str = "", **_: object) -> None:
        super().send_bytes(binary_data, obj_id)

    def send_dict(self, message: dict, **_: object) -> None:
        super().send_dict(message)

    def forget(self, key: object, **_: object) -> None:
        """Nothing to forget: the server this pushes to keeps its own replay."""


def _server_listening(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _build_custom_frontend() -> Path | None:
    """Our build of the viewer frontend, or `None` to serve the stock one.

    A failure is logged and swallowed rather than raised: the overlay is a
    convenience on top of the viewport, and a viewport that refuses to open
    because its status pill would not render is a bad trade. `None` is
    exactly what `App(frontend_dir=...)` wants for "use your own".
    """
    try:
        return frontend.build_frontend(Path(tempfile.gettempdir()) / "joint-editor-frontend")
    except Exception:
        logger.exception("could not build the custom frontend; falling back to the stock viewer")
        return None


class Viewport:
    """A connection to a `compas_threejs` viewport.

    Either attached to a server already listening on `host`/`port`, or one
    freshly spawned here.
    """

    def __init__(self, connection: App | Remote, *, spawned: bool, panel: Panel | None = None) -> None:
        self._connection = connection
        # Every beam is the same flat colour, so without edges a cut or a
        # pocket is a seam between two identical faces - the joint is there
        # but cannot be seen. Before any geometry: the viewer only outlines
        # meshes added after it is told to.
        connection.show_edges = True
        self.spawned = spawned
        # The UI this viewport serves alongside its geometry. Always a Panel,
        # empty unless a caller supplied a populated one, because the routes
        # have to be registered before the server starts while elements can
        # be added at any time after - so `viewport.panel.add(...)` needs
        # something to add to. An empty panel renders nothing at all.
        self.panel = panel if panel is not None else Panel()
        self._to_viewer = Scale.from_factors([VIEWER_SCALE] * 3)
        self._last_mesh_by_index: dict[int, Mesh] = {}
        self._shown_beam_meshes: list[Mesh] = []
        self._framed = False
        self._ref_side_geometry: list[Line | Mesh] = []
        self._ref_side_tags: list[TextTag] = []
        # Whether Runs draw ref sides at all, and the last Run's, to redraw
        # from when they are switched back on. Locked because the switch is
        # flipped on the Panel's thread while a Run may be pushing on another;
        # innermost on both, so it cannot deadlock against either's own lock.
        self._ref_sides_shown = True
        self._ref_sides_result: RunResult | None = None
        self._ref_sides_lock = threading.Lock()
        self._debug_mark_geometry: list = []
        self._debug_mark_tags: list[TextTag] = []
        # How beams are drawn, and the Run to redraw when either changes.
        # Reentrant because a redraw is a `push`, and both take it: the
        # Panel's thread switching a mode races a Run pushing on another.
        self._features_shown = True
        self._render_mode = RENDER_MODES[0]
        self._last_result: RunResult | None = None
        self._push_lock = threading.RLock()
        # Which of the Run's analyses is drawn, if any, and what it drew.
        self._analysis: str | None = None
        self._analysis_geometry: list = []
        self._analysis_tags: list[TextTag] = []
        # The Brep edges drawn for wireframe, replaced by every push.
        self._edge_lines: list = []
        # Each beam's name, by role, and whether to draw them.
        self._labels_shown = True
        self._label_tags: list[TextTag] = []
        # What agents drew (ADR-0018): its own layer, which no Run touches.
        self._agent_geometry: list = []
        self._agent_tags: list[TextTag] = []
        # What the timeline draws over the beams (ADR-0020), and what its pointer is on.
        self._timeline_geometry: list = []
        self._pointed_at: list = []
        self._by_role = False

    def _scaled(self, geometry: Data) -> Data:
        """A copy of `geometry` in viewer units. See `VIEWER_SCALE`.

        A copy, never in place: the `RunResult` this came from is shared with
        the diagnostics path and with the next Run's ghosting, and a Run is
        pure (ADR-0002). Note the copy carries a new GUID, so whatever gets
        sent must be what is remembered for hiding and ghosting later - not
        the original.
        """
        return geometry.transformed(self._to_viewer)

    def _scaled_point(self, point: Point) -> Point:
        return point.transformed(self._to_viewer)

    @classmethod
    def connect(
        cls,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        custom_frontend: bool = True,
        panel: Panel | None = None,
    ) -> Viewport:
        """Attaches to a viewer already listening on `host`/`port`, or spawns one.

        `custom_frontend` and `panel` only mean anything on the spawning path.
        Attaching gets whatever frontend the running server is already serving
        - that server owns its own routes, and this process has no say in them.
        The VS Code extension is that server (ADR-0017): its webview draws the
        overlay itself and reaches `panel` through the bridge's stdio. Any
        other server shows the stock viewer, with a panel nothing renders.
        """
        if _server_listening(host, port):
            remote = Remote(host=host, port=port)
            remote.outbox = _RemoteOutbox(remote)
            remote.connect()
            logger.info("attached to a viewer already on %s:%s", host, port)
            return cls(remote, spawned=False, panel=panel)

        # Built before the App exists, because `frontend_dir` is a constructor
        # argument - that public parameter is the sanctioned seam, and the
        # alternative is assigning over the server's private attribute after
        # the fact.
        built = _build_custom_frontend() if custom_frontend else None
        app = App(host=host, websocket_port=port, frontend_dir=built)
        viewport = cls(app, spawned=True, panel=panel)
        if built is not None:
            viewport._install_overlay(app)
        return viewport

    def _install_overlay(self, app: App) -> None:
        """Hangs our assets and our panel's endpoints off the viewer's own port.

        All of them have to be registered before `App.start()`: the frontend
        is mounted at "/" as the server starts, and Starlette matches routes
        in registration order, so anything registered afterwards is shadowed
        by that catch-all. `Viewport.show()` is what starts the server, so
        `connect()` is on the right side of that line.

        This is the whole of what the viewport knows about the UI: where its
        files are, and that it has endpoints to register. What is *in* the
        panel it neither reads nor writes - a Run pushes geometry, and
        something else decides what that means on screen.
        """
        app.add_static_mount(frontend.OVERLAY_URL, frontend.overlay_dir(), name="joint-editor-ui")
        self.panel.install(app)

    def push(self, result: RunResult) -> None:
        """Pushes a Run's beam geometry to the viewport, leaving the camera untouched.

        A Live beam's mesh is pushed plainly and remembered. A Stale beam has
        no mesh of its own this Run - the last mesh this Viewport showed for
        it, if any, is re-sent under `GHOST_MATERIAL` so it visibly dims
        rather than silently freezing; a beam that was never shown has
        nothing to ghost and is skipped.

        The previous Run's meshes are removed once this Run's are up. A Run
        produces a *new* `Mesh` with a new GUID every time - `add_geometry`
        requires a unique one - so without this every Run stacks another copy
        of the beams into the scene, and the live loop looks frozen: the new
        geometry is there, buried inside the old. Removing after adding rather
        than before keeps the scene from flickering empty between Runs. A
        mesh re-sent as a ghost is deliberately not removed - same object,
        same GUID, so the viewer updates its material in place.
        """
        with self._push_lock:
            self._last_result = result
            self._push(result)

    def forget_beams(self) -> None:
        """Stop remembering meshes to ghost, for a Run of another Joint Module: its beams are not these."""
        with self._push_lock:
            self._last_mesh_by_index.clear()

    def _push(self, result: RunResult) -> None:
        previously_shown = self._shown_beam_meshes
        shown: list[Mesh] = []
        material = BEAM_MATERIALS[self._render_mode]

        previous_edges, self._edge_lines = self._edge_lines, []

        for index, beam in enumerate(result.beams):
            if beam.mesh is not None:
                # The scaled copy is what is remembered, so a later ghost
                # re-sends the object the viewer already knows.
                features = self._features_shown or beam.blank is None
                mesh = self._scaled(beam.mesh if features else beam.blank)
                mesh._guid = _beam_guid()  # noqa: SLF001 - compas has no guid setter
                self._last_mesh_by_index[index] = mesh
                self._connection.add_geometry(mesh, material=self._role_material(index) or material)
                shown.append(mesh)
                if self._render_mode == "wireframe":
                    for edge in beam.edges if features else beam.blank_edges:
                        line = self._scaled(edge)
                        line._guid = _owned_guid(mesh)  # noqa: SLF001 - dragged aside with its beam
                        self._connection.add_geometry(line, material=WIREFRAME_MATERIAL)
                        self._edge_lines.append(line)
            else:
                stale_mesh = self._last_mesh_by_index.get(index)
                if stale_mesh is not None:
                    self._connection.add_geometry(stale_mesh, material=GHOST_MATERIAL)
                    shown.append(stale_mesh)

        for mesh in previously_shown:
            if not any(mesh is kept for kept in shown):
                self._connection.remove_object(mesh)
        self._shown_beam_meshes = shown
        for line in previous_edges:
            self._connection.remove_object(line)
        self._push_labels(result)

        self._push_ref_sides(result)
        self._push_debug_marks(result)
        marks = result.analysis.get(self._analysis, ()) if self._analysis else ()
        self._analysis_geometry, self._analysis_tags = self._replace_marks(
            marks, self._analysis_geometry, self._analysis_tags, ANALYSIS_MATERIALS
        )

        # First push only. After that the camera is the developer's - a Run
        # firing every 300 ms must never yank a view they just set up.
        if not self._framed:
            self._framed = self.frame_camera(result)

    def show_features(self, shown: bool) -> None:  # noqa: FBT001 - the toggle's value
        """Draw Live beams with their features, or as bare blanks, from the last Run on."""
        with self._push_lock:
            self._features_shown = shown
            self._redraw()

    def set_render_mode(self, mode: str) -> None:
        """Draw Live beams in `mode`, one of `RENDER_MODES`, from the last Run on."""
        if mode not in BEAM_MATERIALS:
            message = f"unknown render mode {mode!r}, expected one of {RENDER_MODES}"
            raise ValueError(message)
        with self._push_lock:
            self._render_mode = mode
            self._redraw()

    def _push_labels(self, result: RunResult) -> None:
        """Name every beam by its role, replacing the last push's names. Callers hold the push lock.

        A beam with no role is named by its index. Each name carries its
        beam's guid prefix, so it moves with the beam when that is dragged
        aside (see `_owned_guid`).
        """
        for tag in self._label_tags:
            self._connection.hide_tag(tag)
        self._label_tags = []
        if not self._labels_shown:
            return
        for index, beam in enumerate(result.beams):
            if beam.label_point is None:
                continue
            tag = TextTag(point=self._scaled_point(beam.label_point), text=beam.role or f"beam {index}")
            tag.guid = str(_owned_guid(self._last_mesh_by_index.get(index)))
            self._connection.add_tag(tag)
            self._label_tags.append(tag)

    def show_labels(self, shown: bool) -> None:  # noqa: FBT001 - the toggle's value
        """Name the beams by role, or not, from the last Run on."""
        with self._push_lock:
            self._labels_shown = shown
            self._redraw()

    def set_analysis(self, name: str | None) -> None:
        """Draw the Run's analysis called `name` (see `result.ANALYSES`), or none, from the last Run on."""
        with self._push_lock:
            self._analysis = name
            self._redraw()

    def _redraw(self) -> None:
        """Push the last Run again, for a change in how it is drawn. Callers hold the push lock."""
        if self._last_result is not None:
            self._push(self._last_result)

    def frame_camera(self, result: RunResult) -> bool:  # noqa: ARG002 - reads the meshes this Run pushed
        """Point the camera at this Run's beams, from far enough out to see all of them.

        A Fixture is in millimetres and the viewer's default camera is
        positioned for a model a few units across, so without this the first
        thing anyone sees is the inside of a beam. The model's bounding
        sphere is fitted to the vertical FOV - `sin`, not `tan`, since it is
        a sphere being fitted rather than a plane - and the camera placed
        back along the viewer's own default view direction, so the result is
        the familiar three-quarter view at a distance that suits the beams.
        """
        points = [
            mesh.vertex_coordinates(vertex)
            for mesh in self._shown_beam_meshes
            for vertex in mesh.vertices()
        ]
        if not points:
            return False

        low = [min(p[axis] for p in points) for axis in range(3)]
        high = [max(p[axis] for p in points) for axis in range(3)]
        center = Point(*[(low[axis] + high[axis]) / 2.0 for axis in range(3)])
        radius = max(math.dist(low, high) / 2.0, 1e-6)

        distance = radius / math.sin(math.radians(CAMERA_FOV / 2.0)) * CAMERA_MARGIN
        direction = Vector(*CAMERA_DIRECTION)
        direction.unitize()

        self._connection.camera_fov = CAMERA_FOV
        self._connection.camera_target = center
        self._connection.camera_position = center + direction * distance
        return True

    def _push_ref_sides(self, result: RunResult) -> None:
        """Draw every beam's reference sides as highlighted, indexed faces with their frames.

        Present regardless of Run outcome, since a beam's `ref_sides` are
        `BeamResult.ref_sides`, always populated (see `joint_editor.run`).

        Each side is a patch covering the face in its index's colour from
        `REF_SIDE_MATERIALS`, so which face an index names is visible at a
        glance. Its frame's axes are
        colour-coded `Line`s (x/y/z) at the frame's origin - the BTLx
        reference corner every processing is measured from - pointing along
        that side's own axes. The index is a `TextTag`, a screen-space label
        legible from any camera angle, at the face's centre and lifted off it
        along its normal so it reads in front of the beam.

        Like beam meshes, the previous Run's patches and axes are removed once
        this Run's are up: every Run builds fresh ones with fresh GUIDs, and
        at 4 objects x 6 sides per beam they accumulate faster than anything
        else on screen. Their tags can only be hidden.

        Nothing new is drawn while `hide_ref_sides` is in force - the
        previous frames still go.
        """
        with self._ref_sides_lock:
            self._ref_sides_result = result
            self._redraw_ref_sides()

    def _redraw_ref_sides(self) -> None:
        """Replace the drawn frames with the last Run's, or with nothing if hidden. Callers hold the lock."""
        result = self._ref_sides_result
        previous_geometry = self._ref_side_geometry
        previous_tags = self._ref_side_tags
        self._ref_side_geometry = []
        self._ref_side_tags = []

        for index, beam in enumerate(result.beams if self._ref_sides_shown and result is not None else ()):
            owner = self._last_mesh_by_index.get(index)
            for ref_side in beam.ref_sides:
                frame = ref_side.frame
                origin = frame.point
                center = origin + frame.xaxis * (ref_side.xsize / 2.0) + frame.yaxis * (ref_side.ysize / 2.0)

                patch = self._scaled(_ref_side_patch(frame, center, ref_side.xsize, ref_side.ysize))
                patch._guid = _owned_guid(owner)  # noqa: SLF001 - compas has no guid setter
                self._connection.add_geometry(patch, material=REF_SIDE_MATERIALS[ref_side.index])
                self._ref_side_geometry.append(patch)

                x_line = self._scaled(Line(origin, origin + frame.xaxis * REF_SIDE_AXIS_LENGTH))
                y_line = self._scaled(Line(origin, origin + frame.yaxis * REF_SIDE_AXIS_LENGTH))
                z_line = self._scaled(Line(origin, origin + frame.zaxis * REF_SIDE_AXIS_LENGTH))
                for line in (x_line, y_line, z_line):
                    line._guid = _owned_guid(owner)  # noqa: SLF001 - compas has no guid setter
                self._connection.add_geometry(x_line, material=X_AXIS_MATERIAL)
                self._connection.add_geometry(y_line, material=Y_AXIS_MATERIAL)
                self._connection.add_geometry(z_line, material=Z_AXIS_MATERIAL)
                self._ref_side_geometry.extend((x_line, y_line, z_line))

                tag_point = self._scaled_point(center + frame.zaxis * (REF_SIDE_AXIS_LENGTH * 0.25))
                tag = TextTag(point=tag_point, text=f"RS{ref_side.index}")
                tag.guid = str(_owned_guid(owner))
                self._connection.add_tag(tag)
                self._ref_side_tags.append(tag)

        for geometry in previous_geometry:
            self._connection.remove_object(geometry)
        for tag in previous_tags:
            self._connection.hide_tag(tag)

    def _push_debug_marks(self, result: RunResult) -> None:
        """Draw this Run's `DebugMark`s and remove every mark the previous `push()` drew.

        So a label absent this Run is absent from the viewport rather than
        lingering. Beam meshes and ref-side frames are
        replaced the same way; what sets Debug Marks apart is that a Run
        with none at all leaves nothing behind, whereas a beam with no
        geometry this Run keeps its last mesh as a ghost. Each mark's own
        geometry is pushed as-is under a colour
        distinct from a beam's own material, plus a `TextTag` carrying its
        label wherever `_mark_anchor` finds one to hang it off.
        """
        self._debug_mark_geometry, self._debug_mark_tags = self._replace_marks(
            result.debug_marks, self._debug_mark_geometry, self._debug_mark_tags, DEBUG_MARK_MATERIALS
        )

    def _replace_marks(
        self, marks: Sequence[DebugMark], geometry: list, tags: list[TextTag], materials: tuple
    ) -> tuple[list, list[TextTag]]:
        """Take down one layer of marks and draw `marks` in its place; answers what is now drawn."""
        for drawn in geometry:
            self._connection.remove_object(drawn)
        for tag in tags:
            self._connection.hide_tag(tag)
        # In place: should a mark raise, the ones drawn before it are still listed for the next Run to remove.
        geometry.clear()
        tags.clear()

        for mark in marks:
            # Drawn as `_drawable` renders it, but anchored and coloured off
            # what the Joint Module actually handed over - a Plane's label
            # belongs at the plane's own point, not the patch's centroid.
            drawable = self._scaled(_drawable(mark.geometry))
            self._connection.add_geometry(drawable, material=_mark_material(drawable, materials))
            geometry.append(drawable)

            # Anchored off what the Joint Module handed over, then scaled -
            # a Plane's label belongs at the plane's own point, which the
            # square patch standing in for it no longer carries.
            anchor = _mark_anchor(mark.geometry)
            if anchor is not None and mark.label:
                tag = TextTag(point=self._scaled_point(anchor), text=mark.label)
                self._connection.add_tag(tag)
                tags.append(tag)
        return geometry, tags

    def color_by_role(self, on: bool) -> None:  # noqa: FBT001 - a switch
        """Draw each beam in its own colour from the next Run on, as a timeline's panels name it, or all alike."""
        with self._push_lock:
            self._by_role = on

    def _role_material(self, index: int) -> Material | None:
        if not self._by_role or self._render_mode != RENDER_MODES[0]:
            return None
        return Material(color=ROLE_COLORS[index % len(ROLE_COLORS)])

    def beam_index(self, guid: str) -> int | None:
        """Which of the Fixture's beams the mesh with this guid is, if it is one."""
        return next((index for index, mesh in self._last_mesh_by_index.items() if str(mesh.guid) == guid), None)

    def show_timeline(self, marks: Sequence[TimelineMark]) -> None:
        """Draw what a timeline shows over the beams, in place of what it showed before."""
        with self._push_lock:
            self._timeline_geometry = self._replace_timeline(self._timeline_geometry, marks)
            self._pointed_at = self._replace_timeline(self._pointed_at, ())

    def point_at(self, geometry: Data | None) -> None:
        """Highlight what the pointer is on in a timeline's panels, or nothing."""
        with self._push_lock:
            for drawn in self._pointed_at:
                self._connection.remove_object(drawn)
            self._pointed_at = []
            if geometry is not None:
                self._connection.add_geometry(geometry, material=_see_through(geometry, POINTED_AT_COLOR, 0.8))
                self._pointed_at = [geometry]

    def _replace_timeline(self, previous: list, marks: Sequence[TimelineMark]) -> list:
        """Draw `marks`, then remove `previous`: in that order, so nothing blinks. Already in viewer units."""
        for mark in marks:
            # Never quite opaque: the webview lets an opaque mesh be picked and moved, and these only show.
            opacity = min(mark.opacity, 0.99)
            self._connection.add_geometry(mark.geometry, material=_see_through(mark.geometry, mark.color, opacity))
        for drawn in previous:
            self._connection.remove_object(drawn)
        return [mark.geometry for mark in marks]

    def show_agent_mark(self, mark: DebugMark, color: Color = AGENT_COLOR) -> None:
        """Draw one of an agent's marks beside the ones it already drew (ADR-0018).

        Kept until `clear_agent_marks`: unlike a Run's Debug Marks, a Run
        never replaces these.
        """
        with self._push_lock:
            geometry, tags = self._replace_marks([mark], [], [], mark_materials(color))
            self._agent_geometry += geometry
            self._agent_tags += tags

    def clear_agent_marks(self) -> None:
        """Take away everything agents drew."""
        with self._push_lock:
            self._replace_marks((), self._agent_geometry, self._agent_tags, ())
            self._agent_geometry, self._agent_tags = [], []

    def hide_debug_marks(self) -> None:
        """Hides this Run's Debug Marks, leaving beam geometry and ref sides untouched."""
        for geometry in self._debug_mark_geometry:
            self._connection.hide_geometry(geometry)
        for tag in self._debug_mark_tags:
            self._connection.hide_tag(tag)

    def show_debug_marks(self) -> None:
        """Shows Debug Marks hidden by `hide_debug_marks`."""
        for geometry in self._debug_mark_geometry:
            self._connection.show_geometry(geometry)
        for tag in self._debug_mark_tags:
            self._connection.show_tag(tag)

    def hide_ref_sides(self) -> None:
        """Takes the reference-side frames away, and keeps later Runs from drawing them. Beam geometry is untouched."""
        with self._ref_sides_lock:
            self._ref_sides_shown = False
            self._redraw_ref_sides()

    def show_ref_sides(self) -> None:
        """Draws the last Run's reference-side frames again, and lets later Runs draw theirs."""
        with self._ref_sides_lock:
            self._ref_sides_shown = True
            self._redraw_ref_sides()

    def show(self, *, open_browser: bool = True) -> None:
        """Serves the viewport, optionally opening it in a browser.

        If this Viewport spawned its own server, blocks to keep serving it
        until interrupted - an already-running server it attached to instead
        keeps serving on its own after this process exits.

        `open_browser=False` still serves; it just doesn't launch anything.
        The extension uses that: it decides where the viewport goes (an
        editor tab, by default), and a browser window opening from down here
        as well would mean two viewports for one Run.
        """
        if self.spawned:
            self._connection.start(show=open_browser)
