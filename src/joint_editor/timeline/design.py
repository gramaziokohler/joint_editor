"""A joint's design: its setup, test beams, parameters and timeline of steps.

A design is plain data (``to_data``/``from_data``): it is what the designer edits, what the
generated file embeds, and what reopens it. `check` says which parameters and steps can be
used, and why the others can't, so the code is only generated from the parts that work.

The kinds of step and their fields are in `joint_editor.timeline.catalogue`.
"""
from __future__ import annotations

import copy
import re

from joint_editor.timeline.catalogue import AGAINST_NORMAL
from joint_editor.timeline.catalogue import ANCHOR_KINDS
from joint_editor.timeline.catalogue import AXIS
from joint_editor.timeline.catalogue import BEAM_POINTS
from joint_editor.timeline.catalogue import CATEGORIES
from joint_editor.timeline.catalogue import EXTENSION_KINDS
from joint_editor.timeline.catalogue import FEATURE_KINDS
from joint_editor.timeline.catalogue import JOINT
from joint_editor.timeline.catalogue import LONG_SIDES
from joint_editor.timeline.catalogue import NEAREST
from joint_editor.timeline.catalogue import OWN_NORMAL
from joint_editor.timeline.catalogue import REFERENCE_KINDS
from joint_editor.timeline.catalogue import REFERENCE_TYPES
from joint_editor.timeline.catalogue import SIDES
from joint_editor.timeline.catalogue import STEP_KINDS
from joint_editor.timeline.catalogue import WORLD_DIRECTIONS
from joint_editor.timeline.catalogue import Field
from joint_editor.timeline.catalogue import makes
from joint_editor.timeline.expressions import ANGLE
from joint_editor.timeline.expressions import RESERVED
from joint_editor.timeline.expressions import Expression
from joint_editor.timeline.expressions import ExpressionError
from joint_editor.timeline.expressions import is_identifier

#: The design format's version, kept in every file
VERSION = 1

#: The topologies a design can be made for: key -> (label, compas_timber name, beams: (min, max))
TOPOLOGIES = {
    "L": ("L: the ends of both beams meet", "TOPO_L", (2, 2)),
    "T": ("T: the end of one beam meets the side of the other", "TOPO_T", (2, 2)),
    "X": ("X: the beams cross", "TOPO_X", (2, 2)),
    "Y": ("Y: three or more beams meet at their ends", "TOPO_Y", (3, None)),
    "K": ("K: three or more beams, one or more meeting another's side", "TOPO_K", (3, None)),
}

#: Kinds of parameter: kind -> label
PARAMETER_KINDS = {"length": "Length", "angle": "Angle (°)", "number": "Number", "bool": "Yes/No"}


def default_design() -> dict:
    """A new design: a T joint between two beams, no parameters, no steps."""
    return {
        "version": VERSION,
        "name": "MyJoint",
        "description": "",
        "topology": "T",
        "roles": ["main_beam", "cross_beam"],
        "beams": [
            # main_beam: its end meets the side of cross_beam
            {"start": [0, 900, 0], "end": [0, 0, 0], "width": 80, "height": 160, "normal": [0, 0, 1], "faces": "cross_beam"},
            {"start": [-600, 0, 0], "end": [600, 0, 0], "width": 100, "height": 200, "normal": [0, 0, 1], "faces": "main_beam"},
        ],
        "parameters": [],
        "steps": [],
        "marker": None,
    }


def default_faces(roles, index):
    """The beam a beam's reference side faces, unless chosen: the second faces the first, the
    others the second (in a T or K, the beam the others meet)."""
    return roles[0] if index == 1 else roles[1]


def new_beam(design) -> tuple:
    """A beam to add to `design`: ``(role, spec)``. It mirrors the first beam through its end
    at the joint, as another beam meeting the joint from the other side."""
    roles = design["roles"]
    count = len(roles) + 1
    while f"beam_{count}" in roles:
        count += 1
    first = design["beams"][0]
    start, end = first["start"], first["end"]
    mirrored = [2 * e - s for s, e in zip(start, end)]
    spec = {"start": mirrored, "end": list(end), "width": first["width"], "height": first["height"], "normal": list(first["normal"]), "faces": roles[1]}
    return f"beam_{count}", spec


