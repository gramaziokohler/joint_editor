from __future__ import annotations

import dataclasses

import pytest
from compas.datastructures import Mesh
from compas.geometry import Frame
from compas.geometry import Point
from compas.tolerance import TOL
from compas_brep import Brep
from compas_timber.connections.butt_joint import CutPlaneSpec

from joint_editor.loader import AmbiguousJointClassError
from joint_editor.probes import PROBE_LIMIT
from joint_editor.probes import REPR_LIMIT
from joint_editor.probes import Probe
from joint_editor.result import BeamJoiningFailure
from joint_editor.result import FeatureFailure
from joint_editor.result import GeometryFailure
from joint_editor.result import LoadFailure
from joint_editor.result import SyntaxFailure
from joint_editor.run import check
from joint_editor.run import evaluate
from joint_editor.run import run
from joint_editor.stock import stock_fixtures
from tests.conftest import AMBIGUOUS_BUTT_JOINT_SOURCE
from tests.conftest import CRASHING_FEATURE_SOURCE
from tests.conftest import DEBUG_MARK_SOURCE
from tests.conftest import FEATURE_FAILURE_SOURCE
from tests.conftest import PROBE_SOURCE
from tests.conftest import RAISE_AT_CLASS_DEFINITION_SOURCE
from tests.conftest import SYNTAX_ERROR_SOURCE
from tests.conftest import T_BUTT_JOINT_SOURCE
from tests.conftest import non_intersecting_fixture
from tests.conftest import t_fixture


def _mesh_signature(mesh: Mesh):
    """A comparable fingerprint of a mesh's shape, independent of vertex/face key order."""
    return sorted(tuple(round(c, 9) for c in xyz) for xyz in mesh.vertices_attributes("xyz"))


def test_a_run_produces_one_beam_result_per_fixture_beam():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    assert len(result.beams) == 2


def test_beam_geometry_is_tessellated_to_a_mesh_not_a_brep():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    for beam in result.beams:
        assert isinstance(beam.mesh, Mesh)
        assert not isinstance(beam.mesh, Brep)
        assert beam.mesh.number_of_vertices() > 0
        assert beam.mesh.number_of_faces() > 0


def test_the_joints_features_are_applied():
    # TButtJoint cuts `main_beam` back to butt against `cross_beam`: its blank
    # spans x=0..1000, so a beam still spanning all the way to x=0 would mean
    # the cut never happened.
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    main_beam = next(b for b in result.beams if b.role == "main_beam")
    xs = [xyz[0] for xyz in main_beam.mesh.vertices_attributes("xyz")]

    assert min(xs) > 0


def test_swapping_role_bindings_changes_which_beam_is_cut():
    fixture = t_fixture()
    swapped = fixture.__class__(
        beams=fixture.beams,
        role_bindings={"main_beam": 1, "cross_beam": 0},
        params=fixture.params,
    )

    result = run(T_BUTT_JOINT_SOURCE, swapped)

    main_beam = next(b for b in result.beams if b.role == "main_beam")
    ys = [xyz[1] for xyz in main_beam.mesh.vertices_attributes("xyz")]

    assert min(ys) > 0


def test_running_the_same_source_and_fixture_twice_is_identical():
    fixture = t_fixture()

    first = run(T_BUTT_JOINT_SOURCE, fixture)
    second = run(T_BUTT_JOINT_SOURCE, fixture)

    assert [_mesh_signature(b.mesh) for b in first.beams] == [_mesh_signature(b.mesh) for b in second.beams]


def test_a_run_leaves_no_state_behind_for_the_next_run():
    fixture = t_fixture()
    other_source = """
from compas_timber.connections import LButtJoint


class MyLButtJoint(LButtJoint):
    pass
"""

    baseline = run(T_BUTT_JOINT_SOURCE, fixture)
    run(other_source, fixture)  # an unrelated Run of different source in between
    after = run(T_BUTT_JOINT_SOURCE, fixture)

    assert [_mesh_signature(b.mesh) for b in baseline.beams] == [_mesh_signature(b.mesh) for b in after.beams]


