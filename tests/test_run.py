from compas.datastructures import Mesh
from compas_brep import Brep

from joint_editor.run import run
from tests.conftest import T_BUTT_JOINT_SOURCE, t_fixture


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
