"""The primary seam: a pure function from (Joint Module source, Fixture) to a Run result.

Per ADR-0002, every call gets a fresh module namespace and a freshly built
`TimberModel`; nothing survives between calls. This is what the whole design
rests on, and it is exercised with no VS Code, no Worker, and no viewport
present.

Failure classification (issue 03, ADR-0004): four in-process failure classes,
only two of which produce no geometry at all. A syntax/import error or a
raise while the module's classes were being defined short-circuits into a
Stale `RunResult` with every Fixture beam mesh-less. A `BeamJoiningError`
from a joint, and a feature that fails to apply, both leave their beams Live
- `compas_timber` doesn't fail globally: `process_joinery()` collects
`BeamJoiningError`s and continues, and `Beam.compute_elementgeometry()`
swallows a failed feature's `FeatureApplicationError` and keeps the geometry
as it stood before that cut. Anything else raised while a beam's geometry is
computed leaves that beam alone Stale. Worker death (issue 06) is a separate boundary,
out of scope here.

The debug channel (issue 05, ADR-0003): `_DebugCollector` is the `Sink` this
Run activates via the separate `debug` package's `listen()` for the
duration of `process_joinery()`, so any `debug.show()` call a Joint Module
makes from inside `add_features()` lands on `RunResult.debug_marks` in call
order.

The Probe channel (ADR-0014) shares that collector and nothing else. A Run
given a `Probe` compiles an instrumented tree (`joint_editor.probes`) whose
inserted call is bound to `collector.observe` in the module's own globals -
not routed through the `debug` package's context variable, so it works
wherever the probed line happens to be: at module level while the classes
are being defined, in `__init__`, or inside `add_features()`. A probed value
that is a Drawable becomes a `DebugMark` under the variable's name as well,
which is what puts it in the viewport.
"""

from __future__ import annotations

import traceback
from dataclasses import replace
from typing import TYPE_CHECKING
from typing import Any

from compas.datastructures import Mesh
from compas.geometry import Point
from compas.geometry import Polyline
from compas_brep import Brep
from compas_timber.model import TimberModel

import debug
from joint_editor.analysis import analyse
from joint_editor.loader import AmbiguousJointClassError
from joint_editor.loader import NoJointClassFoundError
from joint_editor.loader import select_joint_class
from joint_editor.loop import diagnostics_from_result
from joint_editor.params import guess_role_bindings
from joint_editor.params import joint_params
from joint_editor.probes import OBSERVER
from joint_editor.probes import PROBE_LIMIT
from joint_editor.probes import REPR_LIMIT
from joint_editor.probes import instrument
from joint_editor.result import DRAWABLE_TYPES
from joint_editor.result import BeamJoiningFailure
from joint_editor.result import BeamResult
from joint_editor.result import DebugMark
from joint_editor.result import DebugMarkFailure
from joint_editor.result import Evaluation
from joint_editor.result import FeatureFailure
from joint_editor.result import GeometryFailure
from joint_editor.result import JointParam
from joint_editor.result import LoadFailure
from joint_editor.result import ProbeObservation
from joint_editor.result import RefSideFrame
from joint_editor.result import RunResult
from joint_editor.result import SyntaxFailure
from joint_editor.stock import supported_topology
from joint_editor.timeline.runtime import found_topology

# The Worker calls what it is asked for by its name in this module: the timeline's, too (ADR-0020).
from joint_editor.timeline.view import pick as timeline_pick
from joint_editor.timeline.view import point_at as timeline_point_at
from joint_editor.timeline.view import view as timeline_view

__all__ = ["check", "evaluate", "run", "timeline_pick", "timeline_point_at", "timeline_view"]

if TYPE_CHECKING:
    from collections.abc import Callable

    from compas_timber.elements import Beam

    from joint_editor.fixture import Fixture
    from joint_editor.probes import Probe


