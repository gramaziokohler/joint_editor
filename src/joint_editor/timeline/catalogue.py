"""The kinds of step a joint's timeline is made of, by category, and their fields.

A step is plain data: its kind, and a value for each field of that kind. The values that
name geometry ("references") are strings:

- a beam's side: ``"cross_beam.ref"``, ``"main_beam.joint_end"`` (see `SIDES`),
- a point of a beam's axis: ``"main_beam.joint_point"``, ``"main_beam.far_point"``,
- the joint's location: ``"joint"``,
- a beam's axis, as a direction toward the joint: ``"main_beam.axis"``,
- a world axis: ``"world.z"``,
- what an earlier step made (a plane, a point or a number): ``"@name"``.

Directions may also be a side's or a plane's normal (named as the side or plane), and for a
plane being moved, its own normal (``"normal"``, ``"-normal"``).
"""
from __future__ import annotations

from typing import NamedTuple

#: The categories of step, in the order they are offered: key -> (label, help)
CATEGORIES = {
    "geometry": ("Geometry", "Planes and points to build on: they change nothing by themselves."),
    "measure": ("Measure", "Numbers taken from the beams and the geometry; later steps use them by name."),
    "beams": ("Beams", "Changes to the beams' blanks, made before the processings."),
    "processing": ("Processings", "What is cut, milled and drilled: the BTLx processings."),
    "fasteners": (
        "Fastener anchors",
        "Where a fastener may attach. The joint publishes them (fastener_anchors); a fastener system - screws, dowels, a plate - binds to them.",
    ),
}

#: A beam's sides a reference can name: key -> label. The first four are its long sides,
#: relative to its reference side (compas_timber's ``<role>_ref_side_index``); the last two
#: are its end faces.
SIDES = {
    "ref": "Reference side",
    "front": "Front side",
    "opp": "Opposite side",
    "back": "Back side",
    "joint_end": "End at the joint",
    "far_end": "Far end",
}
LONG_SIDES = ("ref", "front", "opp", "back")

#: The points of a beam's axis a reference can name: key -> label
BEAM_POINTS = {"joint_point": "Axis end at the joint", "far_point": "Axis far end"}

#: The joint's location (where the first two beams' axes meet), as a point reference
JOINT = "joint"
#: A rotation's pivot: the point of the plane nearest the joint
NEAREST = "nearest"
#: A beam's axis, toward the joint: ``"<role>.axis"``
AXIS = "axis"
#: A moved plane's own normal, and against it (into a beam, for a side)
OWN_NORMAL = "normal"
AGAINST_NORMAL = "-normal"
#: The world's axes
WORLD_DIRECTIONS = {"world.x": "World X", "world.y": "World Y", "world.z": "World Z"}


class Field(NamedTuple):
    """A field of a kind of step.

    Types:

    - ``name``: a Python name, the property the step makes,
    - ``role``: a beam,
    - ``side``: a long side of the step's beam,
    - ``plane``: a side, or a plane made before,
    - ``point``: the joint, a point of a beam's axis, or a point made before,
    - ``pivot``: a point, or `NEAREST`,
    - ``place``: a plane or a point,
    - ``direction``: an axis (as below), or the moved plane's own normal,
    - ``axis``: a beam's axis, a world axis, or a side's or plane's normal,
    - ``expression``, ``bool``, ``choice`` (one of `options`).
    """

    key: str
    label: str
    type: str
    default: object = None
    section: str = ""
    unit: str = ""
    help: str = ""
    options: tuple = ()


#: The types of field that name geometry
REFERENCE_TYPES = ("plane", "point", "pivot", "place", "direction", "axis")

_KEEP = (("rest", "The rest of the beam, away from the joint"), ("normal", "As the planes' normals say"))


def _name():
    return Field("name", "Name in the code", "name", section="Result", help="The property the joint gets; later steps use it by this name")


def _role():
    return Field("anchor_role", "Role", "tag", section="Anchor", help="What a fastener picks it by, e.g. front_face: fastener_anchors.with_role(...)")


def _beams():
    return Field("beams", "Beams it involves", "roles", section="Beams", help="A fastener bound here drills or recesses these beams")