def new_step(kind: str, design: dict, position=None, beam=None) -> dict:
    """A step of `kind`, to go at `position` in the timeline (the end by default), with its id
    and name unused in `design`, and values that make a working step to start from. A kind
    that works on a beam works on `beam`, if given."""
    if kind not in STEP_KINDS:
        raise ValueError(f"Unknown kind of step: {kind!r}")
    spec = STEP_KINDS[kind]
    ids = {step["id"] for step in design["steps"]}
    number = 1
    while f"s{number}" in ids:
        number += 1
    names = {step["fields"].get("name") for step in design["steps"]} | {p["name"] for p in design["parameters"]}
    prefix = {"plane": "plane", "point": "point"}.get(makes(kind), _ANCHOR_PREFIX.get(kind, kind))
    count = sum(1 for step in design["steps"] if step["kind"] == kind) + 1
    while f"{prefix}_{count}" in names:
        count += 1
    fields = {}
    for field in spec["fields"]:
        if field.type in ("name", "tag"):
            fields[field.key] = f"{prefix}_{count}"
        elif field.type == "roles":
            fields[field.key] = list(design["roles"])
        elif field.type == "bool":
            fields[field.key] = bool(field.default)
        else:
            fields[field.key] = field.default if field.default is not None else ""
    fields.update(_starting_values(kind, design, position, beam))
    return {
        "id": f"s{number}",
        "kind": kind,
        "label": f"{spec['label']} {count}",
        "fields": fields,
        "condition": "",
        "suppressed": False,
    }


#: What a new anchor's role starts as: face_1, axis_1, node_1
_ANCHOR_PREFIX = {"face_anchor": "face", "axis_anchor": "axis", "point_anchor": "node"}


def _beam_of(plane, steps):
    """The role of the beam a plane was made from, through the planes in between, or None."""
    made = {f"@{step['fields'].get('name')}": step["fields"].get("base", "") for step in steps}
    for _ in steps:  # no longer a way back than there are steps, even if two name each other
        plane = made.get(plane, plane)
    side = side_of(plane)
    return side[0] if side else None


def _starting_values(kind, design, position, beam=None):
    """What a new step starts with: the usual case, from what is before it in the timeline.
    `a` is the first beam (in a T, the one whose end meets the other), `b` the second. For a
    chosen `beam` it is the usual case with that beam in its place, facing the other."""
    roles = design["roles"]
    a, b = roles[:2]
    steps = design["steps"][: len(design["steps"]) if position is None else position]
    if beam is None:
        return _values_between(kind, design, steps, a, b)
    other = default_faces(roles, roles.index(beam))
    usual = _values_between(kind, design, steps, a, b)
    if "beam" not in usual:
        return usual
    if usual["beam"] == b:
        return _values_between(kind, design, steps, other, beam)
    # Its own plane would cut the beam along its side; the other beam's is what it meets.
    met = [step for step in steps if _beam_of(f"@{step['fields'].get('name')}", steps) != beam]
    return _values_between(kind, design, met, beam, other)