class _DebugCollector:
    """The `debug` package's `Sink` for one Run.

    Appends every `debug.show()` call in the order it happened, so a label
    emitted twice yields two marks (a sequence), not one.

    A call the viewport could not draw is diverted to `failures` instead of
    `marks`. `debug.show()` deliberately takes `Any` - the package knows
    nothing about viewports (ADR-0003) - so this is the first place that can
    tell, and it has to: a marked string, beam or processing would raise
    mid-push and take every later mark down with it.
    """

    def __init__(self) -> None:
        self.marks: list[DebugMark] = []
        self.failures: list[DebugMarkFailure] = []
        self.probes: list[ProbeObservation] = []

    def observe(self, name: str, value: Any) -> None:
        """Take one Probe observation: the value `name` held where it was bound.

        Not a `Sink` method - this one is called from the module's own
        globals, by the node `joint_editor.probes` inserted, rather than
        through the `debug` package.

        Unlike `record`, a value that is not a Drawable is not a failure
        here: nobody wrote a call, the cursor is simply on a variable
        holding a number, and the number is the answer. It reaches the Panel
        as a `repr` either way, and reaches the viewport as well when there
        is geometry to draw.
        """
        if len(self.probes) >= PROBE_LIMIT:
            return
        drawable = _is_drawable(value)
        if drawable:
            self.marks.append(DebugMark(label=name, geometry=value))
        self.probes.append(ProbeObservation(name=name, value=_short_repr(value), drawable=drawable))

    def record(self, geometry: Any, label: str) -> None:
        if not _is_drawable(geometry):
            # The value is carried in the message rather than dropped: a
            # developer marking an int wants to know what it was, and the
            # editor is the only surface v1 has for that. The viewport strip
            # this properly belongs on is `debug.value()`, which is v2.
            self.failures.append(
                DebugMarkFailure(
                    message=(
                        f"debug.show({label!r}) = {geometry!r} "
                        f"({type(geometry).__name__} is not geometry, so it is reported here "
                        f"rather than drawn; debug.value() is not in v1)"
                    )
                )
            )
            return
        self.marks.append(DebugMark(label=label, geometry=geometry))


def _short_repr(value: Any, limit: int = REPR_LIMIT) -> str:
    """`value` as one line of text for the Panel, however badly it behaves.

    A `repr` in the developer's own module is code like any other in it, so
    it can raise or run long; neither is allowed to cost the Run its result.
    """
    try:
        text = repr(value)
    except Exception as exc:  # noqa: BLE001 - a developer's own __repr__ is not this Run's failure
        return f"<{type(value).__name__}: repr raised {type(exc).__name__}>"
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def _is_drawable(geometry: Any) -> bool:
    """Whether the viewport can draw `geometry` at all."""
    return isinstance(geometry, DRAWABLE_TYPES)


def _roles_by_index(fixture: Fixture) -> dict[int, list[str]]:
    roles: dict[int, list[str]] = {}
    for role, index in fixture.role_bindings.items():
        roles.setdefault(index, []).append(role)
    return roles


def _role_at(roles_by_index: dict[int, list[str]], index: int) -> str | None:
    return ", ".join(sorted(roles_by_index.get(index, []))) or None


def _ref_side_frames(beam: Beam) -> tuple[RefSideFrame, ...]:
    """A beam's six BTLx reference sides, 1-indexed to match the BTLx standard.

    A function of the beam's blank alone, so it holds regardless of whether
    the Joint Module that produced `beam` ran successfully.
    """
    surfaces = [beam.side_as_surface(i) for i in range(len(beam.ref_sides))]
    return tuple(
        RefSideFrame(index=i + 1, frame=surface.frame, xsize=surface.xsize, ysize=surface.ysize)
        for i, surface in enumerate(surfaces)
    )


def _blank_mesh(beam: Beam) -> Mesh:
    """The beam with no features: its blank box, so including any extension a joint added."""
    return Mesh.from_shape(beam.blank)


# Segments per curved Brep edge (a drilling's circle, say); a straight edge is
# always its two end points.
EDGE_SEGMENTS = 24


def _brep_edges(brep: Brep) -> tuple[Polyline, ...]:
    """Each of `brep`'s edges as a polyline, for drawing the beam as a wireframe."""
    return tuple(Polyline(edge.sample_points(EDGE_SEGMENTS)) for edge in brep.edges)


# How far from a beam's middle towards its free end its name sits, as a share
# of half its length, and how far above its top face. Millimetres for the lift.
LABEL_REACH = 0.6
LABEL_LIFT = 15.0


