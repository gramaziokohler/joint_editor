"""Trials: the presets they run on, the grid they plan, and what the bridge does with them (ADR-0025)."""

from __future__ import annotations

import pytest

from joint_editor import trials
from joint_editor.presets import PRESETS
from joint_editor.presets import Preset
from joint_editor.presets import build
from joint_editor.presets import preset_fixtures
from joint_editor.result import JointParam
from joint_editor.situation import situation
from joint_editor.stock import fixtures_for
from joint_editor.stock import stock_fixtures
from joint_editor.stock import trial_fixtures
from joint_editor.timeline.templates import TEMPLATES
from tests.test_timeline import DRAWN_T
from tests.test_timeline import _design
from tests.test_timeline import _source
from tests.test_timeline import _with_drawn_beams
from tests.test_timeline import editor  # noqa: F401 - the fixture

# --- Presets -----------------------------------------------------------------


@pytest.mark.parametrize("topology", ["TOPO_T", "TOPO_L", "TOPO_X"])
def test_every_stock_topology_gets_more_situations_than_the_strip_shows(topology):
    stock = stock_fixtures(topology)
    presets = preset_fixtures(stock)

    assert len(presets) >= 15
    assert not {named.name for named in presets} & {named.name for named in stock}
    assert all(named.preset and not named.own and named.id.startswith("preset:") for named in presets)


def test_a_preset_is_the_square_fixture_in_its_situation():
    square = stock_fixtures("TOPO_T")[0].fixture

    meeting = situation(build(Preset("x", angle=60, slope=30), square).beams)

    assert (meeting.angle, meeting.slope) == (pytest.approx(60), pytest.approx(30))


def test_a_rolled_beam_keeps_its_height_square_to_its_axis_and_turned_by_the_roll():
    square = stock_fixtures("TOPO_T")[0].fixture

    beam = build(Preset("x", roll=45), square).beams[0]

    axis = beam.centerline.direction.unitized()
    assert abs(beam.z_vector.dot(axis)) < 1e-6
    assert beam.z_vector.dot([0, 0, 1]) == pytest.approx(2**-0.5, abs=1e-6)


def test_a_preset_with_sections_changes_only_the_sections():
    square = stock_fixtures("TOPO_T")[0].fixture

    beams = build(Preset("x", sections=((100, 200), (60, 100))), square).beams

    assert [(beam.width, beam.height) for beam in beams] == [(100, 200), (60, 100)]
    assert [beam.centerline for beam in beams] == [beam.centerline for beam in square.beams]


def test_two_presets_that_come_out_the_same_are_tried_once():
    # On an X both beams run through: 75° and 105° are one crossing.
    names = [named.name for named in preset_fixtures(stock_fixtures("TOPO_X"))]

    assert len(names) < len(PRESETS)
    assert not ("75°" in names and "105°" in names)


def test_trials_run_on_the_strip_and_then_the_presets(tmp_path):
    source = _source()

    tried = trial_fixtures(source, tmp_path / "joint.fixture.json")

    strip = fixtures_for(source, tmp_path / "joint.fixture.json")
    assert tried[: len(strip)] == strip
    assert all(named.preset for named in tried[len(strip) :])


# --- The grid ----------------------------------------------------------------


def test_a_number_is_tried_at_its_ranges_ends_or_half_again_either_way():
    assert trials.values(trials.TrialParam("depth", 20, low=5, high=40)) == (5, 40)
    assert trials.values(trials.TrialParam("depth", 20)) == (10, 30)
    assert trials.values(trials.TrialParam("depth", 20.0)) == (10.0, 30.0)
    assert trials.values(trials.TrialParam("gap", 0)) == ()


def test_a_yes_no_parameter_is_tried_the_other_way():
    assert trials.values(trials.TrialParam("flip", True)) == (False,)


def test_the_columns_are_the_joint_as_it_is_and_then_one_parameter_moved_at_a_time():
    params = (trials.TrialParam("depth", 20), trials.TrialParam("flip", False))

    found = trials.columns(params)

    assert [column.id for column in found] == [trials.AS_IS, "depth=10", "depth=30", "flip=yes"]
    assert [column.params for column in found] == [{}, {"depth": 10}, {"depth": 30}, {"flip": True}]


def test_a_timelines_exposed_numbers_are_moved_and_its_worked_out_ones_are_not():
    design = TEMPLATES["notched_t_butt"][2]()
    design["parameters"][0]["min"], design["parameters"][0]["max"] = "5", "40"
    design["parameters"].append({"name": "twice", "expression": "mill_depth * 2", "kind": "length", "exposed": True})
    design["parameters"].append({"name": "hidden", "expression": "3", "kind": "length", "exposed": False})

    found = trials.from_design(design)

    assert found == (trials.TrialParam("mill_depth", 20, 5.0, 40.0),)


