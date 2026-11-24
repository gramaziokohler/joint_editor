from __future__ import annotations

import math
import socket

import pytest
from compas.colors import Color
from compas.datastructures import Mesh
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Polyline

from joint_editor.result import BeamResult
from joint_editor.result import DebugMark
from joint_editor.result import RefSideFrame
from joint_editor.result import RunResult
from joint_editor.viewport import ANALYSIS_MATERIALS
from joint_editor.viewport import BEAM_GUID_TAIL
from joint_editor.viewport import BEAM_MATERIALS
from joint_editor.viewport import CAMERA_FOV
from joint_editor.viewport import DEBUG_MARK_COLOR
from joint_editor.viewport import DEBUG_MARK_POINT_MATERIAL
from joint_editor.viewport import GHOST_MATERIAL
from joint_editor.viewport import REF_SIDE_MATERIALS
from joint_editor.viewport import VIEWER_SCALE
from joint_editor.viewport import WIREFRAME_MATERIAL
from joint_editor.viewport import Viewport
from joint_editor.viewport import _server_listening


class _FakeConnection:
    def __init__(self):
        self.calls: list[tuple] = []
        self.tags: list = []
        self.hidden: list = []
        self.removed: list = []
        self.shown: list = []
        self.hidden_tags: list = []
        self.shown_tags: list = []
        # Plain attributes standing in for the real connection's camera
        # properties, so a test can read back what framing set.
        self.camera_fov = None
        self.camera_position = None
        self.camera_target = None

    def add_geometry(self, geometry, material=None, metadata=None, actions=None):
        self.calls.append((geometry, material))

    def add_tag(self, tag):
        self.tags.append(tag)

    def hide_geometry(self, geometry):
        self.hidden.append(geometry)

    def show_geometry(self, geometry):
        self.shown.append(geometry)

    def remove_object(self, geometry):
        self.removed.append(geometry)

    def hide_tag(self, tag):
        self.hidden_tags.append(tag)

    def show_tag(self, tag):
        self.shown_tags.append(tag)


def _mesh() -> Mesh:
    return Mesh.from_polygons([[(0, 0, 0), (1, 0, 0), (1, 1, 0)]])


def test_edges_are_on_before_any_geometry_is_pushed():
    """Every beam is one flat colour, so a joint's cut is only visible as an edge."""
    connection = _FakeConnection()

    Viewport(connection, spawned=False)

    assert connection.show_edges is True
    assert connection.calls == []


def test_a_live_beams_mesh_is_pushed_without_a_ghost_material():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mesh = _mesh()

    viewport.push(RunResult(beams=(BeamResult(mesh=mesh, role="main_beam", live=True),)))

    (sent, material), = connection.calls
    assert material is None
    # A scaled copy, never the Run's own geometry: a Run is pure, and the
    # viewer's camera cannot hold a model in millimetres (see VIEWER_SCALE).
    assert sent is not mesh
    assert sent.vertex_coordinates(1) == pytest.approx(
        [c * VIEWER_SCALE for c in mesh.vertex_coordinates(1)]
    )


def test_a_stale_beam_re_sends_its_last_mesh_ghosted():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mesh = _mesh()

    viewport.push(RunResult(beams=(BeamResult(mesh=mesh, role="main_beam", live=True),)))
    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False),)))

    # The same object the viewer was already shown, re-sent dimmed - so the
    # viewer updates its material rather than adding a second copy.
    sent, material = connection.calls[-1]
    assert sent is connection.calls[0][0]
    assert material == GHOST_MATERIAL


def test_a_beam_stale_before_it_ever_had_geometry_is_skipped():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False),)))

    assert connection.calls == []


def test_detects_a_server_already_listening():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("localhost", 0))
    server.listen(1)
    port = server.getsockname()[1]
    try:
        assert _server_listening("localhost", port) is True
    finally:
        server.close()


def test_reports_false_when_nothing_is_listening():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("localhost", 0))
    port = server.getsockname()[1]
    server.close()  # port is free again; nothing listening on it

    assert _server_listening("localhost", port) is False


def _ref_side_beam(role: str) -> BeamResult:
    frames = tuple(RefSideFrame(index=i + 1, frame=Frame.worldXY(), xsize=100.0, ysize=40.0) for i in range(6))
    return BeamResult(mesh=_mesh(), role=role, live=True, ref_sides=frames)