def _label_points(beams: list[Beam]) -> list[Point]:
    """Where each beam's name goes; see `BeamResult.label_point`."""
    middles = [beam.centerline.midpoint for beam in beams]
    points = []
    for i, beam in enumerate(beams):
        others = [m for j, m in enumerate(middles) if j != i] or [middles[i]]
        centre = Point(*(sum(c[k] for c in others) / len(others) for k in range(3)))
        line = beam.centerline
        free_end = max((line.start, line.end), key=lambda end: end.distance_to_point(centre))
        along = middles[i] + (free_end - middles[i]) * LABEL_REACH
        points.append(along + beam.frame.zaxis * (beam.height / 2 + LABEL_LIFT))
    return points


def _stale_result(fixture: Fixture, failure: SyntaxFailure | LoadFailure) -> RunResult:
    roles_by_index = _roles_by_index(fixture)
    blanks = [spec.to_beam() for spec in fixture.beams]
    analysis = analyse(blanks, _beam_names(fixture))
    label_points = _label_points(blanks)
    beams = tuple(
        BeamResult(
            mesh=None,
            role=_role_at(roles_by_index, i),
            live=False,
            ref_sides=_ref_side_frames(beam),
            blank=_blank_mesh(beam),
            blank_edges=_brep_edges(Brep.from_box(beam.blank)),
            label_point=label_points[i],
        )
        for i, beam in enumerate(blanks)
    )
    return RunResult(beams=beams, load_failure=failure, analysis=analysis)


def _beam_names(fixture: Fixture) -> list[str]:
    """Each beam's role, or its index where it has none, to label analysis marks with."""
    roles = _roles_by_index(fixture)
    return [_role_at(roles, i) or f"beam {i}" for i in range(len(fixture.beams))]


def run(
    source: str,
    fixture: Fixture,
    *,
    filename: str = "<joint_module>",
    probe: Probe | None = None,
) -> RunResult:
    """Runs a Joint Module's class against a Fixture and returns its beams' geometry.

    Class selection follows ADR-0011: the Fixture's stored `joint_class`
    disambiguates a module with several `Joint` subclasses;
    `NoJointClassFoundError`/`AmbiguousJointClassError` (see `joint_editor.loader`)
    propagate to the caller uncaught, since those are class-selection
    outcomes rather than Run failures.

    `probe` is the variable the cursor is on (ADR-0014). The Run observes it
    where the module binds it and reports what it held on
    `RunResult.probes` - plus, when it is geometry, as a `DebugMark` under
    the variable's own name. A Probe naming a line this source no longer has
    simply observes nothing, which is the ordinary state of a buffer edited
    since the cursor last moved.

    Purity is unaffected (ADR-0002): the observation is inserted into the
    program, not remembered between Runs, and it changes no value.
    """
    collector = _DebugCollector()
    try:
        program = source if probe is None else instrument(source, probe)
    except (SyntaxError, ValueError) as exc:
        return _stale_result(fixture, SyntaxFailure(message=str(exc), line=getattr(exc, "lineno", None)))

    try:
        joint_class = select_joint_class(
            program,
            filename,
            preferred_name=fixture.joint_class,
            extra_globals={OBSERVER: collector.observe},
        )
    except SyntaxError as exc:
        return _stale_result(fixture, SyntaxFailure(message=str(exc), line=exc.lineno))
    except (NoJointClassFoundError, AmbiguousJointClassError):
        raise
    except Exception as exc:  # noqa: BLE001 - any failure in the developer's module is a LoadFailure
        return _stale_result(fixture, _failure_from(exc, filename))

    # A Fixture that names no Role Bindings - every Stock Fixture - gets
    # them guessed from the class it has just been matched with. Before
    # anything is labelled with them, so the guess is what the Panel shows.
    if not fixture.role_bindings:
        fixture = replace(fixture, role_bindings=guess_role_bindings(joint_class, len(fixture.beams)))

    # Known as soon as the class is, so a value dragged into an error can be
    # dragged back out of it.
    params = _settable_params(joint_class, fixture)
    try:
        result = _run_joint(joint_class, fixture, collector, filename)
    except Exception as exc:  # noqa: BLE001 - the developer's own code raised; a diagnostic, not a bridge error
        result = _stale_result(fixture, _failure_from(exc, filename))
    return replace(result, params=params)