def _values_between(kind, design, steps, a, b):

    def made(what):
        return [f"@{step['fields']['name']}" for step in steps if makes(step["kind"]) == what and step["fields"].get("name")]

    planes, points = made("plane"), made("point")
    last_plane = planes[-1] if planes else f"{b}.ref"
    last_point = points[-1] if points else JOINT
    lengths = [p["name"] for p in design["parameters"] if p["kind"] == "length"]
    depth = lengths[0] if lengths else "20"
    side = side_of(last_plane)
    axis_of_plane = f"{side[0]}.{AXIS}" if side else f"{a}.{AXIS}"
    starts = {
        "plane": {"base": f"{b}.ref"},
        "move": {"base": last_plane, "distance": depth if lengths else "0"},
        "rotate": {"base": last_plane, "axis": axis_of_plane},
        "plane_at": {"point": last_point, "normal": f"{a}.{AXIS}"},
        "plane_3p": {"a": f"{a}.joint_point", "b": f"{a}.far_point", "c": f"{b}.far_point"},
        "halfway": {"a": f"{a}.{AXIS}", "b": f"{b}.{AXIS}"},
        "point": {"along": f"{a}.{AXIS}"},
        "intersection": {"through": f"{a}.far_point", "along": f"{a}.{AXIS}", "plane": f"{b}.ref"},
        "project": {"point": last_point, "plane": last_plane},
        "distance": {"start": f"{b}.ref", "end": f"{b}.opp"},
        "angle": {"a": f"{a}.{AXIS}", "b": f"{b}.{AXIS}"},
        "extend": {"beam": a, "plane": last_plane},
        "extend_by": {"beam": a, "length": depth},
        "cut": {"beam": a, "plane": last_plane},
        "double_cut": {"beam": a, "plane_a": f"{b}.ref", "plane_b": last_plane if planes else f"{b}.front"},
        "lap": {"beam": b, "plane": f"{a}.ref", "width": f"{a}.side_depth", "depth": depth},
        "pocket": {
            "beam": b,
            "top": f"{b}.ref",
            "bottom": last_plane if planes else f"{b}.opp",
            "side_a": f"{a}.ref",
            "side_b": f"{a}.opp",
            "end_a": f"{a}.front",
            "end_b": f"{a}.back",
        },
        "slot": {"beam": a, "plane": f"{a}.ref", "offset": f"{a}.side_depth / 2", "depth": f"{b}.side_depth", "thickness": "20"},
        "drilling": {"beam": b, "through": JOINT, "along": f"{b}.front", "length": f"{b}.side_width + 40", "diameter": "16"},
        "face_anchor": {"plane": f"{b}.front", "center": JOINT, "xaxis": f"{b}.{AXIS}"},
        "axis_anchor": {"through": JOINT, "along": f"{a}.{AXIS}", "surface": f"{b}.opp", "xaxis": f"{b}.{AXIS}"},
        "point_anchor": {"point": JOINT},
        "tenon": {"beam": a, "into": b, "plane": f"{b}.ref", "length": f"{b}.side_depth / 2", "width": f"{a}.side_width / 3", "height": f"{a}.side_depth / 2"},
    }
    return starts.get(kind, {})


def new_parameter(design: dict, kind="length") -> dict:
    """A parameter with a name unused in `design`."""
    names = {p["name"] for p in design["parameters"]} | {step["fields"].get("name") for step in design["steps"]}
    count = len(design["parameters"]) + 1
    while f"param_{count}" in names:
        count += 1
    value = {"length": "10", "angle": "0", "number": "1", "bool": "False"}[kind]
    return {"name": f"param_{count}", "expression": value, "kind": kind, "exposed": True, "description": "", "min": "", "max": ""}


def parameter_range(parameter) -> tuple:
    """A parameter's range, ``(min, max)``: numbers, or None where it has none. Raises
    ExpressionError if one isn't a number, or the minimum is above the maximum."""
    bounds = []
    for key, word in (("min", "minimum"), ("max", "maximum")):
        text = str(parameter.get(key) or "").strip()
        if not text:
            bounds.append(None)
            continue
        try:
            bounds.append(float(text))
        except ValueError:
            raise ExpressionError(f"The {word} must be a number, not {text!r}") from None
    low, high = bounds
    if low is not None and high is not None and low > high:
        raise ExpressionError(f"The minimum ({low:g}) is above the maximum ({high:g})")
    return low, high


def out_of_range(value, low, high):
    """Why `value` is outside ``[low, high]`` (either may be None), or None."""
    if low is not None and value < low:
        return f"{value:g} is below its minimum, {low:g}"
    if high is not None and value > high:
        return f"{value:g} is above its maximum, {high:g}"
    return None


def normalized(data: dict) -> dict:
    """A copy of a design read from a file or the browser, with what is missing filled in."""
    design = default_design()
    design.update(copy.deepcopy(data))
    design["version"] = VERSION
    for index, beam in enumerate(design["beams"]):
        if beam.get("faces") not in design["roles"] or beam.get("faces") == design["roles"][index]:
            beam["faces"] = default_faces(design["roles"], index)
    for parameter in design["parameters"]:
        parameter.setdefault("kind", "length")
        parameter.setdefault("exposed", True)
        parameter.setdefault("description", "")
        parameter.setdefault("min", "")
        parameter.setdefault("max", "")
    for step in design["steps"]:
        step.setdefault("label", STEP_KINDS.get(step["kind"], {}).get("label", step["kind"]))
        step.setdefault("condition", "")
        step.setdefault("suppressed", False)
        step.setdefault("fields", {})
        for field in STEP_KINDS.get(step["kind"], {}).get("fields", []):
            if field.key not in step["fields"] and field.default is not None:
                step["fields"][field.key] = field.default  # a field newer than the file
    return design


