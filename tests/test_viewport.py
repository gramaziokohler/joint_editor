import socket

from compas.datastructures import Mesh
from compas.geometry import Frame, Point

from joint_editor.result import BeamResult, DebugMark, RefSideFrame, RunResult
from joint_editor.viewport import DEBUG_MARK_POINT_MATERIAL, GHOST_MATERIAL, Viewport, _server_listening


class _FakeConnection:
    def __init__(self):
        self.calls: list[tuple] = []
        self.tags: list = []
        self.hidden: list = []
        self.shown: list = []
        self.hidden_tags: list = []
        self.shown_tags: list = []

    def add_geometry(self, geometry, material=None, metadata=None, actions=None):
        self.calls.append((geometry, material))

    def add_tag(self, tag):
        self.tags.append(tag)

    def hide_geometry(self, geometry):
        self.hidden.append(geometry)

    def show_geometry(self, geometry):
        self.shown.append(geometry)

    def hide_tag(self, tag):
        self.hidden_tags.append(tag)

    def show_tag(self, tag):
        self.shown_tags.append(tag)


def _mesh() -> Mesh:
    return Mesh.from_polygons([[(0, 0, 0), (1, 0, 0), (1, 1, 0)]])


def test_a_live_beams_mesh_is_pushed_without_a_ghost_material():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mesh = _mesh()

    viewport.push(RunResult(beams=(BeamResult(mesh=mesh, role="main_beam", live=True),)))

    assert connection.calls == [(mesh, None)]


def test_a_stale_beam_re_sends_its_last_mesh_ghosted():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mesh = _mesh()

    viewport.push(RunResult(beams=(BeamResult(mesh=mesh, role="main_beam", live=True),)))
    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False),)))

    assert connection.calls[-1] == (mesh, GHOST_MATERIAL)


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
    frames = tuple(RefSideFrame(index=i + 1, frame=Frame.worldXY()) for i in range(6))
    return BeamResult(mesh=_mesh(), role=role, live=True, ref_sides=frames)


def test_every_ref_side_is_drawn_as_three_axis_lines_and_one_tag():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)

    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))

    # one mesh push, plus 3 axis lines per ref side x 6 ref sides
    assert len(connection.calls) == 1 + 3 * 6
    assert len(connection.tags) == 6
    assert [tag.text for tag in connection.tags] == [str(i) for i in range(1, 7)]


def test_ref_sides_are_drawn_even_for_a_stale_beam_with_no_mesh():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    frames = tuple(RefSideFrame(index=i + 1, frame=Frame.worldXY()) for i in range(6))

    viewport.push(RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False, ref_sides=frames),)))

    assert len(connection.tags) == 6
    assert len(connection.calls) == 3 * 6  # no mesh, only the ref-side axis lines


def test_hide_ref_sides_hides_only_ref_side_geometry_not_beam_meshes():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    beam = _ref_side_beam("main_beam")
    viewport.push(RunResult(beams=(beam,)))

    viewport.hide_ref_sides()

    assert len(connection.hidden) == 3 * 6
    assert len(connection.hidden_tags) == 6
    assert beam.mesh not in connection.hidden  # the beam mesh itself is never touched


def test_show_ref_sides_shows_what_was_hidden():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    viewport.push(RunResult(beams=(_ref_side_beam("main_beam"),)))
    viewport.hide_ref_sides()

    viewport.show_ref_sides()

    assert len(connection.shown) == 3 * 6
    assert len(connection.shown_tags) == 6


def test_a_debug_mark_is_pushed_labelled_and_distinguishable_from_beam_geometry():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mark = DebugMark(label="candidate", geometry=Point(1, 2, 3))

    viewport.push(RunResult(beams=(), debug_marks=(mark,)))

    assert connection.calls == [(mark.geometry, DEBUG_MARK_POINT_MATERIAL)]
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


def test_a_mark_absent_from_a_run_is_hidden_not_left_lingering():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    first_mark = DebugMark(label="only-in-first-run", geometry=Point(0, 0, 0))

    viewport.push(RunResult(beams=(), debug_marks=(first_mark,)))
    viewport.push(RunResult(beams=(), debug_marks=()))  # the branch that drew it wasn't taken this time

    assert first_mark.geometry in connection.hidden
    assert first_mark.geometry not in connection.shown  # never explicitly re-shown, just left hidden


def test_hide_debug_marks_hides_only_debug_marks_not_beam_or_ref_side_geometry():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    beam = _ref_side_beam("main_beam")
    mark = DebugMark(label="candidate", geometry=Point(1, 2, 3))
    viewport.push(RunResult(beams=(beam,), debug_marks=(mark,)))

    viewport.hide_debug_marks()

    assert connection.hidden == [mark.geometry]
    assert not any(g is beam.mesh for g in connection.hidden)


def test_show_debug_marks_shows_what_was_hidden():
    connection = _FakeConnection()
    viewport = Viewport(connection, spawned=False)
    mark = DebugMark(label="candidate", geometry=Point(1, 2, 3))
    viewport.push(RunResult(beams=(), debug_marks=(mark,)))
    viewport.hide_debug_marks()

    viewport.show_debug_marks()

    assert mark.geometry in connection.shown
    assert "candidate" in [tag.text for tag in connection.shown_tags]
