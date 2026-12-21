"""Runs a generated joint on the design's test beams: the preview.

The preview runs the generated file's own class, so what the designer shows is what the
file does. A tracer on the generated code tells which step each feature comes from, which
steps didn't run (their condition was false), and which step an error comes from.
"""
from __future__ import annotations

import linecache
import math
import sys
import traceback

from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Vector
from compas_timber.connections import ConnectionSolver
from compas_timber.connections import JointTopology
from compas_timber.elements import Beam
from compas_timber.model import TimberModel

from joint_editor.timeline.catalogue import ANCHOR_KINDS
from joint_editor.timeline.catalogue import makes
from joint_editor.timeline.codegen import FILENAME
from joint_editor.timeline.design import FEATURE_KINDS
from joint_editor.timeline.design import REFERENCE_KINDS
from joint_editor.timeline.design import STEP_KINDS
from joint_editor.timeline.design import side_index
from joint_editor.timeline.design import side_of

TOPOLOGY_NAMES = {
    JointTopology.TOPO_UNKNOWN: None,
    JointTopology.TOPO_I: "I",
    JointTopology.TOPO_L: "L",
    JointTopology.TOPO_T: "T",
    JointTopology.TOPO_X: "X",
}


def load_class(generated):
    """The joint class of a generated file, made by running its code.

    Only the designer's own generated code is run, never a file's: a file is opened by
    reading its ``JOINT_DESIGN`` and generating the code again.
    """
    lines = generated.source.splitlines(keepends=True)
    linecache.cache[FILENAME] = (len(generated.source), None, lines, FILENAME)  # tracebacks show the lines
    namespace = {"__name__": "joint_editor.timeline.preview"}
    exec(compile(generated.source, FILENAME, "exec"), namespace)
    return namespace[generated.class_name]


def make_beams(design) -> list:
    """The design's test beams, as compas_timber beams named by their role."""
    beams = []
    for role, spec in zip(design["roles"], design["beams"]):
        line = Line(Point(*spec["start"]), Point(*spec["end"]))
        normal = spec.get("normal")
        beam = Beam.from_centerline(line, spec["width"], spec["height"], z_vector=Vector(*normal) if normal else None)
        beam.name = role
        beams.append(beam)
    return beams


def found_topology(beams):
    """How the first two beams meet: ``(topology, beams in the solver's order)``. For T, the
    first is the one whose end meets the other's side. Beams count as meeting within their
    sections' reach."""
    reach = max(max(beam.width, beam.height) for beam in beams)
    result = ConnectionSolver().find_topology(beams[0], beams[1], max_distance=reach)
    return TOPOLOGY_NAMES.get(result.topology), [result.beam_a, result.beam_b]


def apart(beams, roles):
    """The roles of the beams that meet none of the others."""
    reach = max(max(beam.width, beam.height) for beam in beams)
    solver = ConnectionSolver()
    result = []
    for index, beam in enumerate(beams):
        others = [other for other in beams if other is not beam]
        if all(TOPOLOGY_NAMES.get(solver.find_topology(beam, other, max_distance=reach).topology) is None for other in others):
            result.append(roles[index])
    return result


class Preview:
    """A generated joint, run on the test beams.

    Attributes
    ----------
    joint : Joint or None
        The joint, None if it couldn't be made.
    beams : list of Beam
    status : dict
        Owner (``"param:<name>"`` or a step id) -> ``"ok"``, ``"error"``, ``"inactive"`` (its
        condition was false), ``"not_reached"`` (after an error) or ``"skipped"``.
    errors : dict
        Owner -> message.
    features : dict
        Step id -> [(beam, feature)]: what each step added.
    planes, points, results : dict
        Step id -> what the step made: a Plane, a Point, a number (a measurement).
    anchors : dict
        Step id -> the FastenerAnchor an anchor step published.
    values : dict
        Parameter name -> its value in the preview.
    step_values : dict
        Step id -> {field key -> value}: what the step's expressions came to.
    topology : str or None
        How the test beams meet ("L", "T", "X", "I"), and `topology_warning` if that is not
        what the joint is made for.
    error : str or None
        An error no step could be blamed for, with its traceback.
    """

    def __init__(self, beams):
        self.joint = None
        self.beams = beams
        self.status = {}
        self.errors = {}
        self.features = {}
        self.planes = {}
        self.points = {}
        self.results = {}
        self.anchors = {}
        self.values = {}
        self.step_values = {}
        self.topology = None
        self.topology_warning = None
        self.error = None


