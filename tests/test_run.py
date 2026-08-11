import dataclasses

import pytest
from compas.datastructures import Mesh
from compas_brep import Brep
from compas_timber.connections.butt_joint import CutPlaneSpec

from joint_editor.loader import AmbiguousJointClass
from joint_editor.run import run
from tests.conftest import AMBIGUOUS_BUTT_JOINT_SOURCE, T_BUTT_JOINT_SOURCE, t_fixture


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
    with pytest.raises(AmbiguousJointClass):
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
