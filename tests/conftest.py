from __future__ import annotations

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

SYNTAX_ERROR_SOURCE = """
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint)
    pass
"""

RAISE_AT_CLASS_DEFINITION_SOURCE = """
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    raise ValueError("boom during class body")
"""

# Two beams that do not cross, so TButtJoint's plane/extension math fails and
# `process_joinery()` collects a `BeamJoiningError` for both - the beams stay
# un-featured (empty `features`) but Live.
NON_INTERSECTING_FIXTURE_DICT = {
    "beams": [
        {"centerline": [[0, 0, 0], [1000, 0, 0]], "width": 60, "height": 120},
        {"centerline": [[0, 500, 0], [1000, 500, 0]], "width": 60, "height": 120},
    ],
    "role_bindings": {"main_beam": 0, "cross_beam": 1},
}

# A joint that lets TButtJoint's real cut succeed, then attaches a feature
# engineered to fail - the beam keeps its successful cut and is flagged, not
# replaced by older or emptier geometry.
FEATURE_FAILURE_SOURCE = """
from compas_timber.connections import TButtJoint
from compas_timber.errors import FeatureApplicationError


class BrokenFeature:
    def apply(self, geometry, beam):
        raise FeatureApplicationError(None, geometry, "synthetic failure for testing")


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        self.main_beam.add_feature(BrokenFeature())
"""

# The same, but raising something `compas_timber` does not swallow.
CRASHING_FEATURE_SOURCE = FEATURE_FAILURE_SOURCE.replace(
    'FeatureApplicationError(None, geometry, "synthetic failure for testing")', 'AttributeError("synthetic crash")'
)


# Shows one mark per beam in a loop (the per-beam-loop sequence case: same
# label, several marks) plus a mark gated on `mill_depth`, which is 0/falsy
# by default - absent unless a Fixture sets it, proving a branch not taken
# leaves no mark rather than one lingering from elsewhere.
DEBUG_MARK_SOURCE = """
from compas.geometry import Point
from compas_timber.connections import TButtJoint

import debug


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        for beam in self.elements:
            debug.show(Point(0, 0, 0), "considered-beam")
        if self.mill_depth:
            debug.show(Point(1, 1, 1), "mill-pocket")
"""


# A joint whose `add_features()` binds a geometry variable, a plain-value
# variable, and one inside a per-beam loop - the three things a Probe can
# land on (ADR-0014). None of them is a literal, so none has a Knob.
PROBE_SOURCE = """
from compas.geometry import Point
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    def add_features(self):
        super().add_features()
        origin = Point(0, 0, 0)
        count = len(self.elements) * 2
        for beam in self.elements:
            considered = beam.width + 1
        if self.mill_depth:
            pocket = Point(1, 1, 1)
"""


# Loops forever inside `add_features()` - `process_joinery()` never returns,
# simulating the "accidental infinite loop" case a Worker leash (issue 06)
# must cut short.
HANG_SOURCE = """
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    def add_features(self):
        while True:
            pass
"""

# Aborts the interpreter from inside `add_features()` - simulating the OCC
# segfault-on-degenerate-boolean-input case a Worker (issue 06) must survive.
# `os.abort()` rather than an actual bad memory access: an equally real,
# equally uncatchable hard process death, but deterministic across platforms.
CRASH_SOURCE = """
import os
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    def add_features(self):
        os.abort()
"""


def t_fixture() -> Fixture:
    return Fixture.from_dict(T_FIXTURE_DICT)


def non_intersecting_fixture() -> Fixture:
    return Fixture.from_dict(NON_INTERSECTING_FIXTURE_DICT)