def _settable_params(joint_class: type, fixture: Fixture) -> tuple[JointParam, ...]:
    """The joint's parameters the Panel can drive: Fixture-editable, holding a number or a bool."""
    found = []
    for spec in joint_params(joint_class, fixture.role_bindings):
        value = fixture.params.get(spec.name, spec.default)
        if spec.editable and isinstance(value, (bool, int, float)):
            found.append(JointParam(name=spec.name, value=value))
    return tuple(found)


def _failure_from(exc: Exception, filename: str) -> LoadFailure:
    """`exc` as a failure the editor can put on a line of the module.

    The innermost frame in the module itself, so an exception raised deep
    inside `compas_timber` still points at the line of the developer's that
    led there.
    """
    line = _line_in(exc, filename)
    return LoadFailure(message=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc(), line=line)


def _line_in(exc: BaseException, filename: str) -> int | None:
    """The innermost line of the module `exc`'s traceback passes through, if it does."""
    line = None
    for frame in traceback.extract_tb(exc.__traceback__):
        if frame.filename == filename:
            line = frame.lineno
    return line


def _noting_line(method: Callable[[], None], filename: str, lines: list[int | None]) -> Callable[[], None]:
    """`method`, recording the module line of whatever escapes it before passing it on unchanged."""

    def noted() -> None:
        try:
            method()
        except Exception as exc:
            lines.append(_line_in(exc, filename))
            raise

    return noted


def _join(
    joint_class: type, fixture: Fixture, collector: _DebugCollector, filename: str
) -> tuple[list[Beam], Any, list, list[int | None]]:
    """Build the model and join: the beams, the joint, its joining errors, and the module lines they escaped from."""
    model = TimberModel()
    beams = [spec.to_beam() for spec in fixture.beams]
    for beam in beams:
        model.add_element(beam)

    role_kwargs = {role: beams[index] for role, index in fixture.role_bindings.items()}
    joint = joint_class(**role_kwargs, **fixture.params)
    model.add_joint(joint)

    # `process_joinery()` swallows what escapes the joint, and a ValueError it
    # replaces with a BeamJoiningError that was never raised - no traceback
    # left to point at the module. So the line is noted on the way out.
    escaped: list[int | None] = []
    joint.add_extensions = _noting_line(joint.add_extensions, filename, escaped)
    joint.add_features = _noting_line(joint.add_features, filename, escaped)

    # `add_features()` - and any `debug.show()` calls inside it - runs
    # synchronously inside `process_joinery()` (compas_timber's own
    # `TimberModel.process_joinery`), so that's the whole window this Run
    # needs to listen on. A Probe needs no window: its observer was bound
    # into the module's globals above, and has been live since.
    with debug.listen(collector):
        joining_errors = model.process_joinery()
    return beams, joint, joining_errors, escaped


def _run_joint(joint_class: type, fixture: Fixture, collector: _DebugCollector, filename: str) -> RunResult:
    """The part of a Run after the class has loaded: build the model, join, and read the beams back."""
    beams, _, joining_errors, escaped = _join(joint_class, fixture, collector, filename)

    errors_by_beam_id: dict[int, list[BeamJoiningFailure]] = {}
    for bje in joining_errors:
        failure = BeamJoiningFailure(message=bje.debug_info or str(bje), line=escaped[-1] if escaped else None)
        for beam in bje.beams:
            errors_by_beam_id.setdefault(id(beam), []).append(failure)

    roles_by_index = _roles_by_index(fixture)
    label_points = _label_points(beams)
    beam_results = []
    for i, beam in enumerate(beams):
        # Triggers feature application; a feature that fails to apply is
        # swallowed by compas_timber and recorded on `beam.debug_info`
        # instead of raising, leaving earlier successful cuts intact.
        # Anything else a feature raises is this beam's failure, not the Run's.
        errors: list = list(errors_by_beam_id.get(id(beam), []))
        mesh, edges = None, ()
        try:
            mesh, edges = beam.geometry.to_viewmesh(), _brep_edges(beam.geometry)
        except Exception as exc:  # noqa: BLE001 - the developer's own code raised; a diagnostic, not a bridge error
            errors.append(GeometryFailure(message=f"{type(exc).__name__}: {exc}", line=_line_in(exc, filename)))
        errors.extend(FeatureFailure(message=error.message) for error in beam.debug_info)

        beam_results.append(
            BeamResult(
                mesh=mesh,
                role=_role_at(roles_by_index, i),
                live=mesh is not None,
                errors=tuple(errors),
                ref_sides=_ref_side_frames(beam),
                blank=_blank_mesh(beam),
                edges=edges,
                blank_edges=_brep_edges(Brep.from_box(beam.blank)),
                label_point=label_points[i],
            )
        )

    return RunResult(
        beams=tuple(beam_results),
        debug_marks=tuple(collector.marks),
        debug_mark_failures=tuple(collector.failures),
        probes=tuple(collector.probes),
        analysis=analyse(beams, _beam_names(fixture)),
    )


