from compas.geometry import Point

from tests.conftest import T_FIXTURE_DICT, t_fixture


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