def test_a_scalar_param_value_changes_the_resulting_geometry_with_no_module_edit():
    fixture = t_fixture()
    milled = dataclasses.replace(fixture, params={"mill_depth": 20.0, "force_pocket": True})

    plain = run(T_BUTT_JOINT_SOURCE, fixture)
    with_pocket = run(T_BUTT_JOINT_SOURCE, milled)

    plain_main = next(b for b in plain.beams if b.role == "main_beam")
    pocket_main = next(b for b in with_pocket.beams if b.role == "main_beam")

    assert _mesh_signature(plain_main.mesh) != _mesh_signature(pocket_main.mesh)


def test_a_compas_data_param_round_trips_through_the_fixture_and_affects_geometry(tmp_path):
    fixture = t_fixture()
    angled = dataclasses.replace(
        fixture, params={"butt_plane_spec": CutPlaneSpec(Frame([0.0, 0.0, 0.0], [0.940, 0.0, 0.342], [0.0, 1.0, 0.0]))}
    )

    fixture_path = tmp_path / "fixture.json"
    angled.to_json(fixture_path)
    reloaded = angled.__class__.from_json(fixture_path)

    reloaded_spec = reloaded.params["butt_plane_spec"]
    assert isinstance(reloaded_spec, CutPlaneSpec)
    original_spec = angled.params["butt_plane_spec"]
    assert TOL.is_allclose(_frame_values(reloaded_spec.local_frame), _frame_values(original_spec.local_frame))

    plain = run(T_BUTT_JOINT_SOURCE, fixture)
    from_reloaded_fixture = run(T_BUTT_JOINT_SOURCE, reloaded)

    plain_main = next(b for b in plain.beams if b.role == "main_beam")
    angled_main = next(b for b in from_reloaded_fixture.beams if b.role == "main_beam")

    assert _mesh_signature(plain_main.mesh) != _mesh_signature(angled_main.mesh)


def test_a_module_with_several_candidates_and_no_stored_choice_raises_ambiguous():
    with pytest.raises(AmbiguousJointClassError):
        run(AMBIGUOUS_BUTT_JOINT_SOURCE, t_fixture())


def test_a_stored_joint_class_choice_selects_among_several_candidates_and_persists():
    fixture = t_fixture().with_joint_class("Second")

    result = run(AMBIGUOUS_BUTT_JOINT_SOURCE, fixture)
    baseline = run(T_BUTT_JOINT_SOURCE, t_fixture())

    result_main = next(b for b in result.beams if b.role == "main_beam")
    baseline_main = next(b for b in baseline.beams if b.role == "main_beam")

    # `Second` hardcodes mill_depth/force_pocket, so its output differs from
    # the plain joint - proof the stored choice actually picked `Second`.
    assert _mesh_signature(result_main.mesh) != _mesh_signature(baseline_main.mesh)
    assert fixture.joint_class == "Second"


def test_a_syntax_error_produces_no_geometry_and_marks_every_beam_stale():
    result = run(SYNTAX_ERROR_SOURCE, t_fixture())

    assert isinstance(result.load_failure, SyntaxFailure)
    assert result.load_failure.line is not None
    assert len(result.beams) == 2
    assert all(beam.mesh is None for beam in result.beams)
    assert all(beam.live is False for beam in result.beams)


def test_a_raise_during_class_definition_produces_no_geometry_and_marks_every_beam_stale():
    result = run(RAISE_AT_CLASS_DEFINITION_SOURCE, t_fixture())

    assert isinstance(result.load_failure, LoadFailure)
    assert "boom during class body" in result.load_failure.traceback
    assert len(result.beams) == 2
    assert all(beam.mesh is None for beam in result.beams)
    assert all(beam.live is False for beam in result.beams)


def test_a_beam_joining_error_leaves_un_featured_beams_live_with_the_error_attached():
    result = run(T_BUTT_JOINT_SOURCE, non_intersecting_fixture())

    assert result.load_failure is None
    assert len(result.beams) == 2
    for beam in result.beams:
        assert beam.live is True
        assert beam.mesh is not None
        assert beam.mesh.number_of_faces() > 0  # un-featured: still the plain blank box
        assert any(isinstance(error, BeamJoiningFailure) for error in beam.errors)


RAISES_IN_ADD_FEATURES_SOURCE = """
from compas_timber.connections import TButtJoint
from compas_timber.errors import BeamJoiningError


class MyTButtJoint(TButtJoint):
    def add_features(self):
        raise {error}
"""


