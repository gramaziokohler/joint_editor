from __future__ import annotations

from compas_timber.connections import TButtJoint

from joint_editor.params import joint_params

_ROLE_NAMES = ("main_beam", "cross_beam")


def _spec(specs, name):
    return next(s for s in specs if s.name == name)


def test_role_bound_parameters_are_excluded():
    specs = joint_params(TButtJoint, _ROLE_NAMES)

    assert all(s.name not in _ROLE_NAMES for s in specs)


def test_a_json_native_scalar_parameter_is_editable():
    specs = joint_params(TButtJoint, _ROLE_NAMES)

    mill_depth = _spec(specs, "mill_depth")
    assert mill_depth.editable
    assert mill_depth.default is None

    force_pocket = _spec(specs, "force_pocket")
    assert force_pocket.editable
    assert force_pocket.default is False


def test_a_compas_data_parameter_is_editable():
    specs = joint_params(TButtJoint, _ROLE_NAMES)

    butt_plane_spec = _spec(specs, "butt_plane_spec")
    assert butt_plane_spec.editable
    assert butt_plane_spec.default is None


def test_a_parameter_with_no_resolvable_type_is_reported_not_editable_and_left_at_default():
    specs = joint_params(TButtJoint, _ROLE_NAMES)

    fastener = _spec(specs, "fastener")
    assert not fastener.editable
    assert fastener.default is None