def class_name_error(name: str):
    """Why `name` can't be the joint's class name, or None."""
    if not is_identifier(name):
        return "The joint's name must be a Python name, e.g. NotchedTButtJoint"
    if not re.match(r"[A-Z]", name):
        return "Start the joint's name with a capital letter, e.g. NotchedTButtJoint"
    return None


def side_of(ref: str):
    """``(role, key)`` of a reference that names a beam (``"cross_beam.ref"``,
    ``"main_beam.axis"``), or None (``"@name"``, ``"joint"``, ``"normal"``, ``"world.x"``)."""
    if not ref or ref.startswith(("@", "world.")) or "." not in ref:
        return None
    role, _, key = ref.partition(".")
    return role, key


def topology_count_error(topology, count):
    """Why `count` beams can't make a `topology` joint, or None."""
    low, high = TOPOLOGIES[topology][2]
    if count < low:
        return f"A {topology} joint needs at least {low} beams: add one, or choose L, T or X"
    if high is not None and count > high:
        return f"A {topology} joint is between {high} beams: remove one, or choose Y or K"
    return None


class Checked:
    """What `check` found: the usable parameters and steps, and the problems.

    Attributes
    ----------
    parameters : dict
        Usable parameters: name -> (parameter, Expression).
    steps : list of (step, {field key: Expression})
        Usable steps, in timeline order (not suppressed, before the marker).
    outputs : dict
        What the usable steps make: name -> "plane", "point" or "number".
    errors : dict
        ``"param:<name>"`` or a step id -> message.
    skipped : set
        Step ids left out: suppressed, or after the marker.
    """

    def __init__(self):
        self.parameters = {}
        self.steps = []
        self.outputs = {}
        self.errors = {}
        self.skipped = set()
        self.design_errors = []
        self.made_by_steps = set()  # every name a step of the design makes, usable or not

    @property
    def planes(self) -> dict:
        """Usable planes: name -> step."""
        return {step["fields"]["name"]: step for step, _ in self.steps if makes(step["kind"]) == "plane"}

    def numbers(self) -> list:
        """The names of the usable measurements."""
        return [name for name, what in self.outputs.items() if what == "number"]

    def uses_angle(self) -> bool:
        expressions = [expression for _, expression in self.parameters.values()]
        expressions += [expression for _, fields in self.steps for expression in fields.values()]
        return any(expression.uses_angle for expression in expressions)


def check(design: dict, until_marker=True) -> Checked:
    """Checks a design: which parameters and steps can go into the code.

    A parameter or step is left out with a message if it is wrong itself or uses something
    left out, so one mistake doesn't stop the rest of the joint from previewing.

    Parameters
    ----------
    until_marker : bool
        Leave out the steps after the timeline's marker (the preview), or not (the saved file).
    """
    result = Checked()
    roles = list(design["roles"])
    name_error = class_name_error(design["name"])
    if name_error:
        result.design_errors.append(name_error)
    if design["topology"] not in TOPOLOGIES:
        result.design_errors.append(f"Unknown topology {design['topology']!r}")
    else:
        count_error = topology_count_error(design["topology"], len(roles))
        if count_error:
            result.design_errors.append(count_error)
    if len(roles) < 2 or len(set(roles)) != len(roles) or not all(is_identifier(role) for role in roles):
        result.design_errors.append("Each beam needs its own role name (a Python name)")
    for index, beam in enumerate(design["beams"]):
        if beam.get("faces") not in roles or beam.get("faces") == roles[index]:
            result.design_errors.append(f"{roles[index]} must face another beam")
    result.made_by_steps = {step["fields"].get("name") for step in design["steps"] if makes(step["kind"])}

    # Parameters, in dependency order: one may use any other, but not in a cycle
    names = [p["name"] for p in design["parameters"]]
    pending = {}
    for parameter in design["parameters"]:
        key = f"param:{parameter['name']}"
        name = parameter["name"]
        if not is_identifier(name):
            result.errors[key] = "Not a Python name"
        elif name in RESERVED or name in roles:
            result.errors[key] = f"{name!r} is taken"
        elif names.count(name) > 1:
            result.errors[key] = "Two parameters have this name"
        else:
            try:
                expression = Expression(parameter["expression"], roles, names)
                low, high = parameter_range(parameter) if parameter["kind"] in ("length", "angle", "number") else (None, None)
                literal = expression.literal
                if isinstance(literal, (int, float)) and not isinstance(literal, bool):
                    problem = out_of_range(literal, low, high)
                    if problem:
                        raise ExpressionError(problem)
                pending[name] = (parameter, expression)
            except ExpressionError as error:
                message = str(error)
                if _unknown(message) in result.made_by_steps:
                    message = f"Uses {_unknown(message)!r}, which a step measures: parameters can't use steps' results"
                result.errors[key] = message
    while pending:
        progressed = False
        for name, (parameter, expression) in list(pending.items()):
            missing = [used for used in expression.parameters if used not in result.parameters]
            broken = [used for used in missing if used not in pending]
            if broken:
                result.errors[f"param:{name}"] = f"Uses {broken[0]!r}, which has a problem"
                del pending[name]
                progressed = True
            elif not missing:
                result.parameters[name] = (parameter, expression)
                del pending[name]
                progressed = True
        if not progressed:  # what is left uses itself, in a cycle
            for name in pending:
                result.errors[f"param:{name}"] = "Uses itself, through other parameters"
            break

    # Steps, in timeline order: a step may use what the steps before it made
    marker = design.get("marker")
    taken = set(names) | set(roles) | RESERVED
    anchor_roles = set()
    for index, step in enumerate(design["steps"]):
        if step.get("suppressed") or (until_marker and marker is not None and index >= marker):
            result.skipped.add(step["id"])
            continue
        try:
            fields = _check_step(step, roles, result, taken)
        except ExpressionError as error:
            result.errors[step["id"]] = str(error)
            continue
        if makes(step["kind"]):
            taken.add(step["fields"]["name"])
            result.outputs[step["fields"]["name"]] = makes(step["kind"])
        if step["kind"] in ANCHOR_KINDS:
            role = step["fields"]["anchor_role"]
            if role in anchor_roles:
                result.errors[step["id"]] = f"Role: another anchor is {role!r}; fasteners pick anchors by role"
                continue
            anchor_roles.add(role)
        result.steps.append((step, fields))
    return result


