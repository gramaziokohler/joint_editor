"""compas_timber's geometry utilities, drawn.

A joint picks which side of a beam to cut, and which way is "towards the
joint", by asking `compas_timber.connections.utilities`. Those answers are
numbers keyed by ref-side index, which is exactly what is hard to picture.
This draws them on the beams instead, for every ordered pair of beams in the
Fixture, as labelled marks - one layer per utility, named in
`result.ANALYSES`, chosen in the Panel.

- `incidence` - `beam_ref_side_incidence(a, b)`: on each of b's sides, the
  angle between its normal and a's centerline. ▶ marks the smallest: the
  side facing a, which is the one a butt joint cuts against.
- `cross` - `beam_ref_side_incidence_cross(a, b)`: on each of a's sides, the
  angle between its normal and the cross product of the two centerlines.
- `towards` - `point_centerline_towards_joint(a, b)`: an arrow along a's
  centerline, pointing at the joint with b.

A pair the utility cannot answer for (parallel beams, say) is skipped rather
than failing the Run: the analysis is a way of looking, never part of it.
"""

from __future__ import annotations

import logging
import math
from itertools import permutations
from typing import TYPE_CHECKING

from compas.geometry import Line
from compas_timber.connections.utilities import beam_ref_side_incidence
from compas_timber.connections.utilities import beam_ref_side_incidence_cross
from compas_timber.connections.utilities import point_centerline_towards_joint

from joint_editor.result import DebugMark

if TYPE_CHECKING:
    from collections.abc import Sequence

    from compas.geometry import Point
    from compas.geometry import Vector
    from compas_timber.elements import Beam

logger = logging.getLogger(__name__)

# How far a label's point sits off the face it describes, so it reads in front
# of the beam (and of a ref-side patch) rather than inside it. Millimetres.
LIFT = 12.0
# How much of a beam's length the `towards` arrow spans.
ARROW_SHARE = 0.4
# How much of the arrow the labelled tail is: the label hangs off its middle.
TAIL_SHARE = 0.1


def analyse(beams: Sequence[Beam], names: Sequence[str]) -> dict[str, tuple[DebugMark, ...]]:
    """Every analysis for every ordered pair of `beams`, labelled with `names`."""
    layers: dict[str, list[DebugMark]] = {"incidence": [], "cross": [], "towards": []}
    for (i, a), (j, b) in permutations(enumerate(beams), 2):
        for name, marks in _pair(a, b, names[i], names[j]).items():
            layers[name] += marks
    return {name: tuple(marks) for name, marks in layers.items()}


def _pair(a: Beam, b: Beam, name_a: str, name_b: str) -> dict[str, list[DebugMark]]:
    """The three analyses for one ordered pair, or none for a pair the utilities cannot answer for."""
    try:
        return {
            "incidence": _incidence(b, beam_ref_side_incidence(a, b), name_a),
            "cross": _incidence(a, beam_ref_side_incidence_cross(a, b), f"{name_a} x {name_b}"),
            "towards": _towards(a, point_centerline_towards_joint(a, b), f"{name_a} → {name_b}"),
        }
    except Exception:
        logger.debug("analysis skipped %s/%s", name_a, name_b, exc_info=True)
        return {}


def _incidence(beam: Beam, angles: dict[int, float], source: str) -> list[DebugMark]:
    """One mark per side in `angles` (0-based side index -> radians), at that side's centre."""
    facing = min(angles, key=lambda side: angles[side])
    marks = []
    for side, angle in angles.items():
        prefix = "▶ " if side == facing else ""
        label = f"{prefix}side {side + 1}: {math.degrees(angle):.0f}° to {source}"
        marks.append(DebugMark(label=label, geometry=_side_centre(beam, side)))
    return marks


def _side_centre(beam: Beam, side: int) -> Point:
    surface = beam.side_as_surface(side)
    frame = surface.frame
    return frame.point + frame.xaxis * (surface.xsize / 2) + frame.yaxis * (surface.ysize / 2) + frame.zaxis * LIFT


def _towards(beam: Beam, vector: Vector, label: str) -> list[DebugMark]:
    """An arrow along `vector`, from the middle of `beam`, drawn on its top face rather than inside it.

    The shaft in two pieces: a short tail that carries the label, so it sits
    at the arrow's start (labels at mid-shaft crowd together where two arrows
    point into the same joint), then the rest. Then two unlabelled barbs.
    """
    up = beam.frame.zaxis * (beam.height / 2 + LIFT)
    direction = vector.unitized()
    start = beam.centerline.midpoint + up
    tip = start + direction * (beam.centerline.length * ARROW_SHARE)
    tail = start + direction * (beam.centerline.length * ARROW_SHARE * TAIL_SHARE)
    barb = beam.width / 2
    back = direction * -barb
    side = beam.frame.yaxis * barb
    return [
        DebugMark(label=label, geometry=Line(start, tail)),
        DebugMark(label="", geometry=Line(tail, tip)),
        DebugMark(label="", geometry=Line(tip, tip + back + side)),
        DebugMark(label="", geometry=Line(tip, tip + back - side)),
    ]