def test_every_ref_side_is_drawn_as_three_axis_lines_and_one_tag():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))

    # one mesh push, plus 3 axis lines per ref side x 6 ref sides
    assert len(connection.calls) == 1 + 4 * 6
    assert len(connection.tags) == 6
    assert [tag.text for tag in connection.tags] == [f"RS{i}" for i in range(1, 7)]


def test_a_ref_side_is_highlighted_over_its_face_with_its_index_at_the_centre():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    side = RefSideFrame(index=1, frame=Frame.worldXY(), xsize=100.0, ysize=40.0)

    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False, ref_sides=(side,)),)))

    (patch,) = [g for g, m in connection.calls if m is REF_SIDE_MATERIALS[1]]
    xs, ys, zs = zip(*(patch.vertex_coordinates(v) for v in patch.vertices()), strict=True)
    assert (min(xs) + max(xs)) / 2 == pytest.approx(0.05)  # centred on the face, in viewer units
    assert (min(ys) + max(ys)) / 2 == pytest.approx(0.02)
    assert min(zs) > 0  # lifted off the face, along its outward z
    (tag,) = connection.tags
    assert (tag.point.x, tag.point.y) == pytest.approx((0.05, 0.02))


def test_a_beams_ref_sides_carry_its_guid_prefix_so_the_viewer_can_move_them_with_it():
    """The arrange plugin drags a beam aside in the browser and carries along
    every object whose guid starts with the beam's first three groups."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"), _ref_side_beam("cross_beam"))))

    beams = [g for g, material in connection.calls if material is None]
    owned = [g for g, material in connection.calls if material is not None] + connection.tags
    prefixes = [str(beam.guid)[:19] for beam in beams]
    assert len(set(prefixes)) == 2
    assert all(str(beam.guid).endswith(BEAM_GUID_TAIL) for beam in beams)  # pickable in every render mode
    assert not any(str(o.guid).endswith(BEAM_GUID_TAIL) for o in owned)
    assert sorted(str(o.guid)[:19] for o in owned) == sorted(prefixes * 6 * 5)
    assert len({str(o.guid) for o in owned}) == len(owned)


def test_a_second_live_run_removes_the_first_runs_mesh():
    """Otherwise the live loop looks frozen: `add_geometry` needs a unique
    GUID and every Run builds a fresh mesh, so without taking the old one
    away each edit stacks another copy of the beam into the scene and the
    new geometry is buried inside the previous one.

    Removed rather than hidden: a hidden object stays in the viewer's scene
    and in the state it replays to every page that connects, so a session
    of keystrokes would leave thousands of them behind."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    first, second = _mesh(), _mesh()

    viewport.push(RunResult(beams=(BeamResult(mesh=first, role="main_beam", live=True),)))
    viewport.push(RunResult(beams=(BeamResult(mesh=second, role="main_beam", live=True),)))

    assert connection.removed == [connection.calls[0][0]]
    assert connection.hidden == []


def test_a_ghosted_mesh_is_not_removed_by_its_own_push():
    """Ghosting re-sends the same object under a new material, so removing
    it as 'the previous Run's mesh' would blank the beam it is meant to dim."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mesh = _mesh()

    viewport.push(RunResult(beams=(BeamResult(mesh=mesh, role="main_beam", live=True),)))
    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False),)))

    assert connection.calls[-1][1] == GHOST_MATERIAL
    assert connection.removed == []


def test_a_second_run_replaces_the_first_runs_ref_side_frames():
    """3 axis lines x 6 sides per beam accumulate faster than anything else
    on screen."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))
    lines_after_first = [geometry for geometry, _ in connection.calls if isinstance(geometry, Line)]
    tags_after_first = list(connection.tags)

    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))

    # Tags can only be hidden: compas_threejs has no call that removes one
    # (ADR-0009).
    assert connection.hidden_tags == tags_after_first
    for line in lines_after_first:
        assert any(line is removed for removed in connection.removed)


def test_ref_sides_are_drawn_even_for_a_stale_beam_with_no_mesh():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    frames = tuple(RefSideFrame(index=i + 1, frame=Frame.worldXY(), xsize=100.0, ysize=40.0) for i in range(6))

    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False, ref_sides=frames),)))

    assert len(connection.tags) == 6
    assert len(connection.calls) == 4 * 6  # no mesh, only the ref-side patches and axis lines