def test_a_hand_written_joints_parameters_are_the_ones_its_run_reported():
    assert trials.from_run((JointParam("gap", 2.5),)) == (trials.TrialParam("gap", 2.5),)


# --- In the bridge -------------------------------------------------------------


def _done(state):
    return state["trials"]["status"] == "done"


def test_trials_run_every_fixture_at_every_column_and_one_can_be_drawn(editor):  # noqa: F811
    editor.open(_design("notched_t_butt"))
    editor.run()

    assert editor.act("trials_run")["notice"] is None
    state = editor.until(_done)["trials"]

    assert [column["id"] for column in state["columns"]] == [trials.AS_IS, "mill_depth=10", "mill_depth=30"]
    assert {row["kind"] for row in state["rows"]} == {"stock", "preset"}
    assert state["done"] == state["total"] == len(state["rows"]) * 3
    assert all(len(state["cells"][row["id"]]) == 3 for row in state["rows"])
    assert state["cells"]["stock:90°"][trials.AS_IS]["status"] == "ok"

    editor.act("trials_view", row="preset:Thick on thin", column="mill_depth=30")
    editor.until(lambda state: state["trials"]["viewing"] == ["preset:Thick on thin", "mill_depth=30"])
    drawn = "trial · preset · Thick on thin · mill_depth 30"
    editor.until(lambda _: getattr(editor.bridge._last_choice.get(str(editor.path)), "label", None) == drawn)
    editor.until(lambda _: editor.bridge._current.beams[0].height == 200)

    editor.act("fixture", id="stock:60°")
    editor.until(lambda state: state["trials"]["viewing"] is None)


def test_trials_of_code_that_has_changed_since_are_left_unfinished(editor):  # noqa: F811
    editor.run()
    editor.act("trials_run")
    editor.until(_done)
    planned = (editor.source, str(editor.path), editor.bridge._trial_fixtures, editor.bridge._trial_columns, {})

    editor.bridge._source = editor.source + "# typed\n"
    editor.bridge._run_trials(planned)

    assert editor.bridge._trials["status"] == "stale"


def test_a_trial_not_in_the_grid_is_refused(editor):  # noqa: F811
    editor.run()

    assert "run them again" in editor.act("trials_view", row="preset:30°", column=trials.AS_IS)["notice"]


def test_a_joint_of_three_beams_is_tried_with_a_beam_for_each_role(editor):  # noqa: F811
    editor.run()
    editor.act("add_beam")
    editor.until(lambda state: state["design"] and len(state["design"]["roles"]) == 3)
    editor.run()

    assert editor.act("trials_run")["notice"] is None
    state = editor.until(_done)["trials"]

    assert all(len(named.fixture.beams) == 3 for named in editor.bridge._trial_fixtures)
    assert state["cells"]["stock:90°"][trials.AS_IS]["status"] == "ok"


def test_a_beam_added_while_a_trial_is_drawn_is_drawn_too(editor):  # noqa: F811
    editor.run()
    editor.act("trials_run")
    editor.until(_done)
    editor.act("trials_view", row="preset:30°", column=trials.AS_IS)

    editor.act("add_beam")
    assert editor.run()["pushed"]

    assert editor.bridge._last_choice[str(editor.path)].label == "trial · preset · 30°"
    assert len(editor.bridge._current.beams) == 3


def test_another_module_is_not_drawn_on_the_trial_of_the_last(editor):  # noqa: F811
    editor.run()
    editor.act("trials_run")
    editor.until(_done)
    editor.act("trials_view", row="preset:30°", column=trials.AS_IS)
    editor.run()

    editor.path = editor.folder / "other.py"
    assert editor.run()["pushed"]

    assert not editor.bridge._last_choice[str(editor.path)].label.startswith("trial")
    assert editor.until(lambda state: state["trials"]["viewing"] is None)["trials"]["status"] == "idle"


def test_the_beams_an_older_file_was_drawn_on_are_tried_too(editor):  # noqa: F811
    editor.fixture_path.unlink()
    editor.source = _with_drawn_beams(_design(), *DRAWN_T)
    editor.run()

    assert editor.act("trials_run")["notice"] is None

    assert "stock:As drawn" in [row["id"] for row in editor.until(_done)["trials"]["rows"]]


def test_a_zero_without_a_range_is_tried_at_the_joint_s_scale_where_it_is_known():
    setback = trials.TrialParam("setback", 0.0)
    assert trials.values(setback, zero_reach=120.0) == (120.0,)
    assert trials.values(setback) == ()