# A ValueError is the case that matters: `process_joinery()` replaces it with
# a BeamJoiningError of its own that never passed through the module.
@pytest.mark.parametrize(
    "error", ["BeamJoiningError(self.elements, self, debug_info='no')", "ValueError('does not intersect')"]
)
def test_a_joint_that_fails_in_add_features_points_at_the_line_it_failed_on(error):
    source = RAISES_IN_ADD_FEATURES_SOURCE.format(error=error)
    result = run(source, t_fixture(), filename="my_joint.py")

    assert result.load_failure is None
    failures = [error for beam in result.beams for error in beam.errors if isinstance(error, BeamJoiningFailure)]
    assert failures
    assert all(failure.line == 8 for failure in failures)


def test_a_failed_feature_keeps_the_beams_geometry_and_flags_it_live():
    plain = run(T_BUTT_JOINT_SOURCE, t_fixture())
    result = run(FEATURE_FAILURE_SOURCE, t_fixture())

    assert result.load_failure is None
    plain_main = next(b for b in plain.beams if b.role == "main_beam")
    main = next(b for b in result.beams if b.role == "main_beam")

    assert main.live is True
    assert main.mesh is not None
    # The successful cut (shared with the plain joint) is still there - the
    # beam is not reverted to its unfeatured blank just because a later,
    # unrelated feature failed.
    assert _mesh_signature(main.mesh) == _mesh_signature(plain_main.mesh)
    assert any(isinstance(error, FeatureFailure) for error in main.errors)

    cross = next(b for b in result.beams if b.role == "cross_beam")
    assert cross.live is True
    assert cross.errors == ()


def test_liveness_is_decided_per_beam_not_per_run():
    # Only `main_beam` gets the broken feature; `cross_beam` must stay clean.
    result = run(FEATURE_FAILURE_SOURCE, t_fixture())

    main = next(b for b in result.beams if b.role == "main_beam")
    cross = next(b for b in result.beams if b.role == "cross_beam")

    assert main.live is True
    assert cross.live is True
    assert len(main.errors) == 1
    assert len(cross.errors) == 0


def test_a_beam_whose_geometry_raises_is_stale_and_leaves_the_others_live():
    result = run(CRASHING_FEATURE_SOURCE, t_fixture(), filename="my_joint.py")

    assert result.load_failure is None
    main = next(b for b in result.beams if b.role == "main_beam")
    assert main.live is False
    assert main.mesh is None
    # `BrokenFeature.apply` is in the module, so the failure has a line of it to point at.
    assert main.errors == (GeometryFailure(message="AttributeError: synthetic crash", line=8),)
    assert main.blank is not None
    assert len(main.ref_sides) == 6

    cross = next(b for b in result.beams if b.role == "cross_beam")
    assert cross.live is True
    assert cross.mesh is not None
    assert cross.errors == ()


def test_every_beam_gets_one_ref_side_frame_per_side_with_the_correct_index():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    for beam in result.beams:
        assert [rs.index for rs in beam.ref_sides] == [1, 2, 3, 4, 5, 6]
        for ref_side in beam.ref_sides:
            assert isinstance(ref_side.frame, Frame)
            assert ref_side.xsize > 0
            assert ref_side.ysize > 0


def test_ref_side_frames_are_present_even_when_the_module_fails_to_load():
    # Reference sides are a function of the beam blank alone (centerline,
    # width, height) - available even for the two failure classes that
    # produce no geometry at all.
    result = run(SYNTAX_ERROR_SOURCE, t_fixture())

    assert result.load_failure is not None
    for beam in result.beams:
        assert [rs.index for rs in beam.ref_sides] == [1, 2, 3, 4, 5, 6]


def test_a_label_emitted_once_per_beam_in_a_loop_yields_a_mark_per_call_not_one():
    result = run(DEBUG_MARK_SOURCE, t_fixture())

    considered = [m for m in result.debug_marks if m.label == "considered-beam"]
    assert len(considered) == 2  # once per beam (main_beam, cross_beam), same label
    assert all(isinstance(m.geometry, Point) for m in considered)