def check(source: str, fixture: Fixture, *, filename: str = "<joint_module>") -> str | None:
    """What goes wrong when the joint is Run against `fixture`, or `None` if nothing does (ADR-0019).

    Only whether the joint could be made and cut, in the words its diagnostics
    would use. Whether it is a good joint there is for whoever looks at it
    (ADR-0007).
    """
    try:
        result = run(source, fixture, filename=filename)
    except (NoJointClassFoundError, AmbiguousJointClassError) as exc:
        return str(exc)
    undrawn = {failure.message for failure in result.debug_mark_failures}
    problems = [found.message for found in diagnostics_from_result(result) if found.message not in undrawn]
    return problems[0] if problems else _topology_problem(source, fixture)


def _topology_problem(source: str, fixture: Fixture) -> str | None:
    """Why a Model would refuse the joint on `fixture`: its two beams meet other than as the class supports.

    A joint's class does not check this itself, so it runs; Grasshopper's Model does, and refuses it.
    """
    expected = supported_topology(source)
    if expected is None or len(fixture.beams) != 2:  # noqa: PLR2004 - a topology is of two beams
        return None
    found, _ = found_topology([spec.to_beam() for spec in fixture.beams])
    wanted = expected.removeprefix("TOPO_")
    # shortcut: beams that do not meet at all pass, since the Model's own distance tolerance is not known here.
    if found is None or found == wanted:
        return None
    return f"The beams meet in {found}, not {wanted}: a Model refuses this joint here"


# How much of a value's `repr` an agent gets back: more than the Panel's one
# line, since it is read rather than glanced at, but bounded.
EVALUATION_REPR_LIMIT = 10_000


def evaluate(source: str, fixture: Fixture, expression: str, *, filename: str = "<joint_module>") -> Evaluation:
    """An agent's question about the joint, answered against a model of its own (ADR-0018).

    Builds the Fixture's beams, runs the joint once, and evaluates
    `expression` with the module's names in scope and `self` the joint after
    `process_joinery()` - whether or not its features applied, since a joint
    that fails is the one most worth asking about. The model is thrown away
    afterwards, so whatever the expression does to it reaches nothing else.
    """
    namespace: dict[str, Any] = {}
    try:
        joint_class = select_joint_class(source, filename, preferred_name=fixture.joint_class, namespace=namespace)
        if not fixture.role_bindings:
            fixture = replace(fixture, role_bindings=guess_role_bindings(joint_class, len(fixture.beams)))
        _, joint, _, _ = _join(joint_class, fixture, _DebugCollector(), filename)
        # In the globals rather than the locals, so a comprehension in the expression sees it too.
        value = eval(expression, {**namespace, "self": joint})  # noqa: S307 - the developer's own environment, ADR-0018
    except Exception as exc:  # noqa: BLE001 - the expression's failure is the answer
        return Evaluation(text=f"{type(exc).__name__}: {exc}", ok=False)
    return Evaluation(
        text=_short_repr(value, EVALUATION_REPR_LIMIT), ok=True, geometry=value if _is_drawable(value) else None
    )
