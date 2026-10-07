"""What a module says about itself without being run - `joint_editor.outline`.

The question the extension asks of every Python file opened, so the answers
have to hold for code that does not import, or does not even parse.
"""

from __future__ import annotations

import io
import json

from joint_editor import outline as outline_module
from joint_editor.outline import ClassOutline
from joint_editor.outline import is_joint_module
from joint_editor.outline import outline
from tests.conftest import SYNTAX_ERROR_SOURCE
from tests.conftest import T_BUTT_JOINT_SOURCE


def test_a_class_on_an_imported_joint_counts_with_its_topology_left_to_the_import():
    # The source cannot say what TButtJoint supports; `joint_editor.stock`
    # asks compas_timber for that.
    assert outline(T_BUTT_JOINT_SOURCE) == (ClassOutline("MyTButtJoint", ("TButtJoint",), None),)


def test_a_declared_topology_is_read_off_the_class():
    source = """
from compas_timber.connections import Joint
from compas_timber.connections.solver import JointTopology


class Mine(Joint):
    SUPPORTED_TOPOLOGY = JointTopology.TOPO_X
"""
    assert outline(source) == (ClassOutline("Mine", ("Joint",), "TOPO_X"),)


def test_a_dotted_base_and_an_annotated_topology_are_read_too():
    source = """
import compas_timber.connections


class Mine(compas_timber.connections.Joint):
    SUPPORTED_TOPOLOGY: int = TOPO_L
"""
    assert outline(source) == (ClassOutline("Mine", ("Joint",), "TOPO_L"),)


def test_a_subclass_of_a_candidate_counts_and_inherits_its_topology():
    # `Detail` is named like nothing in particular - it counts because its
    # base is a joint defined just above it.
    source = """
class Base(Joint):
    SUPPORTED_TOPOLOGY = JointTopology.TOPO_T


class Detail(Base):
    pass
"""
    assert [(c.name, c.topology) for c in outline(source)] == [("Base", "TOPO_T"), ("Detail", "TOPO_T")]


def test_a_module_with_no_joint_is_not_a_joint_module():
    source = """
class Helper:
    pass


class Plate(Element):
    pass
"""
    assert not is_joint_module(source)


def test_a_class_nested_in_a_function_does_not_count():
    # The loader only finds top-level classes, so neither does this.
    source = """
def make():
    class Inner(Joint):
        pass
    return Inner
"""
    assert not is_joint_module(source)


def test_a_module_that_does_not_parse_is_still_recognised():
    assert is_joint_module(SYNTAX_ERROR_SOURCE)
    assert outline(SYNTAX_ERROR_SOURCE) == (ClassOutline("MyTButtJoint", ("TButtJoint",), None),)


def test_run_as_a_module_it_answers_on_stdout(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(T_BUTT_JOINT_SOURCE))

    assert outline_module.main() == 0

    assert json.loads(capsys.readouterr().out) == {
        "joint_module": True,
        "classes": [{"name": "MyTButtJoint", "topology": None}],
    }
