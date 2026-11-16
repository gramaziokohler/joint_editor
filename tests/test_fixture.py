from __future__ import annotations

import json

from compas.geometry import Frame
from compas.geometry import Point
from compas.tolerance import TOL
from compas_timber.connections.butt_joint import CutPlaneSpec

from joint_editor.fixture import Fixture
from joint_editor.schema import FIXTURE_SCHEMA_FILENAME
from tests.conftest import T_FIXTURE_DICT
from tests.conftest import t_fixture


def test_parses_beams_role_bindings_and_params():
    fixture = t_fixture()

    assert len(fixture.beams) == 2
    assert fixture.beams[0].width == 60
    assert fixture.beams[0].height == 120
    assert fixture.beams[0].centerline.start == Point(0, 0, 0)
    assert fixture.beams[0].centerline.end == Point(1000, 0, 0)
    assert fixture.role_bindings == {"main_beam": 0, "cross_beam": 1}
    assert fixture.params == {}


def test_params_default_to_empty_when_absent():
    data = {k: v for k, v in T_FIXTURE_DICT.items() if k != "params"}
    fixture = t_fixture().__class__.from_dict(data)

    assert fixture.params == {}


def test_params_are_carried_through():
    data = dict(T_FIXTURE_DICT, params={"mill_depth": 10})
    fixture = t_fixture().__class__.from_dict(data)

    assert fixture.params == {"mill_depth": 10}


def test_joint_class_defaults_to_none_when_absent():
    fixture = t_fixture()

    assert fixture.joint_class is None


def test_joint_class_is_carried_through():
    data = dict(T_FIXTURE_DICT, joint_class="MyJoint")
    fixture = t_fixture().__class__.from_dict(data)

    assert fixture.joint_class == "MyJoint"


def test_with_joint_class_stores_the_choice_without_mutating_the_original():
    fixture = t_fixture()

    chosen = fixture.with_joint_class("MyJoint")

    assert chosen.joint_class == "MyJoint"
    assert fixture.joint_class is None


def test_to_json_and_from_json_round_trip_beams_role_bindings_params_and_joint_class(tmp_path):
    fixture = t_fixture().with_joint_class("MyJoint")
    fixture = fixture.__class__(
        beams=fixture.beams,
        role_bindings=fixture.role_bindings,
        params={"mill_depth": 10.0},
        joint_class=fixture.joint_class,
    )
    path = tmp_path / "fixture.json"

    fixture.to_json(path)
    reloaded = fixture.__class__.from_json(path)

    assert reloaded.beams == fixture.beams
    assert reloaded.role_bindings == fixture.role_bindings
    assert reloaded.params == fixture.params
    assert reloaded.joint_class == fixture.joint_class


def test_a_compas_data_param_round_trips_through_json(tmp_path):
    spec = CutPlaneSpec(Frame([0.0, 0.0, 5.0], [0.966, 0.0, 0.259], [0.0, 1.0, 0.0]))
    base = t_fixture()
    fixture = base.__class__(
        beams=base.beams,
        role_bindings=base.role_bindings,
        params={"butt_plane_spec": spec},
    )
    path = tmp_path / "fixture.json"

    fixture.to_json(path)
    reloaded = fixture.__class__.from_json(path)

    reloaded_spec = reloaded.params["butt_plane_spec"]
    assert isinstance(reloaded_spec, CutPlaneSpec)
    assert TOL.is_allclose(_frame_values(reloaded_spec.local_frame), _frame_values(spec.local_frame))


def test_to_json_publishes_the_fixture_schema_alongside_and_references_it(tmp_path):
    fixture = t_fixture()
    path = tmp_path / "fixture.json"

    fixture.to_json(path)

    schema_path = tmp_path / FIXTURE_SCHEMA_FILENAME
    assert schema_path.exists()

    written = json.loads(path.read_text())
    assert written["$schema"] == f"./{FIXTURE_SCHEMA_FILENAME}"


def test_a_fixture_may_leave_its_role_bindings_to_be_guessed():
    data = {key: value for key, value in T_FIXTURE_DICT.items() if key != "role_bindings"}

    assert Fixture.from_dict(data).role_bindings == {}


def _frame_values(frame):
    return list(frame.point) + list(frame.xaxis) + list(frame.yaxis)


def test_z_vector_is_optional_round_trips_and_orients_the_beam(tmp_path):
    data = json.loads(json.dumps(T_FIXTURE_DICT))
    assert "z_vector" not in Fixture.from_dict(data).to_dict()["beams"][0]

    data["beams"][0]["z_vector"] = [0, 1, 1]
    path = tmp_path / "f.fixture.json"
    Fixture.from_dict(data).to_json(path)
    spec = Fixture.from_json(path).beams[0]

    assert list(spec.z_vector) == [0, 1, 1]
    zaxis = spec.to_beam().frame.zaxis
    assert TOL.is_close(zaxis.y, zaxis.z)
    assert TOL.is_zero(zaxis.x)