def test_a_label_from_a_branch_not_taken_is_absent_from_the_run():
    result = run(DEBUG_MARK_SOURCE, t_fixture())  # default params: mill_depth is falsy

    assert not any(m.label == "mill-pocket" for m in result.debug_marks)


def test_a_label_from_a_branch_that_is_taken_appears():
    fixture = dataclasses.replace(t_fixture(), params={"mill_depth": 20.0})

    result = run(DEBUG_MARK_SOURCE, fixture)

    assert any(m.label == "mill-pocket" for m in result.debug_marks)


def test_debug_marks_are_empty_when_the_module_never_calls_debug_show():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    assert result.debug_marks == ()


def test_debug_marks_are_empty_when_the_module_fails_to_load():
    result = run(SYNTAX_ERROR_SOURCE, t_fixture())

    assert result.debug_marks == ()


# --- Debug Marks the viewport cannot draw -------------------------------

NON_GEOMETRY_MARK_SOURCE = """
from compas.geometry import Point
from compas_timber.connections import TButtJoint

import debug


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        debug.show(Point(0, 0, 0), "before")
        debug.show("just a string", "a-value")
        debug.show(Point(1, 1, 1), "after")
"""


def test_a_non_geometry_mark_does_not_take_the_later_marks_with_it():
    """The viewport identifies geometry by `.guid`, so a marked string raises
    mid-push and drops every mark after it. Rejecting it here keeps one bad
    call from costing the whole Run's debug output."""
    result = run(NON_GEOMETRY_MARK_SOURCE, t_fixture())

    assert [mark.label for mark in result.debug_marks] == ["before", "after"]


def test_a_non_geometry_mark_is_reported_rather_than_dropped_silently():
    result = run(NON_GEOMETRY_MARK_SOURCE, t_fixture())

    assert len(result.debug_mark_failures) == 1
    message = result.debug_mark_failures[0].message
    assert "a-value" in message
    assert "str" in message


UNDRAWABLE_DATA_SOURCE = """
import debug
from compas_timber.connections import TButtJoint
from compas_timber.fabrication import JackRafterCut


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        cut = JackRafterCut()
        debug.show(cut, "a-cut")
        debug.show(self.main_beam, "a-beam")
"""


def test_a_marked_processing_or_beam_is_reported_and_not_drawn():
    """COMPAS `Data` both, but the viewport raises partway through drawing either."""
    result = run(UNDRAWABLE_DATA_SOURCE, t_fixture())

    assert result.debug_marks == ()
    reported = [m.message.split(")")[0] for m in result.debug_mark_failures]
    assert reported == ["debug.show('a-cut'", "debug.show('a-beam'"]


def test_a_probed_processing_is_reported_and_not_drawn():
    probe = Probe(name="cut", line=_probe_line(UNDRAWABLE_DATA_SOURCE, "cut"))

    result = run(UNDRAWABLE_DATA_SOURCE, t_fixture(), probe=probe)

    assert [(p.name, p.drawable) for p in result.probes] == [("cut", False)]
    assert result.debug_marks == ()


# --- Probes: what the cursor's variable held ----------------------------


def _probe_line(source: str, name: str) -> int:
    """The 1-based line `name` is assigned on in `source`."""
    for number, text in enumerate(source.split("\n"), 1):
        if text.strip().startswith(f"{name} ="):
            return number
    message = f"no assignment to {name!r} in the source"
    raise AssertionError(message)


def test_a_probed_geometry_variable_is_reported_and_also_drawn():
    # Both, and that is the point of the feature: the Panel says what it is,
    # the viewport shows it, and neither needed a `debug.show()` in the file.
    source = PROBE_SOURCE
    probe = Probe(name="origin", line=_probe_line(source, "origin"))

    result = run(source, t_fixture(), probe=probe)

    assert [(p.name, p.drawable) for p in result.probes] == [("origin", True)]
    assert [(m.label, type(m.geometry).__name__) for m in result.debug_marks] == [("origin", "Point")]


def test_a_probed_plain_value_is_reported_and_is_not_a_failure():
    # Unlike `debug.show()`, which reports a non-Drawable as a warning
    # because someone wrote a draw call for it. Nobody wrote this one.
    source = PROBE_SOURCE
    probe = Probe(name="count", line=_probe_line(source, "count"))

    result = run(source, t_fixture(), probe=probe)

    assert [(p.name, p.value, p.drawable) for p in result.probes] == [("count", "4", False)]
    assert result.debug_marks == ()
    assert result.debug_mark_failures == ()


