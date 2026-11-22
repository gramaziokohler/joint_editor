from __future__ import annotations

from compas.geometry import Line
from compas.geometry import Point

from joint_editor.analysis import analyse
from joint_editor.fixture import BeamSpec
from joint_editor.result import ANALYSES
from joint_editor.run import run
from tests.conftest import T_BUTT_JOINT_SOURCE
from tests.conftest import t_fixture


def _beams():
    return [spec.to_beam() for spec in t_fixture().beams]


def test_every_analysis_is_drawn_for_both_directions_of_a_pair():
    layers = analyse(_beams(), ["main", "cross"])

    assert set(layers) == set(ANALYSES)
    # Four long sides each way; ends are ignored, as the utilities do by default.
    assert len(layers["incidence"]) == 8
    assert all(isinstance(mark.geometry, Point) for mark in layers["incidence"])
    assert {mark.geometry.__class__ for mark in layers["towards"]} == {Line}
    assert [mark.label for mark in layers["towards"] if mark.label] == ["main → cross", "cross → main"]


def test_a_towards_label_hangs_off_the_arrows_tail_not_its_middle():
    """Arrows of a pair point into the same joint, so mid-shaft labels crowd together there."""
    tail, rest = (mark.geometry for mark in analyse(_beams(), ["main", "cross"])["towards"][:2])
    assert isinstance(tail, Line) and isinstance(rest, Line)

    assert tail.end == rest.start  # one shaft, in two pieces
    assert tail.length < rest.length / 5  # so the label, at the tail's middle, sits by the arrow's start


def test_the_facing_side_is_the_one_marked_and_there_is_one_per_direction():
    facing = [mark.label for mark in analyse(_beams(), ["main", "cross"])["incidence"] if mark.label.startswith("▶")]

    assert len(facing) == 2
    assert facing[0] == "▶ side 4: 0° to main"


def test_a_pair_the_utilities_cannot_answer_for_draws_nothing_rather_than_failing():
    parallel = [
        BeamSpec(Line([0, 0, 0], [1000, 0, 0]), 60, 120).to_beam(),
        BeamSpec(Line([0, 0, 0], [1000, 0, 0]), 60, 120).to_beam(),
    ]

    layers = analyse(parallel, ["a", "b"])

    assert all(isinstance(marks, tuple) for marks in layers.values())


def test_a_run_carries_its_analysis_labelled_by_role():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    assert any("main_beam" in mark.label for mark in result.analysis["incidence"])