def _check_step(step, roles, result, taken):
    kind = step["kind"]
    if kind not in STEP_KINDS:
        raise ExpressionError(f"Unknown kind of step {kind!r}")
    values = step["fields"]
    expressions = {}
    names = list(result.parameters) + result.numbers()
    for field in STEP_KINDS[kind]["fields"]:
        key, label, type_ = field.key, field.label, field.type
        value = values.get(key, field.default)  # a design older than the field has its default
        if type_ == "name":
            if not value or not is_identifier(value):
                raise ExpressionError(f"{label}: must be a Python name, e.g. butt_plane")
            if value in taken:
                raise ExpressionError(f"{label}: {value!r} is taken")
        elif type_ == "role":
            if value not in roles:
                raise ExpressionError(f"{label}: choose a beam")
        elif type_ == "tag":
            if not isinstance(value, str) or not is_identifier(value):
                raise ExpressionError(f"{label}: a name like front_face")
        elif type_ == "roles":
            if not isinstance(value, list) or not value:
                raise ExpressionError(f"{label}: choose one beam or more")
            unknown = [role for role in value if role not in roles]
            if unknown:
                raise ExpressionError(f"{label}: there is no beam {unknown[0]!r}")
        elif type_ == "side":
            if value not in LONG_SIDES:
                raise ExpressionError(f"{label}: choose a side")
        elif type_ in REFERENCE_TYPES:
            check_reference(value, type_, label, roles, result.outputs)
        elif type_ == "expression":
            try:
                expressions[key] = Expression(value, roles, names)
            except ExpressionError as error:
                raise ExpressionError(f"{label}: {_unusable(error, result)}") from None
        elif type_ == "choice" and value not in dict(field.options):
            raise ExpressionError(f"{label}: choose one of {', '.join(dict(field.options))}")
    _check_kind(kind, values)
    condition = (step.get("condition") or "").strip()
    if condition:
        try:
            expressions["condition"] = Expression(condition, roles, names)
        except ExpressionError as error:
            raise ExpressionError(f"Only if: {_unusable(error, result)}") from None
    return expressions


