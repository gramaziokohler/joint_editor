"""What the panels and the viewport show of a design, computed in the Worker.

A pure function of (design, Fixture, selected step), as a Run is of (source,
Fixture) (ADR-0002) and for the same reason: it runs the joint, so it can take
the process down with it. The beams themselves are not here - they are drawn
by the Run of the module, like those of any other joint. This adds what only
the timeline knows: how each step came out, the planes and points the steps
made, and what the selected one removes.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from dataclasses import field
from typing import TYPE_CHECKING
from typing import Any

from compas.geometry import Plane
from compas.geometry import Point

from joint_editor.situation import with_beams
from joint_editor.timeline import display
from joint_editor.timeline.catalogue import BEAM_POINTS
from joint_editor.timeline.catalogue import CATEGORIES
from joint_editor.timeline.catalogue import JOINT
from joint_editor.timeline.catalogue import REFERENCE_TYPES
from joint_editor.timeline.catalogue import makes
from joint_editor.timeline.codegen import generate
from joint_editor.timeline.design import ACCEPTS
from joint_editor.timeline.design import AXIS
from joint_editor.timeline.design import LONG_SIDES
from joint_editor.timeline.design import PARAMETER_KINDS
from joint_editor.timeline.design import SIDES
from joint_editor.timeline.design import STEP_KINDS
from joint_editor.timeline.design import TOPOLOGIES
from joint_editor.timeline.design import references
from joint_editor.timeline.design import side_index
from joint_editor.timeline.design import side_of
from joint_editor.timeline.expressions import FUNCTIONS
from joint_editor.timeline.expressions import MEASUREMENTS
from joint_editor.timeline.runtime import run

if TYPE_CHECKING:
    from compas.data import Data
    from compas_timber.connections import Joint

    from joint_editor.fixture import Fixture


@dataclass(frozen=True)
class TimelineMark:
    """Something drawn for the timeline, already in viewer units.

    `ref` is what a step would call it (`@butt_plane`), so that clicking it
    while picking a field's value names it.
    """

    geometry: Data
    color: str
    opacity: float
    ref: str | None = None


@dataclass(frozen=True)
class TimelineView:
    """The panels' state, as plain data, and what to draw."""

    state: dict[str, Any]
    marks: tuple[TimelineMark, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Pick:
    """What is under the pointer, as a step's field would name it; all empty when nothing fits."""

    ref: str | None = None
    label: str = ""
    geometry: Data | None = None


def on_fixture(design: dict, fixture: Fixture) -> dict:
    """`design` with its beams where `fixture` has them.

    By Role Binding where the Fixture has any, in order otherwise - the same
    beam for each role as the module's Run uses (`params.guess_role_bindings`).
    A beam added since that Run is not in `fixture` yet.
    """
    design = copy.deepcopy(design)
    beams = with_beams(fixture.beams, len(design["roles"]))
    for index, (role, beam) in enumerate(zip(design["roles"], design["beams"], strict=True)):
        spec = beams[fixture.role_bindings.get(role, index)]
        beam.update(
            start=list(spec.centerline.start),
            end=list(spec.centerline.end),
            width=spec.width,
            height=spec.height,
            normal=None if spec.z_vector is None else list(spec.z_vector),
        )
    return design


def view(design: dict, fixture: Fixture, selected: str | None) -> TimelineView:
    """Run `design`'s joint on `fixture` up to the marker, and describe it."""
    return _Scene(design, fixture).view(selected)


def point_at(design: dict, fixture: Fixture, ref: str) -> Data | None:
    """What the reference `ref` names, as geometry to highlight."""
    return _Scene(design, fixture).geometry(ref)


def pick(design: dict, fixture: Fixture, request: dict[str, Any]) -> Pick:
    """What a click or a hover names, for the field being picked.

    `request["hits"]` is what is under the pointer, nearest first: a `beam`'s
    index or a drawn mark's `ref`, and the `point` hit, in viewer units.
    """
    return _Scene(design, fixture).pick(request)


class _Scene:
    """One design, run once on one Fixture."""

    def __init__(self, design: dict, fixture: Fixture) -> None:
        self.design = on_fixture(design, fixture)
        self.generated = generate(self.design, until_marker=True)
        self.preview = run(self.generated, self.design)
        self.joint: Joint | None = self.preview.joint
        self.location: Point | None
        try:
            self.location = None if self.joint is None else self.joint.location
        except Exception:  # noqa: BLE001 - beams that do not meet have no location, and nothing to draw around it
            self.location = None
        sections = [(spec["width"], spec["height"]) for spec in self.design["beams"]]
        self.size = 1.8 * max(max(section) for section in sections)
        self.thickness = min(min(section) for section in sections)

    # ---- the panels -------------------------------------------------------------------------

    def view(self, selected: str | None) -> TimelineView:
        """The whole of it: the panels' state, and the marks."""
        preview, design = self.preview, self.design
        self._blame_features()
        state = {
            "status": preview.status,
            "errors": preview.errors,
            "values": {name: _formatted(value) for name, value in preview.values.items()},
            "stepValues": {
                step_id: {key: _formatted(value) for key, value in fields.items()}
                for step_id, fields in preview.step_values.items()
            },
            "results": {step_id: _formatted(value) for step_id, value in preview.results.items()},
            "points": {
                step_id: ", ".join(f"{value:.1f}" for value in point) for step_id, point in preview.points.items()
            },
            "error": preview.error,
            "topology": preview.topology,
            "topologyWarning": preview.topology_warning,
            "references": {
                step["id"]: [list(reference) for reference in references(design, step["id"])]
                for step in design["steps"]
            },
            "uses": self._uses(),
            "dimensions": self._dimensions(selected),
            "machining": self._machining(selected),
            "anchors": {
                step_id: {
                    "kind": getattr(anchor.kind, "name", str(anchor.kind)),
                    "role": anchor.role,
                    "beams": [beam.name for beam in anchor.elements],
                }
                for step_id, anchor in preview.anchors.items()
            },
            "vocabulary": vocabulary(),
        }
        return TimelineView(state=state, marks=tuple(self._marks(selected)))

    def _blame_features(self) -> None:
        """Mark the steps whose processings could not be cut, which is only tried once a beam is made."""
        step_of = {id(feature): step_id for step_id, made in self.preview.features.items() for _, feature in made}
        for role, beam in zip(self.design["roles"], self.preview.beams, strict=True):
            for feature, message in display.beam_mesh(beam)[1]:
                step_id = step_of.get(id(feature))
                if step_id is not None:
                    self.preview.status[step_id] = "error"
                    self.preview.errors[step_id] = f"The feature can't be made on {role}: {message}"

    def _uses(self) -> dict[str, list[str]]:
        """What each step uses by name: parameters, measurements, earlier planes and points."""
        found = {}
        for step, expressions in self.generated.checked.steps:
            names = [value[1:] for value in step["fields"].values() if isinstance(value, str) and value.startswith("@")]
            for expression in expressions.values():
                names.extend(sorted(expression.parameters))
            found[step["id"]] = list(dict.fromkeys(names))
        return found

    def _machining(self, selected: str | None) -> list[dict]:
        """The selected step's BTLx processings, value by value, as a machine gets them."""
        rows = []
        for beam, feature in self.preview.features.get(selected, []) if selected else []:
            try:
                values = feature.params.as_dict()
            except Exception:  # noqa: BLE001, S112 - a processing that cannot say its values is left out
                continue
            shown = [[name, _machine_value(value)] for name, value in values.items()]
            rows.append({"beam": beam.name, "kind": display.feature_kind(feature), "values": shown})
        return rows

    def _shown_steps(self) -> list[dict]:
        marker = self.design.get("marker")
        steps = self.design["steps"] if marker is None else self.design["steps"][:marker]
        return [step for step in steps if not step.get("suppressed")]

    # ---- the viewport -----------------------------------------------------------------------

    def _marks(self, selected: str | None) -> list[TimelineMark]:
        preview, marks = self.preview, []
        for step in self._shown_steps():
            step_id, chosen = step["id"], step["id"] == selected
            made = f"@{step['fields'].get('name')}"
            if step_id in preview.planes:
                color = display.SELECTED_COLOR if chosen else display.PLANE_COLOR
                plane = preview.planes[step_id]
                square = display.plane_mesh(plane, self.size, around=self.location)
                arrow = display.plane_arrow(plane, self.size, around=self.location)
                marks.append(TimelineMark(square, color, 0.45 if chosen else 0.15, made))
                marks.append(TimelineMark(arrow, color, 1.0, made))
            if step_id in preview.points:
                color = display.SELECTED_COLOR if chosen else display.POINT_COLOR
                ball = display.point_mesh(preview.points[step_id], 0.12 * self.thickness)
                marks.append(TimelineMark(ball, color, 0.9, made))
            if step_id in preview.anchors:
                color = display.SELECTED_COLOR if chosen else display.ANCHOR_COLOR
                for geometry, what in display.anchor_glyphs(preview.anchors[step_id], 0.5 * self.thickness):
                    marks.append(TimelineMark(geometry, color, 0.45 if what == "face" else 1.0))
            if chosen:
                marks.extend(self._removed_by(step_id))
                marks.extend(self._named_by(step))
        return marks

    def _removed_by(self, step_id: str) -> list[TimelineMark]:
        marks = []
        for beam, feature in self.preview.features.get(step_id, []):
            mesh = display.feature_mesh(feature, beam)
            if mesh is not None:
                kind = display.feature_kind(feature)
                color = display.FEATURE_COLORS.get(kind, (kind, display.SELECTED_COLOR))[1]
                marks.append(TimelineMark(mesh, color, 0.55))
        return marks

    def _named_by(self, step: dict) -> list[TimelineMark]:
        """The sides, axes and beam points the selected step's fields name."""
        named = []
        for spec in STEP_KINDS.get(step["kind"], {"fields": []})["fields"]:
            value = step["fields"].get(spec.key)
            if not isinstance(value, str) or not value:
                continue
            if spec.type in REFERENCE_TYPES and not value.startswith("@"):  # an earlier step's is drawn already
                named.append(value)
            elif spec.type == "side" and value in LONG_SIDES and step["fields"].get("beam") in self.design["roles"]:
                named.append(f"{step['fields']['beam']}.{value}")
        found = [(ref, self.geometry(ref)) for ref in dict.fromkeys(named)]
        return [TimelineMark(geometry, display.SIDE_COLOR, 0.6, ref) for ref, geometry in found if geometry is not None]

    # ---- references -------------------------------------------------------------------------

    def _resolve(self, ref: str | None) -> Plane | Point | None:  # noqa: PLR0911 - one answer per kind of reference
        """What `ref` names, in millimetres, if that is a plane or a point."""
        if self.joint is None or self.location is None or not ref:
            return None
        if ref == JOINT:
            return self.location
        if ref.startswith("@"):
            for step in self.design["steps"]:
                if makes(step["kind"]) and step["fields"].get("name") == ref[1:]:
                    return self.preview.planes.get(step["id"]) or self.preview.points.get(step["id"])
            return None
        named = side_of(ref)
        if named is None or named[0] not in self.design["roles"]:
            return None
        role, key = named
        if key in BEAM_POINTS:
            return self._beam_point(role, key)
        if key in SIDES:
            index = side_index(self.joint, role, key)
            return None if index is None else Plane.from_frame(getattr(self.joint, role).ref_sides[index])
        return None

    def _beam_point(self, role: str, key: str) -> Point:
        beam = getattr(self.joint, role)
        near, _ = beam.endpoint_closest_to_point(self.location)
        at_start = (near == "start") == (key == "joint_point")
        return beam.centerline.start if at_start else beam.centerline.end

    def geometry(self, ref: str) -> Data | None:
        """What `ref` names, drawn: a side or plane as a surface, a point as a ball, an axis as a line."""
        if self.joint is None or self.location is None:
            return None
        named = side_of(ref)
        if named is not None and named[0] in self.design["roles"]:
            beam = getattr(self.joint, named[0])
            if named[1] == AXIS:
                return display.axis_arrow(self.joint, beam)
            if named[1] in SIDES:
                index = side_index(self.joint, *named)
                return None if index is None else display.side_mesh(beam, index)
        found = self._resolve(ref)
        if isinstance(found, Plane):
            return display.plane_mesh(found, self.size, around=self.location)
        return None if found is None else display.point_mesh(found, 0.15 * self.thickness)

    # ---- picking ----------------------------------------------------------------------------

    def pick(self, request: dict[str, Any]) -> Pick:
        """The nearest of the request's hits that the field can hold."""
        if self.joint is None or self.location is None:
            return Pick()
        for hit in request.get("hits") or ():
            ref = self._picked(hit, request)
            if ref is not None:
                whole = f"{request['beam']}.{ref}" if request.get("type") == "side" else ref
                return Pick(ref=ref, label=self._label(ref, request), geometry=self.geometry(whole))
        return Pick()

    def _picked(self, hit: dict[str, Any], request: dict[str, Any]) -> str | None:
        kind, index = request.get("type", ""), hit.get("beam")
        at = Point(*[value / display.SCALE for value in hit["point"]])
        if kind == "side":
            return self._picked_side(hit, request, at)
        if index is None:
            ref = hit.get("ref")
        else:
            role = self.design["roles"][index]
            if kind in ("direction", "axis") and request.get("shift"):
                ref = f"{role}.{AXIS}"
            elif kind in ("point", "pivot"):
                ref = self._nearest_point(role, at)
            else:
                side = self._nearest_side(role, at, tuple(SIDES))
                ref = f"{role}.{side}" if side else None
        offered = references(self.design, request.get("stepId"))
        return ref if ref in {value for value, _, what in offered if what in ACCEPTS.get(kind, ())} else None

    def _picked_side(self, hit: dict[str, Any], request: dict[str, Any], at: Point) -> str | None:
        """A long side of the field's own beam: clicked on the beam, or on what is drawn over it."""
        if hit.get("beam") is not None:
            role = self.design["roles"][hit["beam"]]
            return self._nearest_side(role, at, tuple(LONG_SIDES)) if role == request.get("beam") else None
        named = side_of(hit["ref"]) if hit.get("ref") else None
        return named[1] if named and named[0] == request.get("beam") and named[1] in LONG_SIDES else None

    def _nearest_side(self, role: str, at: Point, keys: tuple[str, ...]) -> str | None:
        gaps = {}
        for key in keys:
            index = side_index(self.joint, role, key)
            if index is not None:
                plane = Plane.from_frame(getattr(self.joint, role).ref_sides[index])
                gaps[key] = abs(plane.normal.dot(at - plane.point))
        return min(gaps, key=gaps.__getitem__) if gaps else None

    def _nearest_point(self, role: str, at: Point) -> str:
        points = {JOINT: self.location, **{f"{role}.{key}": self._beam_point(role, key) for key in BEAM_POINTS}}
        return min(points, key=lambda ref: at.distance_to_point(points[ref]))

    def _label(self, ref: str, request: dict[str, Any]) -> str:
        if request.get("type") == "side":
            return f"{request.get('beam')}: {SIDES.get(ref, ref)}"
        return next((label for value, label, _ in references(self.design, request.get("stepId")) if value == ref), ref)

    # ---- dimensions -------------------------------------------------------------------------

    def _dimensions(self, selected: str | None) -> list[dict]:
        """Each measured distance, with its two ends in viewer units."""
        found = []
        for step in self._shown_steps():
            if step["kind"] != "distance" or step["id"] not in self.preview.results:
                continue
            start, end = self._resolve(step["fields"].get("start")), self._resolve(step["fields"].get("end"))
            if start is None or end is None:
                continue
            if isinstance(start, Plane):
                start = start.closest_point(self.location if isinstance(end, Plane) else end)
            if isinstance(end, Plane):
                end = end.closest_point(start)
            name = step["fields"].get("name") or step["label"]
            found.append(
                {
                    "id": step["id"],
                    "a": [value * display.SCALE for value in start],
                    "b": [value * display.SCALE for value in end],
                    "text": f"{name} = {_formatted(self.preview.results[step['id']])} mm",
                    "selected": step["id"] == selected,
                }
            )
        return found


def _formatted(value: Any) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return f"{value:.6g}" if isinstance(value, float) else str(value)


def _machine_value(value: Any) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def vocabulary() -> dict[str, Any]:
    """What the panels need to draw their forms: the kinds of step and parameter, the sides, the topologies."""
    return {
        "stepKinds": {
            kind: {
                "label": spec["label"],
                "help": spec["help"],
                "category": spec["category"],
                "makes": spec.get("makes"),
                "fields": [
                    {
                        "key": one.key,
                        "label": one.label,
                        "type": one.type,
                        "section": one.section,
                        "unit": one.unit,
                        "help": one.help,
                        "options": [list(option) for option in one.options],
                    }
                    for one in spec["fields"]
                ],
            }
            for kind, spec in STEP_KINDS.items()
        },
        "parameterKinds": PARAMETER_KINDS,
        "sides": {key: SIDES[key] for key in LONG_SIDES},
        "categories": {key: {"label": label, "help": text} for key, (label, text) in CATEGORIES.items()},
        "order": {
            "categories": list(CATEGORIES),
            "stepKinds": list(STEP_KINDS),
            "topologies": list(TOPOLOGIES),
            "sides": list(LONG_SIDES),
        },
        "topologies": {key: label for key, (label, _, _) in TOPOLOGIES.items()},
        "measurements": {key: text for key, (text, _) in MEASUREMENTS.items()},
        "functions": {key: text for key, (_, text) in FUNCTIONS.items()},
    }
