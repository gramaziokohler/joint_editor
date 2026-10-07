from __future__ import annotations

import pytest

from joint_editor.loader import AmbiguousJointClassError
from joint_editor.loader import NoJointClassFoundError
from joint_editor.loader import find_joint_classes
from joint_editor.loader import select_joint_class

_AMBIGUOUS_SOURCE = """
from compas_timber.connections import Joint


class First(Joint):
    pass


class Second(Joint):
    pass
"""


def test_finds_the_single_joint_subclass_defined_in_the_module():
    source = """
from compas_timber.connections import TButtJoint


class MyJoint(TButtJoint):
    pass
"""
    joint_class = select_joint_class(source, filename="my_joint.py")

    assert joint_class.__name__ == "MyJoint"


def test_a_single_candidate_is_selected_with_no_prompt_even_with_no_preferred_name():
    source = """
from compas_timber.connections import TButtJoint


class MyJoint(TButtJoint):
    pass
"""
    joint_class = select_joint_class(source, filename="my_joint.py", preferred_name=None)

    assert joint_class.__name__ == "MyJoint"


def test_an_imported_base_class_is_not_a_candidate():
    # TButtJoint is imported, not defined here - only MyJoint should be found,
    # even though TButtJoint is itself a `Joint` subclass sitting in scope.
    source = """
from compas_timber.connections import TButtJoint


class MyJoint(TButtJoint):
    pass
"""
    joint_class = select_joint_class(source, filename="my_joint.py")

    assert joint_class.__name__ != "TButtJoint"


def test_a_module_with_no_joint_subclass_raises_no_joint_class_found():
    with pytest.raises(NoJointClassFoundError):
        select_joint_class("x = 1\n", filename="empty.py")


def test_a_module_with_several_joint_subclasses_and_no_stored_choice_raises_ambiguous():
    with pytest.raises(AmbiguousJointClassError) as excinfo:
        select_joint_class(_AMBIGUOUS_SOURCE, filename="ambiguous.py")

    assert excinfo.value.candidates == ("First", "Second")


def test_a_stored_choice_selects_among_several_candidates():
    joint_class = select_joint_class(_AMBIGUOUS_SOURCE, filename="ambiguous.py", preferred_name="Second")

    assert joint_class.__name__ == "Second"


def test_an_unrecognised_stored_choice_still_raises_ambiguous():
    with pytest.raises(AmbiguousJointClassError):
        select_joint_class(_AMBIGUOUS_SOURCE, filename="ambiguous.py", preferred_name="Third")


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
    first = select_joint_class(first_source, filename="a.py")
    second = select_joint_class(second_source, filename="b.py")

    assert first.__name__ == "First"
    assert second.__name__ == "Second"


def test_a_module_inside_a_package_can_import_its_siblings_relatively(tmp_path, monkeypatch):
    # How every joint in compas_timber itself is written, and so what a
    # contributor opens.
    package = tmp_path / "my_joints"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "base.py").write_text(
        "from compas_timber.connections import TButtJoint\n\nclass Base(TButtJoint):\n    pass\n"
    )
    module = package / "mine.py"
    source = "from .base import Base\n\n\nclass Mine(Base):\n    pass\n"
    module.write_text(source)
    monkeypatch.syspath_prepend(str(tmp_path))

    assert [cls.__name__ for cls in find_joint_classes(source, str(module))] == ["Mine"]
