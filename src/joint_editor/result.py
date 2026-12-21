"""The result of a Run: per-beam geometry, liveness, and attached errors.

Per ADR-0004, liveness is decided per beam, not per Run: `compas_timber` does
not fail globally, so there is no global "last good" geometry to fall back
to. The outcomes that produce no geometry at all set
`RunResult.load_failure` and every beam is Stale with no mesh. A beam whose
own geometry raised is Stale by itself, with a `GeometryFailure` attached.
Everything else leaves beams Live, carrying whatever geometry they have plus
any errors attached to them.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from typing import TYPE_CHECKING

from compas.datastructures import Graph
from compas.datastructures import Mesh
from compas.geometry import Geometry

if TYPE_CHECKING:
    from compas.data import Data
    from compas.geometry import Frame
    from compas.geometry import Point
    from compas.geometry import Polyline

# What the viewport can draw. Narrower than `Data`: a Beam or a processing is
# that too, and raises halfway through being drawn.
DRAWABLE_TYPES = (Geometry, Mesh, Graph)


@dataclass(frozen=True)
class SyntaxFailure:
    """The Joint Module's source did not parse."""

    message: str
    line: int | None


@dataclass(frozen=True)
class LoadFailure:
    """An exception escaped the Joint Module's own code, so the Run produced no geometry.

    Raised while its classes were being defined, or later - constructing
    the joint, or processing it - from code it supplies. `line` is the line
    in the module the exception came out of, where the traceback passes
    through it at all.
    """

    message: str
    traceback: str
    line: int | None = None


@dataclass(frozen=True)
class WorkerDeath:
    """The Worker process (issue 06) died before returning a result.

    Killed for exceeding its wall-clock leash, or crashed on its own (a
    segfault). Nothing about the Joint Module's source is necessarily at fault, but the
    outcome looks the same as the other no-geometry failures: no geometry at
    all, every beam Stale.
    """

    message: str


@dataclass(frozen=True)
class BeamJoiningFailure:
    """A joint raised `BeamJoiningError`: its beams are un-featured but Live.

    `line` is where the error came out of the module, as for `LoadFailure`.
    """

    message: str
    line: int | None = None


@dataclass(frozen=True)
class FeatureFailure:
    """One feature failed to apply; the beam keeps the geometry it had before that cut."""

    message: str


@dataclass(frozen=True)
class GeometryFailure:
    """Computing one beam's geometry raised, so that beam alone is Stale.

    `line` is where the error came out of the module, as for `LoadFailure`.
    """

    message: str
    line: int | None = None


@dataclass(frozen=True)
class DebugMarkFailure:
    """A `debug.show()` call the viewport cannot draw.

    A string, a number, anything that is not COMPAS geometry.

    Caught here rather than at draw time because the viewport's
    `add_geometry` reads `geometry.guid` and raises on anything without one,
    which would abort the whole push and silently drop every mark after it.
    Reported as a warning so the call is visibly ignored rather than
    invisibly so; marking a *value* is `debug.value()`, which is v2.
    """

    message: str


BeamError = BeamJoiningFailure | FeatureFailure | GeometryFailure


@dataclass(frozen=True)
class RefSideFrame:
    """One BTLx reference side.

    Its 1-based index, the frame positioned on the face it indexes,
    oriented along that side's own axes (BTLx 2.2.0), and the face's extent
    along that frame's x and y - the side spans `frame.point` to
    `frame.point + xaxis * xsize + yaxis * ysize`.

    A beam's reference sides are a function of its blank alone - centerline,
    width, height - not of whether its joint computed anything, so this is
    populated on every `BeamResult` regardless of Run outcome.
    """

    index: int
    frame: Frame
    xsize: float
    ysize: float


@dataclass(frozen=True)
class DebugMark:
    """One `debug.show()` call made from inside `add_features()`.

    A Drawable plus the label it was shown under (ADR-0003, issue 05).

    Marks are identified by label but never deduplicated by it: a label
    emitted twice in one Run - the per-beam loop case - yields two marks
    here, in call order, not one. A label a branch didn't take this Run
    simply produces no `DebugMark`, rather than one lingering from before.
    """

    label: str
    geometry: Data


# The geometry analyses a Run draws for its beams, by name, each the
# compas_timber utility of the same idea (`joint_editor.analysis`). Here
# rather than there so the Panel can name them without importing compas_timber.
ANALYSES = ("incidence", "cross", "towards")


@dataclass(frozen=True)
class JointParam:
    """One of the joint's own constructor parameters, as this Run set it.

    Only the ones the Panel can offer a control for: editable through the
    Fixture (`joint_editor.params`) and holding a number or a bool, whether
    the Fixture gave the value or the class default did.
    """

    name: str
    value: bool | int | float


@dataclass(frozen=True)
class ProbeObservation:
    """What a `Probe` saw: one value the cursor's variable held during this Run.

    ADR-0014. `value` is a `repr` rather than the object, because the Panel
    shows a line of text and because a value that cannot be pickled must not
    be able to take a whole Run's result down on its way out of the Worker.
    `drawable` says whether the object itself also went to the viewport as a
    `DebugMark` under the same name.

    A list rather than one of these: a probed line inside a loop is observed
    every time it runs, in order, exactly as a twice-emitted `DebugMark`
    label is a sequence. A probed line in a branch this Run did not take
    produces none at all.
    """

    name: str
    value: str
    drawable: bool


@dataclass(frozen=True)
class BeamResult:
    """One beam's outcome.

    Its geometry when there is any, whether it is Live or Stale, and the
    errors attached to it. `blank` is the beam with no features applied -
    its blank box, extensions included - which, like `ref_sides`, needs no
    working joint and so is there either way.

    `edges` and `blank_edges` are the Brep's own edges for each of those -
    the lines a cut actually made, which the meshes' triangulation hides -
    one polyline per edge, a straight one with two points.

    `label_point` is where the viewport names the beam by its role: on its
    top face, part way towards the end furthest from the other beams, so a
    beam that ends at the joint is named away from it.
    """

    mesh: Mesh | None
    role: str | None
    live: bool
    errors: tuple[BeamError, ...] = field(default_factory=tuple)
    ref_sides: tuple[RefSideFrame, ...] = field(default_factory=tuple)
    blank: Mesh | None = None
    edges: tuple[Polyline, ...] = field(default_factory=tuple)
    blank_edges: tuple[Polyline, ...] = field(default_factory=tuple)
    label_point: Point | None = None


@dataclass(frozen=True)
class RunResult:
    """Everything one Run produced, in Fixture beam order.

    `load_failure` is set only for the two outcomes that produce no geometry
    at all (a syntax/import error, or a raise while the module's classes were
    being defined); `beams` then holds one Stale, mesh-less `BeamResult` per
    Fixture beam.
    """

    beams: tuple[BeamResult, ...]
    load_failure: SyntaxFailure | LoadFailure | WorkerDeath | None = None
    debug_marks: tuple[DebugMark, ...] = field(default_factory=tuple)
    debug_mark_failures: tuple[DebugMarkFailure, ...] = field(default_factory=tuple)
    probes: tuple[ProbeObservation, ...] = field(default_factory=tuple)
    params: tuple[JointParam, ...] = field(default_factory=tuple)
    analysis: dict[str, tuple[DebugMark, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Evaluation:
    """What an agent's `evaluate` answers (ADR-0018, `run.evaluate`).

    `text` is the value's `repr`, or what was raised when `ok` is false.
    `geometry` is the value itself when the viewport can draw it.
    """

    text: str
    ok: bool
    geometry: Data | None = None
