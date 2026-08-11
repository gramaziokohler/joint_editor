import socket

from joint_editor.viewport import _server_listening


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
