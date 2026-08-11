from joint_editor.fixture import Fixture

# A T configuration: `main_beam` runs along X, `cross_beam` runs along Y and
# crosses it at the midpoint - matching TButtJoint/LButtJoint's SUPPORTED_TOPOLOGY.
T_FIXTURE_DICT = {
    "beams": [
        {"centerline": [[0, 0, 0], [1000, 0, 0]], "width": 60, "height": 120},
        {"centerline": [[500, 0, 0], [500, 1000, 0]], "width": 60, "height": 120},
    ],
    "role_bindings": {"main_beam": 0, "cross_beam": 1},
}

T_BUTT_JOINT_SOURCE = """
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    pass
"""

# Two candidates with observably different behaviour, so a test can tell
# which one a stored `joint_class` choice actually selected.
AMBIGUOUS_BUTT_JOINT_SOURCE = """
from compas_timber.connections import TButtJoint


class First(TButtJoint):
    pass


class Second(TButtJoint):
    def __init__(self, main_beam=None, cross_beam=None, **kwargs):
        super().__init__(main_beam=main_beam, cross_beam=cross_beam, mill_depth=20.0, force_pocket=True, **kwargs)
"""


def t_fixture() -> Fixture:
    return Fixture.from_dict(T_FIXTURE_DICT)
