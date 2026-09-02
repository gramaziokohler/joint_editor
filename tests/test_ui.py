"""What this project's panel actually says - the rules in `joint_editor.ui`,
as distinct from the mechanism they run on (`tests/test_panel.py`).

These are the tests that moved out of `test_viewport.py` when the staleness
readout stopped being a bespoke endpoint on the Viewport.
"""

from compas.datastructures import Mesh

from joint_editor.result import BeamResult, RunResult
from joint_editor.ui import GEOMETRY, EditorPanel


def _beam(live: bool) -> BeamResult:
    # A Stale beam is one this Run produced no geometry for; the viewport
    # ghosts whatever it last drew for it.
    mesh = Mesh.from_vertices_and_faces([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]) if live else None
    return BeamResult(mesh=mesh, role=None, live=live)


def _readout(panel: EditorPanel) -> dict:
    (element,) = [e for e in panel.state()["elements"] if e["id"] == GEOMETRY]
    return element


def test_before_any_run_the_panel_says_it_is_waiting():
    # The overlay renders whatever this holds from the moment the page loads,
    # which is before the first Run has happened.
    assert _readout(EditorPanel())["value"] == "waiting for a Run"


def test_a_fully_live_run_reads_as_live():
    panel = EditorPanel()

    panel.show_run(RunResult(beams=(_beam(True), _beam(True))))

    assert _readout(panel) == {
        "type": "readout",
        "id": GEOMETRY,
        "label": "Geometry",
        "value": "2 beams live",
        "tone": "ok",
    }


def test_one_beam_is_not_pluralised():
    panel = EditorPanel()

    panel.show_run(RunResult(beams=(_beam(True),)))

    assert _readout(panel)["value"] == "1 beam live"


def test_a_partly_stale_run_names_both_counts():
    # Staleness is per beam (ADR-0004), so "stale" is never a property of the
    # whole picture unless every beam has it.
    panel = EditorPanel()

    panel.show_run(RunResult(beams=(_beam(True), _beam(True), _beam(False))))

    assert _readout(panel)["value"] == "2 live · 1 stale"
    assert _readout(panel)["tone"] == "warn"


def test_an_entirely_stale_run_reads_worse_than_a_partly_stale_one():
    # The fuse has burned through and everything on screen is from an older
    # Run - a worse state than "some of this is out of date".
    panel = EditorPanel()

    panel.show_run(RunResult(beams=(_beam(False), _beam(False))))

    assert _readout(panel)["value"] == "2 stale"
    assert _readout(panel)["tone"] == "bad"


def test_a_run_with_no_beams_says_so_rather_than_claiming_zero_are_live():
    panel = EditorPanel()

    panel.show_run(RunResult(beams=()))

    assert _readout(panel)["value"] == "no geometry"
    assert _readout(panel)["tone"] == "muted"


def test_a_run_that_says_the_same_thing_twice_does_not_rerender_the_panel():
    panel = EditorPanel()
    result = RunResult(beams=(_beam(True),))
    panel.show_run(result)
    before = panel.version

    panel.show_run(result)

    assert panel.version == before
