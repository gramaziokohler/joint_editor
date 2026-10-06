"""The shipped Starter has to keep working.

It is the first thing anyone runs, and the only content in the repo that a
developer gets a copy of rather than reads - so a compas_timber change that
breaks it should fail the suite here rather than in someone's first five
minutes with the tool. Everything below runs what `scaffold` actually
writes, not the template it writes it from.
"""
from __future__ import annotations

import json

import pytest

from joint_editor.cli import main
from joint_editor.fixture import Fixture
from joint_editor.loader import select_joint_class
from joint_editor.loop import diagnostics_from_result
from joint_editor.params import joint_params
from joint_editor.run import run
from joint_editor.schema import FIXTURE_SCHEMA_FILENAME
from joint_editor.starter import InvalidModuleNameError
from joint_editor.starter import StarterExistsError
from joint_editor.starter import class_name_for
from joint_editor.starter import scaffold


def y_range(beam) -> tuple[float, float]:
    """The beam mesh's extent along Y - the axis the Starter's cut moves along."""
    mesh = beam.mesh
    assert mesh is not None
    ys = [mesh.vertex_coordinates(v)[1] for v in mesh.vertices()]
    return min(ys), max(ys)


@pytest.fixture
def scaffolded(tmp_path):
    return scaffold(tmp_path / "my_t_lap.py")


@pytest.fixture
def starter_source(scaffolded) -> str:
    return scaffolded[0].read_text()


@pytest.fixture
def starter_fixture(scaffolded) -> Fixture:
    return Fixture.from_json(scaffolded[1])


def test_scaffolding_writes_the_module_and_its_fixture_side_by_side(tmp_path, scaffolded):
    module_path, fixture_path = scaffolded

    assert module_path == tmp_path / "my_t_lap.py"
    assert fixture_path == tmp_path / "my_t_lap.fixture.json"
    assert json.loads(fixture_path.read_text())["$schema"] == f"./{FIXTURE_SCHEMA_FILENAME}"
    assert (tmp_path / FIXTURE_SCHEMA_FILENAME).exists()


def test_the_fixture_suffix_follows_the_extensions_setting(tmp_path):
    _, fixture_path = scaffold(tmp_path / "my_joint.py", fixture_suffix=".jef.json")

    assert fixture_path == tmp_path / "my_joint.jef.json"


def test_the_class_is_named_after_the_module(starter_source, starter_fixture, scaffolded):
    joint_class = select_joint_class(
        starter_source, str(scaffolded[0]), preferred_name=starter_fixture.joint_class
    )

    assert joint_class.__name__ == "MyTLapJoint"
    assert "StarterTButtJoint" not in starter_source


@pytest.mark.parametrize(
    ("stem", "expected"),
    [("my_t_lap", "MyTLapJoint"), ("corner_joint", "CornerJoint"), ("x", "XJoint")],
)
def test_class_names(stem, expected):
    assert class_name_for(stem) == expected


def test_the_starter_runs_clean_on_its_first_run(starter_source, starter_fixture, scaffolded):
    result = run(starter_source, starter_fixture, filename=str(scaffolded[0]))

    assert result.load_failure is None
    assert diagnostics_from_result(result) == ()
    assert result.debug_marks == ()
    assert len(result.beams) == 2
    for beam in result.beams:
        assert beam.live
        assert beam.mesh is not None
        assert beam.errors == ()


def test_the_starter_butts_the_main_beam_against_the_cross_beam(starter_source, starter_fixture, scaffolded):
    """The cut has to keep the beam and discard the offcut, not the reverse.

    A `JackRafterCut` keeps the material behind its plane's normal, and a
    reference side's normal points out of its beam - so getting this
    backwards leaves a 30 mm stub rather than a 570 mm beam, while still
    reporting a perfectly successful Run.
    """
    result = run(starter_source, starter_fixture, filename=str(scaffolded[0]))

    main_beam = result.beams[0]
    assert main_beam.role == "main_beam"

    # The cross beam spans y in [-30, 30], so the main beam starts at its face.
    start, end = y_range(main_beam)
    assert start == pytest.approx(30.0)
    assert end == pytest.approx(600.0)


