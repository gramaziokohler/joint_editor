from __future__ import annotations

import dataclasses

import pytest
from compas.datastructures import Mesh
from compas.geometry import Frame
from compas.geometry import Point
from compas_brep import Brep
from compas_timber.connections.butt_joint import CutPlaneSpec

from joint_editor.loader import AmbiguousJointClassError
from joint_editor.result import BeamJoiningFailure
from joint_editor.result import FeatureFailure
from joint_editor.result import LoadFailure
from joint_editor.result import SyntaxFailure
from joint_editor.run import run
from tests.conftest import AMBIGUOUS_BUTT_JOINT_SOURCE
from tests.conftest import DEBUG_MARK_SOURCE
from tests.conftest import FEATURE_FAILURE_SOURCE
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
        fixture, params={"butt_plane_spec": CutPlaneSpec(ref_side_index=0, angle=20.0, offset=0.0)}
    )

    fixture_path = tmp_path / "fixture.json"
    angled.to_json(fixture_path)
    reloaded = angled.__class__.from_json(fixture_path)

    reloaded_spec = reloaded.params["butt_plane_spec"]
    assert isinstance(reloaded_spec, CutPlaneSpec)
    assert reloaded_spec.angle == 20.0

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


def test_every_beam_gets_one_ref_side_frame_per_side_with_the_correct_index():
    result = run(T_BUTT_JOINT_SOURCE, t_fixture())

    for beam in result.beams:
        assert [rs.index for rs in beam.ref_sides] == [1, 2, 3, 4, 5, 6]
        for ref_side in beam.ref_sides:
            assert isinstance(ref_side.frame, Frame)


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