def test_hide_ref_sides_takes_away_only_ref_side_geometry_not_beam_meshes():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    beam = _ref_side_beam("main_beam")
    viewport.push(RunResult(beams=(beam,)))

    viewport.hide_ref_sides()

    assert len(connection.removed) == 4 * 6
    assert len(connection.hidden_tags) == 6
    assert connection.calls[0][0] not in connection.removed  # the beam mesh itself is never touched


def test_ref_sides_stay_hidden_across_runs():
    """A toggle that the next keystroke undid would be no toggle at all."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    viewport.hide_ref_sides()
    tags_before = len(connection.tags)

    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))

    assert len(connection.tags) == tags_before
    assert len(connection.calls) == 1  # the beam mesh, and no axis lines


def test_show_ref_sides_redraws_the_last_runs():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    viewport.hide_ref_sides()
    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))

    viewport.show_ref_sides()

    assert [tag.text for tag in connection.tags] == [f"RS{i}" for i in range(1, 7)]
    assert len(connection.calls) == 1 + 4 * 6


def test_a_debug_mark_is_pushed_labelled_and_distinguishable_from_beam_geometry():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mark = DebugMark(label="candidate", geometry=Point(1, 2, 3))

    viewport.push(RunResult(beams=(), debug_marks=(mark,)))

    (sent, material), = connection.calls
    assert material == DEBUG_MARK_POINT_MATERIAL
    assert list(sent) == pytest.approx([1 * VIEWER_SCALE, 2 * VIEWER_SCALE, 3 * VIEWER_SCALE])
    assert [tag.text for tag in connection.tags] == ["candidate"]


def test_a_label_emitted_twice_yields_two_marks_not_one():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    marks = (
        DebugMark(label="loop", geometry=Point(0, 0, 0)),
        DebugMark(label="loop", geometry=Point(1, 0, 0)),
    )

    viewport.push(RunResult(beams=(), debug_marks=marks))

    assert len(connection.calls) == 2
    assert [tag.text for tag in connection.tags] == ["loop", "loop"]


def test_a_mark_absent_from_a_run_is_removed_not_left_lingering():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    first_mark = DebugMark(label="only-in-first-run", geometry=Point(0, 0, 0))

    viewport.push(RunResult(beams=(), debug_marks=(first_mark,)))
    viewport.push(RunResult(beams=(), debug_marks=()))  # the branch that drew it wasn't taken this time

    assert first_mark.geometry in connection.removed
    assert first_mark.geometry not in connection.shown


def test_a_mark_that_raises_leaves_none_of_the_others_behind():
    """The marks drawn before it were on screen and on no list, so every Run
    until it was fixed left another set that nothing could remove."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    marks = (DebugMark(label="plane", geometry=Plane.worldXY()), DebugMark(label="bad", geometry=object()))

    for _ in range(3):
        with pytest.raises(AttributeError):
            viewport.push(RunResult(beams=(), debug_marks=marks))
    viewport.push(RunResult(beams=(), debug_marks=()))

    drawn = [geometry for geometry, _ in connection.calls]
    assert len(drawn) == 3
    assert all(any(geometry is removed for removed in connection.removed) for geometry in drawn)
    assert set(connection.tags) == set(connection.hidden_tags)


def test_forgotten_beams_are_not_ghosted_for_the_next_module():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    viewport.push(RunResult(beams=(BeamResult(mesh=_mesh(), role=None, live=True),)))

    viewport.forget_beams()
    viewport.push(RunResult(beams=(BeamResult(mesh=None, role=None, live=False),)))

    assert len(connection.calls) == 1  # no ghost
    assert len(connection.removed) == 1  # and the other module's beam is gone


def test_hide_debug_marks_hides_only_debug_marks_not_beam_or_ref_side_geometry():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    beam = _ref_side_beam("main_beam")
    mark = DebugMark(label="candidate", geometry=Point(1, 2, 3))
    viewport.push(RunResult(beams=(beam,), debug_marks=(mark,)))

    viewport.hide_debug_marks()

    assert connection.hidden == [connection.calls[-1][0]]
    assert not any(g is beam.mesh for g in connection.hidden)