def _check_kind(kind, values):
    """What a kind of step needs besides each field being right."""
    if kind == "pocket":
        box = [values.get(key) for key in ("top", "bottom", "side_a", "side_b", "end_a", "end_b")]
        twice = sorted({ref for ref in box if box.count(ref) > 1})
        if twice:
            raise ExpressionError(f"The pocket's box needs six different planes: {', '.join(twice)} is used twice")
    elif kind == "double_cut" and values.get("plane_a") == values.get("plane_b"):
        raise ExpressionError("Choose two different planes")
    elif kind == "halfway" and values.get("a") == values.get("b"):
        raise ExpressionError("The two directions are the same: choose two different ones")
    elif kind == "plane_3p" and len({values.get("a"), values.get("b"), values.get("c")}) < 3:
        raise ExpressionError("Choose three different points")
    elif kind == "distance" and values.get("start") == values.get("end"):
        raise ExpressionError("Choose two different things to measure between")
    elif kind == "tenon" and values.get("beam") == values.get("into"):
        raise ExpressionError("The tenon and the mortise go on two different beams")


def reference_type(value, outputs):
    """What a reference names: "plane", "point", "number", "axis" (a direction), "normal"
    (the moved plane's own), "nearest", or None if nothing."""
    if value in (OWN_NORMAL, AGAINST_NORMAL):
        return "normal"
    if value == NEAREST:
        return "nearest"
    if value == JOINT:
        return "point"
    if value in WORLD_DIRECTIONS:
        return "axis"
    if value.startswith("@"):
        return outputs.get(value[1:])
    side = side_of(value)
    if side is None:
        return None
    key = side[1]
    if key in SIDES:
        return "plane"
    if key in BEAM_POINTS:
        return "point"
    if key == AXIS:
        return "axis"
    return None


#: What each type of reference field accepts
ACCEPTS = {
    "plane": ("plane",),
    "point": ("point",),
    "pivot": ("point", "nearest"),
    "place": ("plane", "point"),
    "direction": ("axis", "plane", "normal"),  # a plane: its normal
    "axis": ("axis", "plane"),
}

_WANTED = {
    "plane": "a side or plane",
    "point": "a point",
    "pivot": "a point",
    "place": "a plane or point",
    "direction": "a direction",
    "axis": "a direction (a beam's axis, a world axis, or a side's or plane's normal)",
}


def check_reference(value, type_, label, roles, outputs):
    """Raises an ExpressionError if `value` can't be used in a reference field of `type_`."""
    if not value:
        raise ExpressionError(f"{label}: choose {_WANTED[type_]}")
    side = side_of(value)
    if side is not None and side[0] not in roles:
        raise ExpressionError(f"{label}: there is no beam {side[0]!r}")
    if value.startswith("@") and value[1:] not in outputs:
        raise ExpressionError(f"{label}: {value[1:]!r} is not made before this step, or has a problem")
    found = reference_type(value, outputs)
    if found is None:
        raise ExpressionError(f"{label}: unknown {value!r}")
    if found not in ACCEPTS[type_]:
        if found == "normal":
            raise ExpressionError(f"{label}: a plane can't turn around its own normal; choose an axis")
        raise ExpressionError(f"{label}: {value} is a {'direction' if found == 'axis' else found}; choose {_WANTED[type_]}")


def _unknown(message):
    match = re.match(r"Unknown name '(\w+)'", message)
    return match.group(1) if match else None


def _unusable(error, result):
    """An expression's error, saying so when it names something that has a problem."""
    message = str(error)
    name = _unknown(message)
    if name and f"param:{name}" in result.errors:
        return f"uses {name!r}, which has a problem"
    if name and name in result.made_by_steps:
        return f"uses {name!r}, which is measured after this step, or has a problem"
    return message


def references(design: dict, step_id=None) -> list:
    """What a step's reference fields may name: ``[(value, label, type), ...]`` with type
    "plane", "point", "axis" or "number" - the joint, the beams' axes, axis ends and sides,
    and what the steps before it make (all of them if `step_id` is None)."""
    options = [(JOINT, "The joint (where the axes meet)", "point")]
    for role in design["roles"]:
        options.append((f"{role}.{AXIS}", f"{role}: Axis, toward the joint", "axis"))
        for key, label in BEAM_POINTS.items():
            options.append((f"{role}.{key}", f"{role}: {label}", "point"))
        for side, label in SIDES.items():
            options.append((f"{role}.{side}", f"{role}: {label}", "plane"))
    for step in design["steps"]:
        if step["id"] == step_id:
            break
        what = makes(step["kind"])
        if what and step["fields"].get("name"):
            options.append((f"@{step['fields']['name']}", step["label"], what))
    return options