def test_the_starter_setback_opens_a_gap(starter_source, starter_fixture, scaffolded):
    """`setback` is the Starter's one real parameter - the thing a developer
    changes in the Fixture to watch a Run happen."""
    setback = 40.0
    fixture = Fixture(
        beams=starter_fixture.beams,
        role_bindings=starter_fixture.role_bindings,
        params={"setback": setback},
    )

    result = run(starter_source, fixture, filename=str(scaffolded[0]))

    start, _ = y_range(result.beams[0])
    assert start == pytest.approx(30.0 + setback)


def test_the_starter_setback_is_reported_editable(starter_source, starter_fixture, scaffolded):
    """Editability follows the annotation, so dropping `setback`'s `: float`
    would leave it silently pinned to its default - and the docstring tells
    people to change it."""
    joint_class = select_joint_class(
        starter_source, str(scaffolded[0]), preferred_name=starter_fixture.joint_class
    )

    specs = {spec.name: spec for spec in joint_params(joint_class, starter_fixture.role_bindings.keys())}
    assert specs["setback"].editable


def test_the_commented_out_debug_line_works_once_uncommented(starter_source, starter_fixture, scaffolded):
    """Nobody discovers the debug channel from documentation, so the Starter
    ships the call commented out - and it has to work when someone acts on it."""
    assert "        # debug.show(" in starter_source
    enabled = starter_source.replace("# debug.show(", "debug.show(")

    result = run(enabled, starter_fixture, filename=str(scaffolded[0]))

    assert result.load_failure is None
    assert [mark.label for mark in result.debug_marks] == ["cutting-plane"]


def test_the_starter_carries_no_serialization_hooks(starter_source):
    """Required to round-trip a joint, irrelevant to the live loop - and a
    Starter opening with them teaches the wrong thing first."""
    assert "def restore_elements_from_keys" not in starter_source
    assert "def _set_unset_attributes" not in starter_source


def test_scaffolding_never_overwrites_a_module(tmp_path):
    module_path = tmp_path / "my_joint.py"
    module_path.write_text("# mine\n")

    with pytest.raises(StarterExistsError):
        scaffold(module_path)

    assert module_path.read_text() == "# mine\n"
    assert not (tmp_path / "my_joint.fixture.json").exists()


def test_scaffolding_never_overwrites_a_fixture_or_leaves_half_a_pair(tmp_path):
    fixture_path = tmp_path / "my_joint.fixture.json"
    fixture_path.write_text("{}\n")

    with pytest.raises(StarterExistsError):
        scaffold(tmp_path / "my_joint.py")

    assert fixture_path.read_text() == "{}\n"
    assert not (tmp_path / "my_joint.py").exists()


@pytest.mark.parametrize("name", ["my-joint.py", "class.py", "my_joint.txt", "2nd_joint.py"])
def test_a_name_that_cannot_be_imported_is_refused(tmp_path, name):
    with pytest.raises(InvalidModuleNameError):
        scaffold(tmp_path / name)

    assert list(tmp_path.iterdir()) == []


def test_the_cli_prints_the_paths_it_wrote(tmp_path, capsys):
    assert main(["new", str(tmp_path / "my_joint.py")]) == 0

    assert capsys.readouterr().out.splitlines() == [
        str(tmp_path / "my_joint.py"),
        str(tmp_path / "my_joint.fixture.json"),
    ]


def test_the_cli_refuses_a_second_scaffold(tmp_path, capsys):
    main(["new", str(tmp_path / "my_joint.py")])
    capsys.readouterr()

    assert main(["new", str(tmp_path / "my_joint.py")]) == 1
    assert "not overwriting" in capsys.readouterr().err