def test_a_probed_line_in_a_loop_is_observed_once_per_pass_in_order():
    source = PROBE_SOURCE
    probe = Probe(name="considered", line=_probe_line(source, "considered"))

    result = run(source, t_fixture(), probe=probe)

    assert [p.value for p in result.probes] == ["61.0", "61.0"]  # once per beam


def test_a_probed_line_in_a_branch_not_taken_is_observed_never():
    source = PROBE_SOURCE
    probe = Probe(name="pocket", line=_probe_line(source, "pocket"))

    result = run(source, t_fixture(), probe=probe)  # default params: mill_depth is falsy

    assert result.probes == ()


def test_a_probe_changes_nothing_about_the_geometry_the_run_produces():
    # The observation is inserted into the program, so this is the claim
    # that matters most: what you see is what the file produces.
    source = PROBE_SOURCE
    probe = Probe(name="origin", line=_probe_line(source, "origin"))

    without = run(source, t_fixture())
    with_probe = run(source, t_fixture(), probe=probe)

    assert without.probes == ()
    for plain, probed in zip(without.beams, with_probe.beams, strict=True):
        assert plain.mesh.to_vertices_and_faces() == probed.mesh.to_vertices_and_faces()


def test_a_probe_pointing_into_source_that_has_moved_on_observes_nothing():
    # The buffer is edited between the cursor moving and the Run happening,
    # routinely. Nothing to observe is not a failure.
    result = run(PROBE_SOURCE, t_fixture(), probe=Probe(name="origin", line=999))

    assert result.probes == ()
    assert result.load_failure is None


def test_a_probe_does_not_make_a_syntax_error_something_else():
    result = run(SYNTAX_ERROR_SOURCE, t_fixture(), probe=Probe(name="face", line=1))

    assert isinstance(result.load_failure, SyntaxFailure)
    assert result.probes == ()


def test_one_probe_cannot_flood_a_run_with_observations():
    # A probed line inside a mesh-building loop is tens of thousands of
    # values, each of which would be pickled out of the Worker and drawn.
    source = """
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        for i in range(1000):
            counted = i
"""

    result = run(source, t_fixture(), probe=Probe(name="counted", line=_probe_line(source, "counted")))

    assert len(result.probes) == PROBE_LIMIT


def test_a_value_whose_repr_raises_costs_its_own_line_and_nothing_else():
    source = """
from compas_timber.connections import TButtJoint


class Awkward:
    def __repr__(self):
        raise RuntimeError("no repr for you")


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        awkward = Awkward()
"""

    result = run(source, t_fixture(), probe=Probe(name="awkward", line=_probe_line(source, "awkward")))

    assert result.load_failure is None
    assert "repr raised RuntimeError" in result.probes[0].value


def test_a_long_repr_is_cut_to_one_line_for_the_panel():
    source = """
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        wordy = "x" * 5000
"""

    result = run(source, t_fixture(), probe=Probe(name="wordy", line=_probe_line(source, "wordy")))

    assert len(result.probes[0].value) == REPR_LIMIT


def test_an_exception_from_the_joints_own_code_is_a_failure_on_its_line_not_a_raise():
    # A typo in `__init__` raises only once the Run constructs the joint -
    # after the module has loaded fine - and is still the developer's to fix.
    source = """from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    def __init__(self, main_beam=None, cross_beam=None, **kwargs):
        super().__init__(main_beam=main_beam, cross_beam=cross_beam, **kwargs)
        self.side = ref_dside_index
"""
    result = run(source, t_fixture(), filename="my_joint.py")

    assert isinstance(result.load_failure, LoadFailure)
    assert result.load_failure.message == "NameError: name 'ref_dside_index' is not defined"
    assert result.load_failure.line == 7
    assert all(not beam.live for beam in result.beams)


def _frame_values(frame):
    return list(frame.point) + list(frame.xaxis) + list(frame.yaxis)


