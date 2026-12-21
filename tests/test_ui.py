"""What this project's panel actually says - the rules in `joint_editor.ui`,
as distinct from the mechanism they run on (`tests/test_panel.py`).

These are the tests that moved out of `test_viewport.py` when the staleness
readout stopped being a bespoke endpoint on the Viewport.
"""
from __future__ import annotations

from compas.datastructures import Mesh

from joint_editor.environment import EDITABLE
from joint_editor.environment import UNPACKAGED
from joint_editor.environment import Origin
from joint_editor.knobs import find_knob
from joint_editor.probes import PROBE_LIMIT
from joint_editor.probes import Probe
from joint_editor.result import BeamResult
from joint_editor.result import JointParam
from joint_editor.result import ProbeObservation
from joint_editor.result import RunResult
from joint_editor.ui import ANALYSIS
from joint_editor.ui import CURSOR
from joint_editor.ui import DISPLAY
from joint_editor.ui import ENVIRONMENT
from joint_editor.ui import FEATURES
from joint_editor.ui import FIXTURE
from joint_editor.ui import GEOMETRY
from joint_editor.ui import KNOB
from joint_editor.ui import LABELS
from joint_editor.ui import PARAM
from joint_editor.ui import PARAMS
from joint_editor.ui import PROBE
from joint_editor.ui import REF_SIDES
from joint_editor.ui import RENDER
from joint_editor.ui import SAVE_PARAMS
from joint_editor.ui import STATUS
from joint_editor.ui import EditorPanel

# The elements every panel has, in order, before anything the cursor adds.
STANDING = [ENVIRONMENT, FIXTURE, LABELS, REF_SIDES, FEATURES, RENDER, ANALYSIS, GEOMETRY]

def _beam(live: bool) -> BeamResult:
    # A Stale beam is one this Run produced no geometry for; the viewport
    # ghosts whatever it last drew for it.
    mesh = Mesh.from_vertices_and_faces([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]) if live else None
    return BeamResult(mesh=mesh, role=None, live=live)


def _group(panel: EditorPanel, name: str) -> dict:
    (group,) = [g for g in panel.state()["groups"] if g["name"] == name]
    return group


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
        "group": "status",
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
        "group": "cursor",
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


def test_the_knob_is_in_the_cursor_section_headed_with_its_line():
    panel = EditorPanel()

    _knob(panel, "depth = 12.0\n")

    assert [e["id"] for e in panel.state()["elements"]] == [*STANDING, KNOB]
    assert _element(panel, KNOB)["group"] == CURSOR
    assert _group(panel, CURSOR)["detail"] == "line 1"


def test_a_probe_heads_the_cursor_section_with_its_line_and_leaving_takes_it_away():
    panel = EditorPanel()

    panel.show_probe(Probe(name="face", line=7))
    assert _element(panel, PROBE)["group"] == CURSOR
    assert _group(panel, CURSOR)["detail"] == "line 7"

    panel.show_probe(None)
    assert "detail" not in _group(panel, CURSOR)


def test_a_cursor_on_nothing_bindable_leaves_the_panel_alone():
    panel = EditorPanel()

    _knob(panel, "print(depth)\n")

    assert [e["id"] for e in panel.state()["elements"]] == STANDING


def test_moving_the_cursor_off_a_variable_takes_its_control_away():
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\nprint(depth)\n", line=1)

    _knob(panel, "depth = 12.0\nprint(depth)\n", line=2)

    assert [e["id"] for e in panel.state()["elements"]] == STANDING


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
    _knob(panel, "depth = 12.0  # [0..40]\n")

    _knob(panel, "depth = 12.0  # [0..100]\n")

    assert _element(panel, KNOB)["max"] == 100.0


def test_a_knob_and_a_run_do_not_disturb_each_other():
    panel = EditorPanel()
    _knob(panel, "depth = 12.0\n")

    panel.show_run(RunResult(beams=(_beam(True),)))

    assert _element(panel, GEOMETRY)["value"] == "1 beam live"
    assert _element(panel, KNOB)["value"] == 12.0


# ---- the probe slot ----------------------------------------------------------------------------


def _probe_element(panel: EditorPanel) -> dict | None:
    found = [e for e in panel.state()["elements"] if e["id"] == PROBE]
    return found[0] if found else None


def _seen(value: str, *, drawable: bool = False) -> ProbeObservation:
    return ProbeObservation(name="face", value=value, drawable=drawable)


