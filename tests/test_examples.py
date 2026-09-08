"""The shipped Starter has to keep working.

It is the first thing anyone runs (README, "Quick start"), and it is the only
content in the repo that a developer copies rather than reads - so a
compas_timber change that breaks it should fail the suite here rather than
in someone's first five minutes with the tool.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from joint_editor.fixture import Fixture
from joint_editor.loader import select_joint_class
from joint_editor.loop import diagnostics_from_result
from joint_editor.params import joint_params
from joint_editor.run import run

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
STARTER_MODULE = EXAMPLES / "starter_t_butt.py"
STARTER_FIXTURE = EXAMPLES / "starter_t_butt.fixture.json"


def y_range(beam) -> tuple[float, float]:
    """The beam mesh's extent along Y - the axis the Starter's cut moves along."""
    mesh = beam.mesh
    assert mesh is not None
    ys = [mesh.vertex_coordinates(v)[1] for v in mesh.vertices()]
    return min(ys), max(ys)


@pytest.fixture
def starter_source() -> str:
    return STARTER_MODULE.read_text()


@pytest.fixture
def starter_fixture() -> Fixture:
    return Fixture.from_json(STARTER_FIXTURE)


def test_starter_runs_clean(starter_source, starter_fixture):
    result = run(starter_source, starter_fixture, filename=str(STARTER_MODULE))

    assert result.load_failure is None
    # Errors only. A `debug.show()` of a plain value warns, and this file is
    # also a scratchpad someone is actively poking at - that should not read
    # as the shipped Starter being broken.
    assert [d for d in diagnostics_from_result(result) if d.severity == "error"] == []
    assert len(result.beams) == 2
    for beam in result.beams:
        assert beam.live
        assert beam.mesh is not None
        assert beam.errors == ()


def test_starter_butts_the_main_beam_against_the_cross_beam(starter_source, starter_fixture):
    """The cut has to keep the beam and discard the offcut, not the reverse.

    A `JackRafterCut` keeps the material behind its plane's normal, and a
    reference side's normal points out of its beam - so getting this
    backwards leaves a 30 mm stub rather than a 570 mm beam, while still
    reporting a perfectly successful Run.
    """
    result = run(starter_source, starter_fixture, filename=str(STARTER_MODULE))

    main = result.beams[0]
    assert main.role == "main_beam"

    # The cross beam spans y in [-30, 30], so the main beam starts at its face.
    start, end = y_range(main)
    assert start == pytest.approx(30.0)
    assert end == pytest.approx(600.0)


def test_starter_setback_opens_a_gap(starter_source, starter_fixture):
    """`setback` is the Starter's one real parameter - the thing a developer
    changes in the Fixture to watch a Run happen."""
    setback = 40.0
    fixture = Fixture(
        beams=starter_fixture.beams,
        role_bindings=starter_fixture.role_bindings,
        params={"setback": setback},
    )

    result = run(starter_source, fixture, filename=str(STARTER_MODULE))

    start, _ = y_range(result.beams[0])
    assert start == pytest.approx(30.0 + setback)


def test_starter_setback_is_reported_editable(starter_source, starter_fixture):
    """Editability follows the annotation, so dropping `setback`'s `: float`
    would leave it silently pinned to its default - and the README tells
    people to change it."""
    joint_class = select_joint_class(
        starter_source, str(STARTER_MODULE), preferred_name=starter_fixture.joint_class
    )

    specs = {spec.name: spec for spec in joint_params(joint_class, starter_fixture.role_bindings.keys())}
    assert specs["setback"].editable


def test_starter_debug_line_produces_a_mark(starter_source, starter_fixture):
    """The `debug.show()` line ships commented out, so uncommenting it is a
    documented next step - it has to actually work when someone does."""
    # A no-op if the line is already active, so this holds whichever way the
    # shipped file currently has it.
    enabled = starter_source.replace("# debug.show(", "debug.show(")

    result = run(enabled, starter_fixture, filename=str(STARTER_MODULE))

    assert result.load_failure is None
    assert [mark.label for mark in result.debug_marks] == ["cutting-plane"]
