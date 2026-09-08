"""What this project's panel actually says - the rules in `joint_editor.ui`,
as distinct from the mechanism they run on (`tests/test_panel.py`).

These are the tests that moved out of `test_viewport.py` when the staleness
readout stopped being a bespoke endpoint on the Viewport.
"""
from __future__ import annotations

from compas.datastructures import Mesh

from joint_editor.knobs import find_knob
from joint_editor.result import BeamResult
from joint_editor.result import RunResult
from joint_editor.ui import GEOMETRY
from joint_editor.ui import KNOB
from joint_editor.ui import EditorPanel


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


# ---- the knob slot -----------------------------------------------------------------------------


def _nothing(value):
    """A handler for tests about what the panel shows, not what a drag does."""


def _knob(panel: EditorPanel, source: str, line: int = 1):
    """Puts the cursor on `line` of `source`, as the bridge would."""
    knob = find_knob(source, line, previous=panel._knob)
    panel.show_knob(knob, _nothing)
    return knob


def _element(panel: EditorPanel, element_id: str) -> dict:
    (element,) = [e for e in panel.state()["elements"] if e["id"] == element_id]
    return element


def test_a_variable_with_a_control_puts_one_in_the_panel():
    panel = EditorPanel()

    _knob(panel, "depth = 12.0\n")

    assert _element(panel, KNOB) == {
        "type": "slider",
        "id": KNOB,
        # The variable's own name: the developer is looking at the line it
        # came from.
        "label": "depth",
        "min": 0.0,
        "max": 24.0,
        "step": 0.1,
        "value": 12.0,
    }


def test_a_knob_on_an_attribute_is_labelled_as_the_line_writes_it():
    panel = EditorPanel()

    _knob(panel, "class J:\n    def __init__(self):\n        self.taper = 4.0\n", line=3)

    assert _element(panel, KNOB)["label"] == "self.taper"


def test_an_increment_is_labelled_with_its_operator():
    panel = EditorPanel()

    _knob(panel, "self.setback += 10\n")

    assert _element(panel, KNOB)["label"] == "self.setback +="


def test_the_knob_sits_under_the_readout_that_says_whether_it_worked():
    panel = EditorPanel()

    _knob(panel, "depth = 12.0\n")

    assert [e["id"] for e in panel.state()["elements"]] == [GEOMETRY, KNOB]


def test_a_cursor_on_nothing_bindable_leaves_the_panel_alone():
    panel = EditorPanel()

    _knob(panel, "print(depth)\n")

    assert [e["id"] for e in panel.state()["elements"]] == [GEOMETRY]


def test_moving_the_cursor_off_a_variable_takes_its_control_away():
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\nprint(depth)\n", line=1)

    _knob(panel, "depth = 12.0\nprint(depth)\n", line=2)

    assert [e["id"] for e in panel.state()["elements"]] == [GEOMETRY]


def test_a_new_value_for_the_same_variable_updates_the_control_it_does_not_replace_it():
    # The whole point of `shape`: a slider rebuilt underneath a drag is a
    # drag that ends the moment it starts.
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\n")
    element = panel[KNOB]

    _knob(panel, "depth = 6.0\n")

    assert panel[KNOB] is element
    assert _element(panel, KNOB)["value"] == 6.0


def test_the_same_value_twice_does_not_rerender_the_panel():
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\n")
    before = panel.version

    _knob(panel, "depth = 12.0\n")

    assert panel.version == before


def test_moving_to_another_variable_replaces_the_control():
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\nwidth = 40.0\n", line=1)

    _knob(panel, "depth = 12.0\nwidth = 40.0\n", line=2)

    assert _element(panel, KNOB)["label"] == "width"
    assert _element(panel, KNOB)["max"] == 80.0


def test_the_knob_is_replaced_when_its_range_changes_under_it():
    # Editing the comment is how a developer changes the range; the element
    # carries the range, so this one does have to be rebuilt.
    panel = EditorPanel()
    _knob(panel, "depth = 12.0  # 0..40\n")

    _knob(panel, "depth = 12.0  # 0..100\n")

    assert _element(panel, KNOB)["max"] == 100.0


def test_a_knob_and_a_run_do_not_disturb_each_other():
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\n")

    panel.show_run(RunResult(beams=(_beam(True),)))

    assert _element(panel, GEOMETRY)["value"] == "1 beam live"
    assert _element(panel, KNOB)["value"] == 12.0