def rename_references(design: dict, old: str, new: str):
    """After a step's result was renamed from `old` to `new`: the steps naming it follow, and
    the expressions using it (a measurement)."""
    pattern = re.compile(rf"(?<![\w.]){re.escape(old)}(?!\w)")
    for step in design["steps"]:
        step["condition"] = pattern.sub(new, step.get("condition", ""))
        for field in STEP_KINDS.get(step["kind"], {}).get("fields", []):
            value = step["fields"].get(field.key)
            if value == f"@{old}":
                step["fields"][field.key] = f"@{new}"
            elif field.type == "expression" and isinstance(value, str):
                step["fields"][field.key] = pattern.sub(new, value)


def rename_parameter(design: dict, old: str, new: str):
    """After a parameter's name changed from `old` to `new`: the expressions using it follow."""
    pattern = re.compile(rf"(?<![\w.]){re.escape(old)}(?!\w)")

    def renamed(text):
        return pattern.sub(new, text) if isinstance(text, str) else text

    for parameter in design["parameters"]:
        parameter["expression"] = renamed(parameter["expression"])
    for step in design["steps"]:
        step["condition"] = renamed(step.get("condition", ""))
        for field in STEP_KINDS.get(step["kind"], {}).get("fields", []):
            if field.type == "expression":
                step["fields"][field.key] = renamed(step["fields"].get(field.key))


def rename_role(design: dict, old: str, new: str):
    """Renames a beam's role, in the roles and everywhere a step or expression names it."""
    design["roles"] = [new if role == old else role for role in design["roles"]]
    for beam in design["beams"]:
        if beam.get("faces") == old:
            beam["faces"] = new
    pattern = re.compile(rf"(?<![\w.]){re.escape(old)}(?=\.)")

    def renamed(text):
        return pattern.sub(new, text) if isinstance(text, str) else text

    for parameter in design["parameters"]:
        parameter["expression"] = renamed(parameter["expression"])
    for step in design["steps"]:
        step["condition"] = renamed(step.get("condition", ""))
        for field in STEP_KINDS.get(step["kind"], {}).get("fields", []):
            value = step["fields"].get(field.key)
            if field.type == "role" and value == old:
                step["fields"][field.key] = new
            elif field.type == "roles" and isinstance(value, list):
                step["fields"][field.key] = [new if role == old else role for role in value]
            elif field.type in (*REFERENCE_TYPES, "expression"):
                step["fields"][field.key] = renamed(value)


def remove_role(design: dict, index: int) -> str:
    """Removes a beam; the beams facing it face their default instead. Returns its role."""
    if len(design["roles"]) <= 2:
        raise ValueError("A joint has at least two beams")
    role = design["roles"].pop(index)
    design["beams"].pop(index)
    for step in design["steps"]:
        for field in STEP_KINDS.get(step["kind"], {}).get("fields", []):
            value = step["fields"].get(field.key)
            if field.type == "roles" and isinstance(value, list) and role in value:
                step["fields"][field.key] = [other for other in value if other != role]
    for other, beam in enumerate(design["beams"]):
        if beam.get("faces") == role:
            beam["faces"] = default_faces(design["roles"], other)
    return role


def side_index(joint, role, side):
    """The index (0-5, as ``ref_sides``) of a beam's side in a running joint, or None."""
    beam = getattr(joint, role)
    try:
        if side in ("joint_end", "far_end"):
            end, _ = beam.endpoint_closest_to_point(joint.location)
            at_start = end == "start"
            return (4 if at_start else 5) if side == "joint_end" else (5 if at_start else 4)
        base = getattr(joint, f"{role}_ref_side_index")
    except Exception:
        return None
    return (base + {"ref": 0, "front": 1, "opp": 2, "back": -1}[side]) % 4


__all__ = [
    "AGAINST_NORMAL",
    "ANGLE",
    "AXIS",
    "BEAM_POINTS",
    "CATEGORIES",
    "EXTENSION_KINDS",
    "FEATURE_KINDS",
    "JOINT",
    "LONG_SIDES",
    "NEAREST",
    "OWN_NORMAL",
    "PARAMETER_KINDS",
    "REFERENCE_KINDS",
    "SIDES",
    "STEP_KINDS",
    "TOPOLOGIES",
    "VERSION",
    "WORLD_DIRECTIONS",
    "Checked",
    "Field",
    "check",
    "default_design",
    "new_parameter",
    "new_step",
    "normalized",
    "out_of_range",
    "parameter_range",
    "references",
]