def test_a_probed_variable_is_acknowledged_before_it_is_answered():
    # The cursor arrives, the Run that observes it is milliseconds away, and
    # in between the variable should not go unmentioned.
    panel = EditorPanel()

    panel.show_probe(Probe(name="face", line=4))

    element = _probe_element(panel)
    assert element is not None
    assert (element["label"], element["value"]) == ("face", "waiting for a Run")


def test_what_the_run_saw_replaces_what_it_was_waiting_for():
    panel = EditorPanel()
    probe = Probe(name="face", line=4)
    panel.show_probe(probe)

    panel.show_probe(probe, [_seen("Frame(point=Point(x=0.0))", drawable=True)])

    assert _probe_element(panel)["value"] == "Frame(point=Point(x=0.0))"


def test_a_drawn_value_and_a_read_one_are_toned_differently():
    # The one distinction the readout has to carry: geometry is also in the
    # viewport, a number is only ever here.
    panel = EditorPanel()
    probe = Probe(name="face", line=4)

    panel.show_probe(probe, [_seen("Frame(...)", drawable=True)])
    drawn = _probe_element(panel)["tone"]
    panel.show_probe(probe, [_seen("4.0")])

    assert (drawn, _probe_element(panel)["tone"]) == ("ok", "muted")


def test_a_line_the_run_never_reached_says_so_rather_than_showing_nothing():
    # An empty readout and a variable holding an empty value look identical
    # otherwise, and they are entirely different things to have found out.
    panel = EditorPanel()
    probe = Probe(name="face", line=4)
    panel.show_probe(probe, [_seen("Frame(...)")])

    panel.show_probe(probe, [])

    assert _probe_element(panel)["value"] == "not reached this Run"


def test_a_run_that_saw_nothing_does_not_read_as_a_run_that_has_not_happened():
    # The two are one argument apart on the way in, and entirely different
    # findings on the way out: "your branch was not taken" against "wait".
    panel = EditorPanel()
    probe = Probe(name="face", line=4)

    panel.show_probe(probe)
    waiting = _probe_element(panel)["value"]
    panel.show_probe(probe, [])

    assert (waiting, _probe_element(panel)["value"]) == ("waiting for a Run", "not reached this Run")


def test_a_probed_line_in_a_loop_leads_with_how_many_times_it_ran():
    panel = EditorPanel()

    panel.show_probe(Probe(name="face", line=4), [_seen("1.0"), _seen("2.0"), _seen("3.0")])

    assert _probe_element(panel)["value"] == "3 values \u00b7 1.0"


def test_a_capped_sequence_does_not_claim_to_be_the_whole_of_it():
    panel = EditorPanel()

    panel.show_probe(Probe(name="face", line=4), [_seen("1.0")] * PROBE_LIMIT)

    assert _probe_element(panel)["value"].startswith(f"{PROBE_LIMIT}+ values")


def test_moving_the_cursor_off_a_probed_variable_takes_its_readout_away():
    panel = EditorPanel()
    panel.show_probe(Probe(name="face", line=4), [_seen("Frame(...)")])

    panel.show_probe(None)

    assert _probe_element(panel) is None


def test_moving_to_another_probed_variable_relabels_the_readout():
    panel = EditorPanel()
    panel.show_probe(Probe(name="face", line=4), [_seen("Frame(...)")])

    panel.show_probe(Probe(name="plane", line=9))

    assert _probe_element(panel)["label"] == "plane"


def test_a_probe_and_a_knob_do_not_disturb_each_other():
    # They are the two outcomes of one question, and the bridge offers at
    # most one at a time - but the panel must not lose one to the other.
    panel = EditorPanel()
    panel.show_knob(find_knob("depth = 12.0\n", 1), lambda value: None)

    panel.show_probe(Probe(name="face", line=4), [_seen("Frame(...)")])

    ids = [e["id"] for e in panel.state()["elements"]]
    assert ids == [*STANDING, KNOB, PROBE]


def _element(panel: EditorPanel, element_id: str) -> dict:
    (element,) = [e for e in panel.state()["elements"] if e["id"] == element_id]
    return element


