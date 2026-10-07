"""Which Fixture a Run uses when a Joint Module has none of its own - `joint_editor.stock`."""

from __future__ import annotations

import json

import pytest

from joint_editor.fixture import Fixture
from joint_editor.run import run
from joint_editor.stock import NO_BEAMS
from joint_editor.stock import STOCK_FIXTURES
from joint_editor.stock import choose_fixture
from joint_editor.stock import stock_fixture
from tests.conftest import SYNTAX_ERROR_SOURCE
from tests.conftest import T_BUTT_JOINT_SOURCE
from tests.conftest import T_FIXTURE_DICT


def _declaring(topology: str, name: str = "Mine") -> str:
    return f"""
from compas_timber.connections import Joint
from compas_timber.connections.solver import JointTopology


class {name}(Joint):
    SUPPORTED_TOPOLOGY = JointTopology.{topology}
"""


@pytest.fixture
def unpaired(tmp_path):
    """Where a module's own Fixture would be, with nothing there."""
    return tmp_path / "mine.fixture.json"


@pytest.mark.parametrize("topology", sorted(STOCK_FIXTURES))
def test_every_stock_fixture_is_two_beams_that_name_no_roles(topology):
    fixture = stock_fixture(topology)

    assert fixture is not None
    assert len(fixture.beams) == 2
    # A Stock Fixture cannot know what the class calls its beams.
    assert fixture.role_bindings == {}


def test_a_fixture_beside_the_module_wins(unpaired):
    unpaired.write_text(json.dumps(T_FIXTURE_DICT))

    choice = choose_fixture(_declaring("TOPO_X"), unpaired)

    assert choice.fixture == Fixture.from_dict(T_FIXTURE_DICT)
    assert choice.label == "mine.fixture.json"
    assert not choice.stock


def test_without_one_the_declared_topology_picks_the_stock_fixture(unpaired):
    choice = choose_fixture(_declaring("TOPO_X"), unpaired)

    assert choice.fixture == stock_fixture("TOPO_X")
    assert choice.label == "stock X"
    assert choice.stock


def test_a_topology_inherited_from_compas_timber_is_asked_of_compas_timber(unpaired):
    choice = choose_fixture(T_BUTT_JOINT_SOURCE, unpaired)

    assert choice.label == "stock T"


def test_a_topology_with_no_stock_fixture_says_where_one_would_go(unpaired):
    choice = choose_fixture(_declaring("TOPO_Y"), unpaired)

    assert choice.fixture is None
    assert "Y" in choice.problem
    assert "mine.fixture.json" in choice.problem


def test_a_class_that_declares_no_topology_is_told_to(unpaired):
    source = """
from compas_timber.connections import Joint


class Mine(Joint):
    pass
"""
    choice = choose_fixture(source, unpaired)

    assert choice.fixture is None
    assert "SUPPORTED_TOPOLOGY" in choice.problem


def test_classes_that_disagree_on_topology_get_no_stock_fixture(unpaired):
    choice = choose_fixture(_declaring("TOPO_L", "First") + _declaring("TOPO_T", "Second"), unpaired)

    assert choice.fixture is None
    assert "different topologies" in choice.problem


def test_a_buffer_mid_keystroke_keeps_the_fixture_it_had(unpaired):
    before = choose_fixture(T_BUTT_JOINT_SOURCE, unpaired)

    assert choose_fixture(SYNTAX_ERROR_SOURCE, unpaired, fallback=before) is before


def test_a_buffer_that_never_parsed_runs_against_no_beams_to_report_the_syntax_error(unpaired):
    choice = choose_fixture(SYNTAX_ERROR_SOURCE, unpaired)

    assert choice.fixture is NO_BEAMS
    assert run(SYNTAX_ERROR_SOURCE, choice.fixture).load_failure is not None


def test_a_joint_runs_against_its_stock_fixture_with_its_roles_guessed(unpaired):
    choice = choose_fixture(T_BUTT_JOINT_SOURCE, unpaired)

    result = run(T_BUTT_JOINT_SOURCE, choice.fixture, filename="mine.py")

    assert result.load_failure is None
    assert [beam.live for beam in result.beams] == [True, True]
    assert [beam.role for beam in result.beams] == ["main_beam", "cross_beam"]