def run(generated, design) -> Preview:
    """Runs a generated file's joint on the design's test beams."""
    checked = generated.checked
    beams = make_beams(design)
    preview = Preview(beams)
    for owner, message in checked.errors.items():
        preview.status[owner] = "error"
        preview.errors[owner] = message
    for owner in checked.skipped:
        preview.status[owner] = "skipped"

    preview.topology, ordered = found_topology(beams)
    expected = design["topology"]
    roles = design["roles"]
    if len(beams) > 2:
        lonely = apart(beams, roles)
        preview.topology = expected
        if lonely:
            preview.topology_warning = f"{', '.join(lonely)} meet{'s' if len(lonely) == 1 else ''} no other beam: move {'it' if len(lonely) == 1 else 'them'} to the joint"
    elif preview.topology is None:
        preview.topology_warning = "The beams don't meet: move them together"
    elif preview.topology != expected:
        preview.topology_warning = f"The beams meet in {preview.topology}, not {expected}: move them"
    elif expected == "T" and ordered[0] is not beams[0]:
        preview.topology_warning = f"In a T, the end of {roles[0]} meets the side of {roles[1]}: here it's the other way round"

    if checked.design_errors:
        preview.error = "; ".join(checked.design_errors)
        return preview
    try:
        cls = load_class(generated)
    except Exception:
        preview.error = "The generated code doesn't run:\n" + traceback.format_exc(limit=-3)
        return preview

    model = TimberModel()
    for beam in beams:
        model.add_element(beam)
    try:
        joint = cls.create(model, *beams)
    except Exception as error:
        preview.error = f"The joint can't be made: {error}"
        return preview
    preview.joint = joint

    tracer = _Tracer(generated, joint)
    failed = None
    sys.settrace(tracer.trace)
    try:
        joint.add_extensions()
        joint.add_features()
    except Exception as error:
        failed = error
    finally:
        sys.settrace(None)
        tracer.flush()

    if failed is not None:
        root = failed.__cause__ or failed
        owner = _owner_of(root, generated)
        message = _message(root)
        if owner is not None:
            preview.status[owner] = "error"
            preview.errors[owner] = message
        else:
            preview.error = message

    # What each step did
    reached = failed is None
    failed_owner = None if failed is None else _owner_of(failed.__cause__ or failed, generated)
    for step, _fields in checked.steps:
        step_id = step["id"]
        if step_id in preview.status or step["kind"] in ANCHOR_KINDS:  # an error; anchors: below
            continue
        if step["kind"] in REFERENCE_KINDS:
            try:
                value = getattr(joint, step["fields"]["name"])
                {"plane": preview.planes, "point": preview.points, "number": preview.results}[makes(step["kind"])][step_id] = value
                preview.status[step_id] = "ok"
            except Exception as error:
                preview.status[step_id] = "error"
                preview.errors[step_id] = _message(error)
            continue
        if step_id in tracer.ran:
            preview.status[step_id] = "ok"
        elif failed_owner is not None and not reached:
            preview.status[step_id] = "not_reached"
        else:
            preview.status[step_id] = "inactive"
    for step_id, features in tracer.features.items():
        preview.features[step_id] = features
    for step, _fields in checked.steps:
        if step["kind"] in FEATURE_KINDS and preview.status.get(step["id"]) == "ok" and not preview.features.get(step["id"]):
            preview.status[step["id"]] = "inactive"

    # The fastener anchors, by their role
    anchor_steps = [step for step, _ in checked.steps if step["kind"] in ANCHOR_KINDS and step["id"] not in preview.status]
    if anchor_steps:
        try:
            published = {anchor.role: anchor for anchor in joint.fastener_anchors}
        except Exception as error:
            owner = _owner_of(error, generated)
            for step in anchor_steps:
                if step["id"] == owner:
                    preview.status[owner] = "error"
                    preview.errors[owner] = _message(error)
                else:
                    preview.status[step["id"]] = "not_reached" if owner else "error"
                    if not owner:
                        preview.errors[step["id"]] = _message(error)
        else:
            for step in anchor_steps:
                anchor = published.get(step["fields"]["anchor_role"])
                if anchor is None:
                    preview.status[step["id"]] = "inactive"  # its condition is false
                else:
                    preview.anchors[step["id"]] = anchor
                    preview.status[step["id"]] = "ok"

    # What the steps' expressions came to (only checked expressions, as the code has them)
    for step, fields in checked.steps:
        values = {}
        for key, expression in fields.items():
            try:
                code = expression.code(lambda role: f"self.{role}_ref_side_index")
                values[key] = eval(code, {"math": math, "__builtins__": {"min": min, "max": max, "abs": abs}}, {"self": joint})
            except Exception:
                continue
        preview.step_values[step["id"]] = values

    # Pockets: their box, in words
    for step, _fields in checked.steps:
        if step["kind"] == "pocket" and preview.status.get(step["id"]) == "error":
            problem = _pocket_problem(joint, step, preview, design)
            preview.errors[step["id"]] = problem or (
                "The six planes don't close a box: each pair (top/bottom, sides, ends) must face each other across the pocket. (" + preview.errors[step["id"]] + ")"
            )

    # The parameters' values
    for name in checked.parameters:
        owner = f"param:{name}"
        try:
            preview.values[name] = getattr(joint, name)
            preview.status.setdefault(owner, "ok")
        except Exception as error:
            preview.status[owner] = "error"
            preview.errors[owner] = _message(error)
    return preview


