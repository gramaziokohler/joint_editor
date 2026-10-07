from __future__ import annotations

from typing import Optional

from compas_timber.connections import LMiterJoint
from compas_timber.connections import TButtJoint
from compas_timber.elements import Beam  # noqa: TC002 - the annotations below are strings resolved against this module

from joint_editor.params import guess_role_bindings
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


def test_a_joint_with_untyped_roles_gets_its_first_parameters_bound_in_order():
    assert guess_role_bindings(LMiterJoint, 2) == {"beam_a": 0, "beam_b": 1}


def test_parameters_annotated_as_beams_are_bound_wherever_they_are():
    # Beams last, in either spelling of Optional - neither position nor a
    # name is what found them.
    class Annotated(TButtJoint):
        def __init__(self, depth: float = 1.0, top: Beam | None = None, bottom: Optional[Beam] = None, **kwargs):  # noqa: UP045
            super().__init__(main_beam=top, cross_beam=bottom, **kwargs)

    assert guess_role_bindings(Annotated, 2) == {"top": 0, "bottom": 1}