#: The kinds of step: key -> label, category, help, what it makes (None, "plane", "point",
#: "number") and its fields
STEP_KINDS = {
    # ---- Geometry -------------------------------------------------------------------------
    "plane": {
        "label": "Plane on a side",
        "category": "geometry",
        "makes": "plane",
        "help": "A plane on a beam's side (or another plane): moved along its normal, tilted around the side's length, or flipped.",
        "fields": [
            _name(),
            Field("base", "Start from", "plane", section="Plane", help="A beam's side, or a plane made before this step"),
            Field("offset", "Move along its normal", "expression", "0", section="Move", unit="mm"),
            Field("tilt", "Tilt around the side's length", "expression", "0", section="Move", unit="°"),
            Field("flip", "Flip: its normal points the other way", "bool", False, section="Move"),
        ],
    },
    "move": {
        "label": "Move plane",
        "category": "geometry",
        "makes": "plane",
        "help": "A plane moved by a distance: along its normal (e.g. a mill depth into a side), a beam's axis, or any direction.",
        "fields": [
            _name(),
            Field("base", "Plane", "plane", section="Plane"),
            Field("distance", "Move by", "expression", "0", section="Move", unit="mm"),
            Field("along", "Along", "direction", AGAINST_NORMAL, section="Move", help="Against a side's normal goes into the beam; a beam's axis points toward the joint"),
            Field("flip", "Flip: its normal points the other way", "bool", False, section="Options"),
        ],
    },
    "rotate": {
        "label": "Rotate plane",
        "category": "geometry",
        "makes": "plane",
        "help": "A plane turned by an angle around an axis, through a point.",
        "fields": [
            _name(),
            Field("base", "Plane", "plane", section="Plane"),
            Field("angle", "Turn by", "expression", "0", section="Turn", unit="°"),
            Field("axis", "Around", "axis", section="Turn", help="A beam's axis points toward the joint; turning follows the right-hand rule"),
            Field("pivot", "Through", "pivot", NEAREST, section="Turn"),
            Field("flip", "Flip: its normal points the other way", "bool", False, section="Options"),
        ],
    },
    "plane_at": {
        "label": "Plane at a point",
        "category": "geometry",
        "makes": "plane",
        "help": "A plane through a point, facing a direction: e.g. square to a beam's axis, at a point along it.",
        "fields": [
            _name(),
            Field("point", "Through", "point", section="Plane"),
            Field("normal", "Facing", "axis", section="Plane", help="The plane's normal"),
            Field("flip", "Flip: its normal points the other way", "bool", False, section="Options"),
        ],
    },
    "plane_3p": {
        "label": "Plane through 3 points",
        "category": "geometry",
        "makes": "plane",
        "help": "The plane through three points; its normal follows them counterclockwise (right-hand rule).",
        "fields": [
            _name(),
            Field("a", "First point", "point", section="Points"),
            Field("b", "Second point", "point", section="Points"),
            Field("c", "Third point", "point", section="Points"),
            Field("flip", "Flip: its normal points the other way", "bool", False, section="Options"),
        ],
    },
    "halfway": {
        "label": "Halfway plane",
        "category": "geometry",
        "makes": "plane",
        "help": "A plane through a point, halfway between two directions: e.g. a miter, between two beams' axes. Its normal is the first direction minus the second.",
        "fields": [
            _name(),
            Field("point", "Through", "point", JOINT, section="Plane"),
            Field("a", "Between", "axis", section="Plane"),
            Field("b", "And", "axis", section="Plane"),
            Field("flip", "Flip: its normal points the other way", "bool", False, section="Options"),
        ],
    },
    "point": {
        "label": "Point",
        "category": "geometry",
        "makes": "point",
        "help": "A point: the joint, an end of a beam's axis or another point, moved by a distance along a direction.",
        "fields": [
            _name(),
            Field("base", "Start from", "point", JOINT, section="Point"),
            Field("distance", "Move by", "expression", "0", section="Move", unit="mm"),
            Field("along", "Along", "axis", section="Move", help="A beam's axis points toward the joint"),
        ],
    },
    "intersection": {
        "label": "Line meets plane",
        "category": "geometry",
        "makes": "point",
        "help": "The point where a line meets a plane: e.g. where a beam's axis meets the other beam's side.",
        "fields": [
            _name(),
            Field("through", "Line through", "point", section="Line"),
            Field("along", "Along", "axis", section="Line"),
            Field("plane", "Meets", "plane", section="Plane"),
        ],
    },
    "project": {
        "label": "Point on plane",
        "category": "geometry",
        "makes": "point",
        "help": "A point projected on a plane: the plane's point nearest to it.",
        "fields": [
            _name(),
            Field("point", "Point", "point", section="Point"),
            Field("plane", "On", "plane", section="Point"),
        ],
    },
    # ---- Measure --------------------------------------------------------------------------
    "distance": {
        "label": "Distance",
        "category": "measure",
        "makes": "number",
        "help": "The distance between two points, a point and a plane, or two parallel planes (from the first one's point nearest the joint).",
        "fields": [
            _name(),
            Field("start", "From", "place", section="Measure"),
            Field("end", "To", "place", section="Measure"),
        ],
    },
    "angle": {
        "label": "Angle",
        "category": "measure",
        "makes": "number",
        "help": "The angle between two directions, in degrees (0 to 180).",
        "fields": [
            _name(),
            Field("a", "Between", "axis", section="Measure"),
            Field("b", "And", "axis", section="Measure"),
        ],
    },
    # ---- Beams ----------------------------------------------------------------------------
    "extend": {
        "label": "Extend to plane",
        "category": "beams",
        "help": "Lengthens a beam's blank up to a plane, so that a cut there has wood to cut.",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("plane", "Up to", "plane", section="Where"),
        ],
    },
    "extend_by": {
        "label": "Extend by",
        "category": "beams",
        "help": "Lengthens a beam's blank by a length, at the joint or at its far end.",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("end", "At", "choice", "joint", section="Where", options=(("joint", "The end at the joint"), ("far", "The far end"))),
            Field("length", "By", "expression", section="Where", unit="mm"),
        ],
    },
    # ---- Processings ----------------------------------------------------------------------
    "cut": {
        "label": "Cut",
        "category": "processing",
        "help": "Cuts a beam with a plane (a Jack Rafter Cut).",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("plane", "Cut with", "plane", section="Where"),
            Field(
                "keep",
                "Keep",
                "choice",
                "rest",
                section="Where",
                options=(("rest", "The rest of the beam, away from the joint"), ("normal", "The side the plane's normal points away from")),
            ),
            Field("side", "Reference side (BTLx)", "side", "ref", section="Options"),
        ],
    },
    "double_cut": {
        "label": "Double cut",
        "category": "processing",
        "help": "Cuts a beam's end with two planes at once (a Double Cut): the line where they meet must cross the beam.",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("plane_a", "First plane", "plane", section="Where"),
            Field("plane_b", "Second plane", "plane", section="Where"),
            Field("keep", "Keep", "choice", "rest", section="Where", options=_KEEP),
        ],
    },
    "lap": {
        "label": "Lap",
        "category": "processing",
        "help": "A lap (notch) into a beam's side: from a plane, the given width back against its normal, and deep.",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("side", "Into side", "side", "ref", section="Apply on"),
            Field("plane", "From plane", "plane", section="Where", help="One edge of the lap; it is as wide as Width, back against the plane's normal"),
            Field("width", "Width", "expression", section="Size", unit="mm"),
            Field("depth", "Depth", "expression", section="Size", unit="mm"),
        ],
    },
    "pocket": {
        "label": "Pocket",
        "category": "processing",
        "help": "A pocket in a beam: the box between six planes, milled from one of its sides.",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("side", "Milled from side", "side", "ref", section="Apply on"),
            Field("top", "Top", "plane", section="Box"),
            Field("bottom", "Bottom", "plane", section="Box"),
            Field("side_a", "Side", "plane", section="Box"),
            Field("side_b", "Other side", "plane", section="Box"),
            Field("end_a", "End", "plane", section="Box"),
            Field("end_b", "Other end", "plane", section="Box"),
            Field("undercut", "Allow undercuts (conical tool)", "bool", False, section="Options"),
        ],
    },
    "slot": {
        "label": "Slot",
        "category": "processing",
        "help": "A slot sawn into a beam's end, centred on a plane along the beam (compas_timber takes planes parallel to the beam's reference side).",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("plane", "Slot plane", "plane", section="Where", help="Runs along the beam and through its end face"),
            Field(
                "offset", "Into the beam by", "expression", "0", section="Where", unit="mm", help="Moves the plane against its normal: half the beam centres the slot on a side"
            ),
            Field("depth", "Depth", "expression", section="Size", unit="mm", help="How far into the beam, from its end"),
            Field("thickness", "Thickness", "expression", section="Size", unit="mm"),
        ],
    },
    "drilling": {
        "label": "Drilling",
        "category": "processing",
        "help": "A hole drilled into a beam: along a direction, centred on a point.",
        "fields": [
            Field("beam", "Apply on", "role", section="Apply on"),
            Field("through", "Through", "point", section="Where", help="The middle of the hole's line"),
            Field("along", "Along", "axis", section="Where"),
            Field("length", "Length", "expression", section="Size", unit="mm"),
            Field("diameter", "Diameter", "expression", section="Size", unit="mm"),
        ],
    },
    "tenon": {
        "label": "Tenon & mortise",
        "category": "processing",
        "help": "A tenon on one beam's end, from a shoulder plane, and the mortise it fits in the other beam.",
        "fields": [
            Field("beam", "Tenon on", "role", section="Apply on"),
            Field("into", "Mortise in", "role", section="Apply on"),
            Field("plane", "Shoulder", "plane", section="Where", help="Where the tenon starts: usually the other beam's side"),
            Field("length", "Length", "expression", section="Size", unit="mm", help="How far the tenon reaches past the shoulder"),
            Field("width", "Width", "expression", section="Size", unit="mm"),
            Field("height", "Height", "expression", section="Size", unit="mm"),
            Field("offset", "Offset across", "expression", "0", section="Options", unit="mm"),
            Field("rotation", "Rotation", "expression", "0", section="Options", unit="°"),
            Field("shape", "Shape", "choice", "square", section="Options", options=(("square", "Square"), ("automatic", "Rounded, as milled"))),
        ],
    },
    "face_anchor": {
        "label": "Face anchor",
        "category": "fasteners",
        "help": "A face a fastener may sit on, e.g. a plate: a frame on a plane, centred at a point, its x-axis (the plate's width) along a direction. compas_timber's FACE anchor.",
        "fields": [
            _role(),
            Field("plane", "On", "plane", section="Where", help="The face: its normal points out of the wood"),
            Field("center", "Centred at", "point", JOINT, section="Where", help="Moved onto the plane"),
            Field("xaxis", "X along", "axis", section="Where", help="The frame's x-axis (a plate's width), laid into the plane"),
            _beams(),
        ],
    },
    "axis_anchor": {
        "label": "Axis anchor",
        "category": "fasteners",
        "help": "A line a fastener goes in along, e.g. a screw or a dowel: it enters the wood where a line meets a plane; the frame's z points out of the wood. compas_timber's AXIS anchor.",
        "fields": [
            _role(),
            Field("through", "Line through", "point", JOINT, section="Where"),
            Field("along", "Pointing out along", "axis", section="Where", help="The direction out of the wood: the fastener goes in the other way"),
            Field("surface", "Enters at", "plane", section="Where", help="The face it goes in through"),
            Field("xaxis", "X along", "axis", section="Where", help="Turns a pattern of screws around the axis"),
            _beams(),
        ],
    },
    "point_anchor": {
        "label": "Point anchor",
        "category": "fasteners",
        "help": "A point a fastener is centred on, e.g. a ball node. compas_timber's POINT anchor.",
        "fields": [
            _role(),
            Field("point", "At", "point", JOINT, section="Where"),
            _beams(),
        ],
    },
}

#: The kinds of anchor step: kind -> compas_timber's AnchorKind
ANCHOR_KINDS = {"face_anchor": "FACE", "axis_anchor": "AXIS", "point_anchor": "POINT"}

#: Steps that make something (a plane, point or number) later steps use; the others change the beams
REFERENCE_KINDS = tuple(kind for kind, spec in STEP_KINDS.items() if spec.get("makes"))
EXTENSION_KINDS = tuple(kind for kind, spec in STEP_KINDS.items() if spec["category"] == "beams")
FEATURE_KINDS = tuple(kind for kind, spec in STEP_KINDS.items() if spec["category"] == "processing")


def makes(kind):
    """What a kind of step makes: "plane", "point", "number", or None."""
    return STEP_KINDS.get(kind, {}).get("makes")