def test_the_panel_says_which_compas_timber_drew_it():
    panel = EditorPanel()

    panel.show_environment(Origin(EDITABLE, "2.2.0", "/dev/compas_timber/src/compas_timber", "/dev/compas_timber"))

    assert _element(panel, ENVIRONMENT) == {
        "type": "readout",
        "id": ENVIRONMENT,
        "label": "compas_timber",
        "group": "status",
        "value": "2.2.0 · editable",
        "tone": "muted",
        "icon": "package",
        "mono": "label",
    }


def test_a_compas_timber_with_no_package_behind_it_is_flagged():
    # Nobody can say which version drew this, which is worth a glance.
    panel = EditorPanel()

    panel.show_environment(Origin(UNPACKAGED, location="/somewhere/compas_timber"))

    assert _element(panel, ENVIRONMENT)["tone"] == "warn"


def test_the_ref_sides_toggle_reports_each_flip():
    flips = []
    panel = EditorPanel(on_ref_sides=flips.append)

    panel.handle(REF_SIDES, False)
    panel.handle(REF_SIDES, False)  # a renderer re-posting what it has is not a flip
    panel.handle(REF_SIDES, True)

    assert flips == [False, True]


def test_the_display_controls_report_each_change():
    features, modes = [], []
    panel = EditorPanel(on_features=features.append, on_render_mode=modes.append)

    panel.handle(FEATURES, False)
    panel.handle(RENDER, "wireframe")
    panel.handle(RENDER, "wireframe")  # re-posted, not changed
    panel.handle(RENDER, "shaded")

    assert features == [False]
    assert modes == ["wireframe", "shaded"]
    assert _element(panel, RENDER)["options"] == ["shaded", "wireframe", "ghosted"]


def test_joint_parameters_get_controls_that_update_in_place_and_keep_ints_ints():
    turned, saved = [], []
    panel = EditorPanel(
        on_param=lambda name, value: turned.append((name, value)), on_save_params=lambda: saved.append(1)
    )
    panel.show_params((JointParam("depth", 20.0), JointParam("count", 2), JointParam("flag", False)))
    depth = panel[PARAM + "depth"]
    assert _element(panel, PARAM + "depth")["max"] == 40.0
    assert _element(panel, PARAM + "flag")["type"] == "toggle"
    assert SAVE_PARAMS not in panel

    panel.handle(PARAM + "count", 3.4)
    panel.handle(PARAM + "flag", True)
    panel.show_params((JointParam("depth", 30.0), JointParam("count", 3)), unsaved=2)

    assert turned == [("count", 3), ("flag", True)]
    assert panel[PARAM + "depth"] is depth  # same slider, moved: a drag survives its own Run
    assert PARAM + "flag" not in panel
    panel.handle(SAVE_PARAMS, None)
    assert saved == [1]


def test_a_parameter_dragged_to_the_end_of_its_range_gets_a_wider_one_in_the_same_place():
    panel = EditorPanel()
    panel.show_params((JointParam("setback", 0.0), JointParam("depth", 20.0)))
    slider = panel[PARAM + "setback"]
    assert _element(panel, PARAM + "setback")["max"] == 1.0

    panel.show_params((JointParam("setback", 1.0), JointParam("depth", 20.0)))

    assert panel[PARAM + "setback"] is slider
    assert _element(panel, PARAM + "setback")["max"] == 2.0
    assert [e["id"] for e in panel.state()["elements"]][-2:] == [PARAM + "setback", PARAM + "depth"]


def test_each_element_lands_in_its_group_and_each_group_in_its_slot():
    panel = EditorPanel()
    panel.show_params([JointParam("setback", 1.0)], unsaved=1)
    _knob(panel, "depth = 12.0\n")
    groups = {e["id"]: e.get("group") for e in panel.state()["elements"]}

    def members(group: str) -> set[str]:
        return {i for i, g in groups.items() if g == group}

    assert members(STATUS) == {ENVIRONMENT, FIXTURE, GEOMETRY}
    assert members(DISPLAY) == {LABELS, REF_SIDES, FEATURES, RENDER, ANALYSIS}
    assert members(PARAMS) == {PARAM + "setback", SAVE_PARAMS}
    assert members(CURSOR) == {KNOB}
    slots = {g["name"]: (g["slot"], g.get("title")) for g in panel.state()["groups"]}
    assert slots[STATUS] == ("status", None)
    assert slots[DISPLAY] == ("toolbar", None)
    assert slots[PARAMS] == ("card", "Parameters")
    assert slots[CURSOR] == ("card", "At cursor")
