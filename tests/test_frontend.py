"""The `frontend` module's one rule - what gets injected into the viewer's
`index.html` - plus the assumptions it makes about the installed
`compas_threejs`, which are the parts an upgrade can break silently.
"""
from __future__ import annotations

import pytest

from joint_editor import frontend


def test_injects_stylesheet_and_script_before_head_close():
    html = frontend.inject_overlay("<html><head><title>x</title></head><body></body></html>")

    assert "overlay.css" in html
    assert "overlay.js" in html
    assert html.index("overlay.css") < html.index("</head>")
    assert html.index("overlay.js") < html.index("</head>")


def test_injection_is_idempotent():
    once = frontend.inject_overlay("<html><head></head><body></body></html>")

    assert frontend.inject_overlay(once) == once


def test_document_without_head_is_an_error_rather_than_a_silent_pass_through():
    # Serving an un-injected page looks exactly like a broken overlay, so this
    # is the one place worth refusing rather than degrading.
    with pytest.raises(ValueError, match="no </head>"):
        frontend.inject_overlay("<html><body></body></html>")


def test_overlay_assets_exist_at_the_paths_the_injection_points_at():
    for asset in ("overlay.css", "overlay.js"):
        assert (frontend.overlay_dir() / asset).is_file()


def test_the_installed_compas_threejs_still_ships_an_injectable_frontend():
    # An upgrade that restructures the bundle breaks the overlay, and this is
    # the cheapest place to notice - `build_frontend` reads exactly this.
    index = frontend.stock_frontend_dir() / "index.html"

    assert index.is_file()
    assert "</head>" in index.read_text()


def test_build_frontend_copies_the_bundle_and_patches_its_index(tmp_path):
    built = frontend.build_frontend(tmp_path / "frontend")

    assert (built / "assets" / "index.js").is_file(), "the stock bundle must still be served"
    assert "overlay.js" in (built / "index.html").read_text()


def test_build_frontend_replaces_a_previous_build(tmp_path):
    target = tmp_path / "frontend"
    frontend.build_frontend(target)
    stale = target / "assets" / "stale-from-an-older-compas-threejs.js"
    stale.write_text("// left over")

    frontend.build_frontend(target)

    assert not stale.exists()

