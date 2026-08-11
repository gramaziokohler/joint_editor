"""The primary seam: a pure function from (Joint Module source, Fixture) to a Run result.

Per ADR-0002, every call gets a fresh module namespace and a freshly built
`TimberModel`; nothing survives between calls. This is what the whole design
rests on, and it is exercised with no VS Code, no Worker, and no viewport
present.
"""

from __future__ import annotations

from compas_timber.elements import Beam
from compas_timber.model import TimberModel

from .fixture import Fixture
from .loader import select_joint_class
from .result import BeamResult, RunResult


def run(source: str, fixture: Fixture, *, filename: str = "<joint_module>") -> RunResult:
    """Runs a Joint Module's class against a Fixture and returns its beams' geometry.

    Happy path only (issue 01): assumes the module loads and computes without
    error. Failure classification is issue 03. Class selection follows
    ADR-0011: the Fixture's stored `joint_class` disambiguates a module with
    several `Joint` subclasses; `NoJointClassFound`/`AmbiguousJointClass`
    (see `joint_editor.loader`) propagate to the caller uncaught.
    """
    joint_class = select_joint_class(source, filename, preferred_name=fixture.joint_class)

    model = TimberModel()
    beams = [Beam.from_centerline(spec.centerline, width=spec.width, height=spec.height) for spec in fixture.beams]
    for beam in beams:
        model.add_element(beam)

    role_kwargs = {role: beams[index] for role, index in fixture.role_bindings.items()}
    joint = joint_class(**role_kwargs, **fixture.params)
    model.add_joint(joint)
    model.process_joinery()

    roles_by_index: dict[int, list[str]] = {}
    for role, index in fixture.role_bindings.items():
        roles_by_index.setdefault(index, []).append(role)

    beam_results = tuple(
        BeamResult(
            mesh=beam.geometry.to_viewmesh(),
            role=", ".join(sorted(roles_by_index.get(i, []))) or None,
        )
        for i, beam in enumerate(beams)
    )
    return RunResult(beams=beam_results)
