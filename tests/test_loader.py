import pytest

from joint_editor.loader import load_joint_class


def test_finds_the_single_joint_subclass_defined_in_the_module():
    source = """
from compas_timber.connections import TButtJoint


class MyJoint(TButtJoint):
    pass
"""
    joint_class = load_joint_class(source, filename="my_joint.py")

    assert joint_class.__name__ == "MyJoint"


def test_an_imported_base_class_is_not_a_candidate():
    # TButtJoint is imported, not defined here - only MyJoint should be found,
    # even though TButtJoint is itself a `Joint` subclass sitting in scope.
    source = """
from compas_timber.connections import TButtJoint


class MyJoint(TButtJoint):
    pass
"""
    joint_class = load_joint_class(source, filename="my_joint.py")

    assert joint_class.__name__ != "TButtJoint"


def test_a_module_with_no_joint_subclass_raises():
    with pytest.raises(ValueError):
        load_joint_class("x = 1\n", filename="empty.py")


def test_a_module_with_several_joint_subclasses_raises():
    source = """
from compas_timber.connections import Joint


class First(Joint):
    pass


class Second(Joint):
    pass
"""
    with pytest.raises(ValueError):
        load_joint_class(source, filename="ambiguous.py")


def test_two_runs_of_different_sources_do_not_see_each_others_definitions():
    # Purity of the loading step itself: each call gets its own fresh namespace.
    first_source = """
from compas_timber.connections import TButtJoint


class First(TButtJoint):
    pass
"""
    second_source = """
from compas_timber.connections import LButtJoint


class Second(LButtJoint):
    pass
"""
    first = load_joint_class(first_source, filename="a.py")
    second = load_joint_class(second_source, filename="b.py")

    assert first.__name__ == "First"
    assert second.__name__ == "Second"
