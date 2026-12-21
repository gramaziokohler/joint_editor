"""Joints to start from: compas_timber's usual joints, as timelines of steps to change.

Each is a design (see `design`), made of the same steps the + menu adds, so each step can be
looked at, changed or taken out.
"""
from __future__ import annotations

from joint_editor.timeline.design import default_design
from joint_editor.timeline.design import new_parameter
from joint_editor.timeline.design import new_step

# Test beams, in mm: main_beam first.
_T_BEAMS = [
    {"start": [0, 900, 0], "end": [0, 0, 0], "width": 80, "height": 160, "normal": [0, 0, 1], "faces": "cross_beam"},
    {"start": [-600, 0, 0], "end": [600, 0, 0], "width": 100, "height": 200, "normal": [0, 0, 1], "faces": "main_beam"},
]
_L_BEAMS = [
    {"start": [0, 900, 0], "end": [0, 0, 0], "width": 100, "height": 160, "normal": [0, 0, 1], "faces": "cross_beam"},
    {"start": [900, 0, 0], "end": [0, 0, 0], "width": 100, "height": 160, "normal": [0, 0, 1], "faces": "main_beam"},
]
_X_BEAMS = [
    {"start": [0, 600, 0], "end": [0, -600, 0], "width": 100, "height": 160, "normal": [0, 0, 1], "faces": "cross_beam"},
    {"start": [-600, 0, 0], "end": [600, 0, 0], "width": 100, "height": 160, "normal": [0, 0, 1], "faces": "main_beam"},
]


def _design(name, description, topology, beams):
    design = default_design()
    design.update(name=name, description=description, topology=topology, beams=[dict(beam) for beam in beams])
    return design


def _step(design, kind, label, **fields):
    step = new_step(kind, design)
    step["label"] = label
    step["fields"].update(fields)
    design["steps"].append(step)
    return step


def _parameter(design, name, expression, description, kind="length"):
    parameter = new_parameter(design, kind)
    parameter.update(name=name, expression=expression, description=description)
    design["parameters"].append(parameter)
    return parameter


def t_butt():
    design = _design("TButtJoint", "The end of main_beam is cut flush with the side of cross_beam.", "T", _T_BEAMS)
    _step(design, "extend", "Extend main beam", beam="main_beam", plane="cross_beam.ref")
    _step(design, "cut", "Cut main beam", beam="main_beam", plane="cross_beam.ref", keep="rest")
    return design


def notched_t_butt():
    design = _design("NotchedTButtJoint", "The end of main_beam butts against cross_beam, which gets a lap as deep as mill_depth.", "T", _T_BEAMS)
    _parameter(design, "mill_depth", "20", "Depth of the lap in cross_beam")
    _step(design, "plane", "Butt plane", name="butt_plane", base="cross_beam.ref", offset="mill_depth", flip=True)
    _step(design, "extend", "Extend main beam", beam="main_beam", plane="@butt_plane")
    _step(design, "cut", "Cut main beam", beam="main_beam", plane="@butt_plane", keep="rest")
    lap = _step(design, "lap", "Lap in cross beam", beam="cross_beam", plane="main_beam.ref", width="main_beam.side_depth", depth="mill_depth")
    lap["condition"] = "mill_depth > 0"
    return design


def l_butt():
    design = _design("LButtJoint", "The end of main_beam butts against the side of cross_beam, whose end is cut flush with main_beam's outer side.", "L", _L_BEAMS)
    _step(design, "extend", "Extend main beam", beam="main_beam", plane="cross_beam.ref")
    _step(design, "cut", "Cut main beam", beam="main_beam", plane="cross_beam.ref", keep="rest")
    _step(design, "extend", "Extend cross beam", beam="cross_beam", plane="main_beam.opp")
    _step(design, "cut", "Cut cross beam", beam="cross_beam", plane="main_beam.opp", keep="rest")
    return design