PARAMS_SOURCE = """
from compas_timber.connections import TButtJoint


class P(TButtJoint):
    def __init__(self, main_beam=None, cross_beam=None, depth: float = 20.0, count: int = 2,
                 flag: bool = False, label: str = "x", untyped=1.0, unset: float | None = None, **kwargs):
        super().__init__(main_beam, cross_beam, **kwargs)
        if depth < 0:
            raise ValueError("depth must not be negative")
"""


def test_a_run_reports_the_joints_numeric_and_bool_parameters_with_the_fixtures_values():
    fixture = dataclasses.replace(t_fixture(), params={"depth": 35.0})

    result = run(PARAMS_SOURCE, fixture)

    assert {p.name: p.value for p in result.params} == {"depth": 35.0, "count": 2, "flag": False}


def test_parameters_are_reported_even_when_the_joint_raised_so_a_bad_value_can_be_dragged_back():
    fixture = dataclasses.replace(t_fixture(), params={"depth": -1.0})

    result = run(PARAMS_SOURCE, fixture)

    assert result.load_failure is not None
    assert {p.name: p.value for p in result.params}["depth"] == -1.0
    assert all(beam.blank is not None for beam in result.beams)


def test_a_beam_carries_its_breps_edges_and_its_blanks_and_a_cut_tells_them_apart():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    def total(edges):
        return sum(edge.length for edge in edges)

    assert all(len(beam.blank_edges) == 12 for beam in result.beams)  # a box
    assert any(total(beam.edges) != pytest.approx(total(beam.blank_edges)) for beam in result.beams)


def test_each_beam_is_named_on_top_and_away_from_the_other_beams():
    fixture = t_fixture()
    result = run(T_BUTT_JOINT_SOURCE, fixture)

    for spec, beam in zip(fixture.beams, result.beams, strict=True):
        middle = spec.centerline.midpoint
        others = [s.centerline.midpoint for s in fixture.beams if s is not spec]
        assert beam.label_point is not None
        assert beam.label_point.z > middle.z  # above the beam, not inside it
        # Further from the other beam than the beam's own middle is.
        assert beam.label_point.distance_to_point(others[0]) > middle.distance_to_point(others[0])


# ---- An agent's evaluate (ADR-0018) -----------------------------------------------------------


def test_evaluate_answers_with_the_repr_of_the_value_against_the_joint():
    evaluation = evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "type(self).__name__")

    assert evaluation.ok
    assert evaluation.text == "'MyTButtJoint'"
    assert evaluation.geometry is None


def test_evaluate_sees_the_modules_own_names_and_self_inside_a_comprehension():
    evaluation = evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "[b is self.main_beam for b in self.elements]")

    assert evaluation.ok
    assert evaluation.text == "[True, False]"
    assert evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "TButtJoint.__name__").text == "'TButtJoint'"


def test_evaluate_hands_back_geometry_it_can_draw():
    evaluation = evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "self.main_beam.centerline")

    assert evaluation.ok
    assert evaluation.geometry is not None
    assert evaluation.geometry.start == Point(0, 0, 0)


def test_evaluate_reports_what_the_expression_raised():
    evaluation = evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "self.no_such_thing")

    assert not evaluation.ok
    assert evaluation.text.startswith("AttributeError")


def test_evaluate_still_answers_about_a_joint_that_failed_to_join():
    evaluation = evaluate(T_BUTT_JOINT_SOURCE, non_intersecting_fixture(), "self.main_beam.width")

    assert evaluation.ok
    assert evaluation.text == "60.0"


def test_what_evaluate_does_to_its_joint_reaches_no_later_run():
    source = T_BUTT_JOINT_SOURCE + "\nLEFT_ALONE = 1\n"
    evaluate(source, t_fixture(), "globals().update(LEFT_ALONE=2)")

    assert evaluate(source, t_fixture(), "LEFT_ALONE").text == "1"


def test_a_check_refuses_a_fixture_whose_beams_meet_other_than_the_joint_supports():
    # The joint runs on the L, but Grasshopper's Model refuses a T joint there, so the strip must not say it works.
    on_l = stock_fixtures("TOPO_L")[0].fixture
    on_t = stock_fixtures("TOPO_T")[0].fixture

    assert check(T_BUTT_JOINT_SOURCE, on_l) == "The beams meet in L, not T: a Model refuses this joint here"
    assert check(T_BUTT_JOINT_SOURCE, on_t) is None
