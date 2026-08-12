import socket

from compas.datastructures import Mesh

from joint_editor.result import BeamResult, RunResult
from joint_editor.viewport import GHOST_MATERIAL, Viewport, _server_listening


class _FakeConnection:
    def __init__(self):
        self.calls: list[tuple] = []

    def add_geometry(self, geometry, material=None, metadata=None, actions=None):
        self.calls.append((geometry, material))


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