def test_show_debug_marks_shows_what_was_hidden():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mark = DebugMark(label="candidate", geometry=Point(1, 2, 3))
    viewport.push(RunResult(beams=(), debug_marks=(mark,)))
    viewport.hide_debug_marks()

    viewport.show_debug_marks()

    assert connection.calls[-1][0] in connection.shown
    assert "candidate" in [tag.text for tag in connection.shown_tags]


def test_a_plane_mark_is_drawn_as_a_finite_surface():
    """A Plane is unbounded: it serializes and sends fine, then the viewer has
    nothing to draw, so the mark reads as a bare floating label."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    plane = Plane(Point(0, 0, 0), [0, 0, 1])

    viewport.push(RunResult(beams=(), debug_marks=(DebugMark(label="cut", geometry=plane),)))

    drawn = [geometry for geometry, _ in connection.calls]
    assert len(drawn) == 1
    assert isinstance(drawn[0], Mesh)
    assert drawn[0].number_of_faces() == 1
    # The label still belongs at the plane's own point, not the patch's corner.
    assert [tag.text for tag in connection.tags] == ["cut"]


def test_a_frame_mark_is_drawn_as_a_finite_surface():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(
        RunResult(beams=(), debug_marks=(DebugMark(label="ref", geometry=Frame.worldXY()),))
    )

    drawn = [geometry for geometry, _ in connection.calls]
    assert isinstance(drawn[0], Mesh)


def test_line_and_polyline_marks_are_drawn_as_tubes_in_the_mark_colour():
    """WebGL draws lines a pixel wide, too faint next to the beams."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    line = Line(Point(0, 0, 0), Point(100, 0, 0))
    polyline = Polyline([[0, 0, 0], [100, 0, 0], [100, 100, 0]])

    viewport.push(
        RunResult(
            beams=(),
            debug_marks=(DebugMark(label="edge", geometry=line), DebugMark(label="path", geometry=polyline)),
        )
    )

    (tube, material), (path, _) = connection.calls
    assert isinstance(tube, Mesh) and isinstance(path, Mesh)
    assert path.number_of_faces() > tube.number_of_faces()  # one cylinder per segment
    assert material.color == DEBUG_MARK_COLOR
    # Labelled off the line it was given, as before it became a tube.
    assert [tag.text for tag in connection.tags] == ["edge"]


def test_lines_drawn_from_one_point_are_labelled_at_their_middles_not_stacked_at_the_start():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    joint = Point(0, 0, 0)
    marks = (
        DebugMark(label="towards joint", geometry=Line(joint, Point(300, 0, 0))),
        DebugMark(label="towards joint", geometry=Line(joint, Point(0, -300, 0))),
    )

    viewport.push(RunResult(beams=(), debug_marks=marks))

    first, second = (tag.point for tag in connection.tags)
    assert first.distance_to_point(Point(150, 0, 0).scaled(VIEWER_SCALE)) < 1e-9
    assert second.distance_to_point(Point(0, -150, 0).scaled(VIEWER_SCALE)) < 1e-9


def test_a_mesh_mark_is_drawn_as_the_mesh_it_was_given():
    """Not converted into anything, just scaled - unlike a Plane or Frame."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mesh = _mesh()

    viewport.push(RunResult(beams=(), debug_marks=(DebugMark(label="m", geometry=mesh),)))

    sent = connection.calls[0][0]
    assert isinstance(sent, Mesh)
    assert sent.number_of_faces() == mesh.number_of_faces()
    assert sent.vertex_coordinates(1) == pytest.approx(
        [c * VIEWER_SCALE for c in mesh.vertex_coordinates(1)]
    )


# --- Framing the camera --------------------------------------------------


def _beam_mesh(length: float) -> Mesh:
    """A box-ish mesh `length` long in x, standing in for a beam."""
    return Mesh.from_polygons([[(0, 0, 0), (length, 0, 0), (length, 60, 0), (0, 60, 0)]])


def test_the_first_push_frames_the_camera_on_the_geometry():
    """The viewer's default camera sits ~22 units from the origin, while a
    Fixture is in millimetres - so without framing the first thing anyone
    sees is the inside of a beam."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(BeamResult(mesh=_beam_mesh(1000), role="main_beam", live=True),)))

    assert connection.camera_fov == CAMERA_FOV
    # Aimed at the middle of the beam, not the world origin - in viewer units.
    assert list(connection.camera_target) == pytest.approx([0.5, 0.03, 0.0])
    # And far enough out to actually contain it.
    assert connection.camera_position.distance_to_point(connection.camera_target) > 1.0