def l_miter():
    design = _design("LMiterJoint", "Both beams are cut on the plane halfway between them: a miter.", "L", _L_BEAMS)
    _step(design, "halfway", "Miter plane", name="miter_plane", a="main_beam.axis", b="cross_beam.axis")
    _step(design, "extend", "Extend main beam", beam="main_beam", plane="@miter_plane")
    _step(design, "extend", "Extend cross beam", beam="cross_beam", plane="@miter_plane")
    _step(design, "cut", "Cut main beam", beam="main_beam", plane="@miter_plane", keep="rest")
    _step(design, "cut", "Cut cross beam", beam="cross_beam", plane="@miter_plane", keep="rest")
    return design


def x_half_lap():
    design = _design("XHalfLapJoint", "The beams cross, each with a lap half as deep as it is high, so they sit flush.", "X", _X_BEAMS)
    # In an X, each beam's reference side faces the other beam: the laps are cut from them
    _step(design, "lap", "Lap in main beam", beam="main_beam", side="ref", plane="cross_beam.back", width="cross_beam.side_width", depth="main_beam.side_depth / 2")
    _step(design, "lap", "Lap in cross beam", beam="cross_beam", side="ref", plane="main_beam.front", width="main_beam.side_width", depth="cross_beam.side_depth / 2")
    return design


def tenon_mortise():
    design = _design("TenonMortiseJoint", "A tenon at the end of main_beam, into a mortise in cross_beam.", "T", _T_BEAMS)
    _parameter(design, "tenon_length", "60", "How far the tenon goes into cross_beam")
    _step(design, "extend", "Extend main beam", beam="main_beam", plane="cross_beam.ref")
    _step(design, "cut", "Cut main beam", beam="main_beam", plane="cross_beam.ref", keep="rest")
    _step(
        design,
        "tenon",
        "Tenon and mortise",
        beam="main_beam",
        into="cross_beam",
        plane="cross_beam.ref",
        length="tenon_length",
        width="main_beam.side_width / 3",
        height="main_beam.side_depth * 2 / 3",
    )
    return design


def pegged_tenon():
    design = tenon_mortise()
    design.update(name="PeggedTenonJoint", description="A tenon into a mortise, held by a peg drilled across both beams.")
    _parameter(design, "peg_diameter", "16", "The peg's hole")
    _step(design, "point", "Peg point", name="peg_point", base="joint", distance="tenon_length / 2 - cross_beam.side_depth / 2", along="main_beam.axis")
    _step(
        design,
        "drilling",
        "Peg hole in cross beam",
        beam="cross_beam",
        through="@peg_point",
        along="cross_beam.front",
        length="max(main_beam.side_width, cross_beam.side_width) + 40",
        diameter="peg_diameter",
    )
    _step(
        design,
        "drilling",
        "Peg hole in main beam",
        beam="main_beam",
        through="@peg_point",
        along="cross_beam.front",
        length="max(main_beam.side_width, cross_beam.side_width) + 40",
        diameter="peg_diameter",
    )
    return design


#: key -> (label, what it is, the function making its design)
TEMPLATES = {
    "blank": ("Empty T joint", "Two beams in T, no steps", default_design),
    "t_butt": ("T butt", "main_beam cut flush with cross_beam's side", t_butt),
    "notched_t_butt": ("Notched T butt", "A T butt sitting in a lap, as deep as a parameter", notched_t_butt),
    "tenon_mortise": ("Tenon and mortise", "A tenon at main_beam's end, into cross_beam", tenon_mortise),
    "pegged_tenon": ("Pegged tenon", "A tenon and mortise, with a peg hole across", pegged_tenon),
    "l_butt": ("L butt", "Two ends meet: one butts, one runs through", l_butt),
    "l_miter": ("L miter", "Two ends meet, both cut on the halfway plane", l_miter),
    "x_half_lap": ("X half lap", "Two beams cross, each lapped half deep", x_half_lap),
}


def template(key: str) -> dict:
    """A new design from template `key` (of `TEMPLATES`)."""
    try:
        return TEMPLATES[key][2]()
    except KeyError:
        raise ValueError(f"No template {key!r}; there are {', '.join(TEMPLATES)}") from None