class _Tracer:
    """Follows the generated code's lines: which steps ran, and which features each added."""

    def __init__(self, generated, joint):
        self.generated = generated
        self.joint = joint
        self.ran = set()
        self.features = {}  # step id -> [(beam, feature)]
        self._owner = None
        self._count = 0
        self._beams = {id(beam): beam for beam in joint.elements}

    def trace(self, frame, event, arg):
        if frame.f_code.co_filename != FILENAME:
            return None
        return self.local

    def local(self, frame, event, arg):
        if event in ("line", "return"):
            self._settle()
            if event == "line":
                owner = self.generated.owner(frame.f_lineno)
                if owner is not None and frame.f_code.co_name in ("add_extensions", "add_features"):
                    text = linecache.getline(FILENAME, frame.f_lineno).strip()
                    if not text.startswith(("#", "if ")):  # the step's body, not its condition
                        self.ran.add(owner)
                    self._owner = owner
        return self.local

    def _settle(self):
        """Gives the features added since the last line to the step that line belongs to."""
        features = self.joint.features
        if len(features) > self._count:
            for feature in features[self._count :]:
                beam = next((b for b in self.joint.elements if any(f is feature for f in b.features)), None)
                self.features.setdefault(self._owner, []).append((beam, feature))
            self._count = len(features)

    def flush(self):
        self._settle()


def _owner_of(error, generated):
    """The parameter or step whose line raised `error` (the innermost line of generated code)."""
    owner = None
    for frame, line_number in traceback.walk_tb(error.__traceback__):
        if frame.f_code.co_filename == FILENAME:
            owner = generated.owner(line_number) or owner
    return owner


def _message(error):
    text = str(error) or type(error).__name__
    debug = getattr(error, "debug_info", None)
    if debug and debug not in text:
        text = f"{text}: {debug}"
    return text


def _resolved_plane(joint, value, step_ids, preview):
    """The plane a plane field's `value` names in a running joint, or None."""
    side = side_of(value)
    if side is not None:
        index = side_index(joint, *side)
        return None if index is None else getattr(joint, side[0]).ref_sides[index]
    step_id = step_ids.get(value[1:])
    return preview.planes.get(step_id)


def _pocket_problem(joint, step, preview, design):
    """Why a pocket's six planes make no box, in words, or None if it isn't that simple."""
    if joint is None:
        return None
    labels = {field.key: field.label for field in STEP_KINDS["pocket"]["fields"]}
    step_ids = {s["fields"].get("name"): s["id"] for s in design["steps"] if s["kind"] in REFERENCE_KINDS}
    planes = {}
    for key in ("top", "bottom", "side_a", "side_b", "end_a", "end_b"):
        plane = _resolved_plane(joint, step["fields"].get(key, ""), step_ids, preview)
        if plane is None:
            return None
        planes[key] = plane

    def parallel(a, b):
        return abs(abs(a.normal.unitized().dot(b.normal.unitized())) - 1) < 1e-6

    for a, b in (("top", "bottom"), ("side_a", "side_b"), ("end_a", "end_b")):
        pa, pb = planes[a], planes[b]
        if not parallel(pa, pb):
            continue
        if abs(pa.normal.unitized().dot(pb.point - pa.point)) < 1e-6:
            return f"{labels[a]} and {labels[b]} are the same plane, so the pocket has no room between them. Choose another plane, or give one of them an offset."
    keys = list(planes)
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            if {a, b} in ({"top", "bottom"}, {"side_a", "side_b"}, {"end_a", "end_b"}):
                continue
            if parallel(planes[a], planes[b]):
                return f"{labels[a]} and {labels[b]} are parallel, so they can't close the box from two directions. {labels[a]} should face its own pair across the pocket."
    return None