def test_framing_happens_once_and_then_leaves_the_camera_alone():
    """Runs fire every 300 ms; re-framing each time would yank a view the
    developer just set up."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(BeamResult(mesh=_beam_mesh(1000), role="main_beam", live=True),)))
    first_position = connection.camera_position
    connection.camera_position = "moved by the developer"

    viewport.push(RunResult(beams=(BeamResult(mesh=_beam_mesh(4000), role="main_beam", live=True),)))

    assert connection.camera_position == "moved by the developer"
    assert first_position is not None


def test_a_bigger_model_is_framed_from_further_out():
    positions = []
    for length in (1000, 4000):
        connection = _FakeConnection()
        viewport = Viewport(connection, spawned=False)
        viewport.push(
            RunResult(beams=(BeamResult(mesh=_beam_mesh(length), role="main_beam", live=True),))
        )
        positions.append(connection.camera_position.distance_to_point(connection.camera_target))

    assert positions[1] > positions[0]


def test_a_run_with_no_geometry_does_not_frame_and_stays_unframed():
    """Nothing to frame on, and framing must still happen on the first Run
    that does produce geometry."""
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False),)))
    assert connection.camera_position is None

    viewport.push(RunResult(beams=(BeamResult(mesh=_beam_mesh(1000), role="main_beam", live=True),)))
    assert connection.camera_position is not None


# The frontend builds its camera as `PerspectiveCamera(60, aspect, 0.1, 1000)`
# and exposes no message to change either plane, so anything drawn has to fit
# between them or it is clipped away at some camera angle.
VIEWER_NEAR = 0.1
VIEWER_FAR = 1000.0


def test_a_fixture_sized_model_fits_inside_the_viewers_clipping_planes():
    """The regression this whole VIEWER_SCALE exists for.

    Drawn in millimetres, a 1 m beam sits ~2200 units from a camera framing
    it - twice past the 1000 unit far plane - so the beams vanish or clip
    apart depending on where the camera is. Drawn in metres they sit
    comfortably between near and far.
    """
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    # The Starter's own geometry: a 1000 mm beam, 600 mm deep, 120 mm tall.
    beam = Mesh.from_polygons([[(0, 0, 0), (1000, 0, 0), (1000, 600, 120), (0, 600, 120)]])

    viewport.push(RunResult(beams=(BeamResult(mesh=beam, role="main_beam", live=True),)))

    camera = connection.camera_position
    sent = connection.calls[0][0]
    distances = [
        camera.distance_to_point(Point(*sent.vertex_coordinates(v))) for v in sent.vertices()
    ]

    assert min(distances) > VIEWER_NEAR
    assert max(distances) < VIEWER_FAR


def test_drawn_in_millimetres_that_model_would_be_clipped():
    """Pins down that the scale is doing the work, not the framing distance."""
    beam_radius_mm = 585.0
    fov_half = math.radians(CAMERA_FOV / 2.0)
    distance_mm = beam_radius_mm / math.sin(fov_half) * 1.3

    assert distance_mm + beam_radius_mm > VIEWER_FAR


def test_features_off_draws_each_live_beams_blank_and_on_puts_the_cut_beam_back():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    cut, blank = _mesh(), Mesh.from_polygons([[(0, 0, 0), (2, 0, 0), (2, 2, 0)]])
    viewport.push(RunResult(beams=(BeamResult(mesh=cut, role="main_beam", live=True, blank=blank),)))

    viewport.show_features(False)
    first_sent = connection.calls[0][0]
    sent, _ = connection.calls[-1]
    assert sent.vertex_coordinates(1) == pytest.approx([2 * VIEWER_SCALE, 0, 0])
    assert first_sent in connection.removed  # the cut beam went, not stacked under the blank

    viewport.show_features(True)
    sent, _ = connection.calls[-1]
    assert sent.vertex_coordinates(1) == pytest.approx([VIEWER_SCALE, 0, 0])


def test_a_render_mode_redraws_live_beams_in_its_material_and_leaves_stale_ones_ghosted():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    viewport.push(RunResult(beams=(BeamResult(mesh=_mesh(), role="main_beam", live=True),)))

    viewport.set_render_mode("ghosted")
    assert connection.calls[-1][1] == BEAM_MATERIALS["ghosted"]

    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False),)))
    assert connection.calls[-1][1] == GHOST_MATERIAL

    with pytest.raises(ValueError, match="unknown render mode"):
        viewport.set_render_mode("toon")


def test_a_mode_set_before_any_run_applies_to_the_first():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.set_render_mode("wireframe")
    assert connection.calls == []

    viewport.push(RunResult(beams=(BeamResult(mesh=_mesh(), role="main_beam", live=True),)))
    assert connection.calls[-1][1] == BEAM_MATERIALS["wireframe"]


def test_only_the_chosen_analysis_is_drawn_and_choosing_none_takes_it_away():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    marks = {"incidence": (DebugMark(label="main 0°", geometry=Point(1, 2, 3)),), "towards": ()}
    viewport.push(RunResult(beams=(), analysis=marks))
    assert connection.calls == []  # off until chosen

    viewport.set_analysis("incidence")
    (point, material), = connection.calls
    assert material == ANALYSIS_MATERIALS[2]
    assert [tag.text for tag in connection.tags] == ["main 0°"]

    viewport.set_analysis(None)
    assert point in connection.removed


def test_wireframe_draws_the_breps_edges_and_leaving_it_takes_them_away():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    cut_edges = (Polyline([[0, 0, 0], [1, 0, 0]]), Polyline([[1, 0, 0], [1, 1, 0]]))
    blank_edges = (Polyline([[0, 0, 0], [2, 0, 0]]),)
    beam = BeamResult(
        mesh=_mesh(), role="main_beam", live=True, blank=_mesh(), edges=cut_edges, blank_edges=blank_edges
    )
    viewport.push(RunResult(beams=(beam,)))
    assert all(material is not WIREFRAME_MATERIAL for _, material in connection.calls)  # shaded: no edges

    viewport.set_render_mode("wireframe")
    edges = [sent for sent, material in connection.calls if material is WIREFRAME_MATERIAL]
    assert len(edges) == 2
    (mesh,) = [sent for sent, material in connection.calls if material is BEAM_MATERIALS["wireframe"]]
    assert all(str(edge.guid)[:19] == str(mesh.guid)[:19] for edge in edges)  # dragged aside with their beam
    assert str(mesh.guid).endswith(BEAM_GUID_TAIL)

    viewport.show_features(False)
    assert [sent for sent, material in connection.calls if material is WIREFRAME_MATERIAL][2:][0].length == (
        pytest.approx(2 * VIEWER_SCALE)
    )
    assert all(edge in connection.removed for edge in edges)


def test_every_beam_is_named_by_its_role_and_the_names_can_be_switched_off():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    beams = (
        BeamResult(mesh=_mesh(), role="main_beam", live=True, label_point=Point(0, 0, 1)),
        BeamResult(mesh=_mesh(), role=None, live=True, label_point=Point(0, 0, 2)),
    )
    viewport.push(RunResult(beams=beams))
    names = [tag for tag in connection.tags if tag.text in ("main_beam", "beam 1")]
    assert [tag.text for tag in names] == ["main_beam", "beam 1"]
    # Carries its beam's guid prefix, so the viewer moves it with the beam.
    assert names[0].guid[:19] == str(connection.calls[0][0].guid)[:19]

    viewport.show_labels(False)
    assert all(tag in connection.hidden_tags for tag in names)


def test_agent_marks_survive_runs_and_go_only_when_cleared():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    viewport.show_agent_mark(DebugMark(label="edge", geometry=Line(Point(0, 0, 0), Point(1000, 0, 0))))
    drawn = connection.calls[0][0]

    viewport.push(RunResult(beams=(BeamResult(mesh=_mesh(), role="main_beam", live=True),)))
    viewport.push(RunResult(beams=(BeamResult(mesh=_mesh(), role="main_beam", live=True),)))
    assert drawn not in connection.removed

    viewport.clear_agent_marks()
    assert drawn in connection.removed
    assert connection.hidden_tags == connection.tags[:1]


def test_an_agent_mark_is_drawn_in_the_colour_it_asked_for():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.show_agent_mark(DebugMark(label="p", geometry=Point(0, 0, 0)), Color.red())

    (_, material) = connection.calls[0]
    assert material.color == Color.red()
