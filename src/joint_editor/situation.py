"""How a Fixture's first two beams meet, as two angles - read from the beams, and set on them.

A Fixture stays plain centrelines (ADR-0011). The form the viewport shows for
one speaks in what a carpenter would say instead: the angle between the two
beams, and how steeply the first one leans. Neither is stored anywhere; both
are read back off the centrelines, so a Fixture typed by hand and one made
with the form are the same thing.

Both are measured from where the axes meet towards each beam's far end. The
second beam stays where it is and the first one turns.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import replace
from typing import TYPE_CHECKING

from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Vector
from compas.geometry import intersection_line_line

if TYPE_CHECKING:
    from joint_editor.fixture import BeamSpec

# Past this a leaning beam is nearly upright, and its angle to the other beam means nothing.
MAX_SLOPE = 80.0
MIN_ANGLE = 10.0

PARALLEL = 1e-6


@dataclass(frozen=True)
class Situation:
    """The angle between the first two beams and the first one's slope, in degrees."""

    angle: float
    slope: float


def _meeting_point(a: Line, b: Line) -> Point:
    """The middle of the two axes' closest points; the first beam's end if they are parallel."""
    p, q = intersection_line_line(a, b)
    if p is None or q is None:
        return Point(*a.end)
    return Point(*[(i + j) / 2.0 for i, j in zip(p, q, strict=True)])


def _away(line: Line, pivot: Point) -> Vector:
    """The direction from `pivot` to the farther of `line`'s ends."""
    far = line.start if pivot.distance_to_point(line.start) > pivot.distance_to_point(line.end) else line.end
    return (far - pivot).unitized()


def _base(b: Line, pivot: Point) -> tuple[Vector, Vector]:
    """The second beam's direction, and the direction a slope leans towards: up, square to that beam."""
    along = _away(b, pivot)
    for up in (Vector(0, 0, 1), Vector(1, 0, 0)):
        square = up - along * along.dot(up)
        if square.length > 0.1:  # noqa: PLR2004 - any clearly non-zero length will do
            return along, square.unitized()
    raise AssertionError  # a direction cannot be parallel to both


def situation(beams: tuple[BeamSpec, ...]) -> Situation | None:
    """How the first two beams meet, or `None` when there are no two beams at an angle to speak of."""
    if len(beams) < 2:  # noqa: PLR2004
        return None
    a, b = beams[0].centerline, beams[1].centerline
    pivot = _meeting_point(a, b)
    direction = _away(a, pivot)
    along, up = _base(b, pivot)
    flat = direction - up * direction.dot(up)
    if flat.length < PARALLEL or direction.cross(along).length < PARALLEL:
        return None
    return Situation(
        angle=round(math.degrees(flat.angle(along)), 1),
        slope=round(math.degrees(math.asin(max(-1.0, min(1.0, direction.dot(up))))), 1),
    )


def arrange(beams: tuple[BeamSpec, ...], *, angle: float, slope: float) -> tuple[BeamSpec, ...]:
    """`beams` with the first one turned about where the axes meet, so it has this angle and slope.

    Its length, its section and how far its ends are from the joint are kept.
    Its height is turned to point up again: a section rolled about its own
    axis does not survive being re-aimed.
    """
    if not MIN_ANGLE <= angle <= 180.0 - MIN_ANGLE:
        message = f"the angle has to be between {MIN_ANGLE:g}° and {180 - MIN_ANGLE:g}°"
        raise ValueError(message)
    if abs(slope) > MAX_SLOPE:
        message = f"the slope has to be between -{MAX_SLOPE:g}° and {MAX_SLOPE:g}°"
        raise ValueError(message)
    a, b = beams[0].centerline, beams[1].centerline
    pivot = _meeting_point(a, b)
    was = _away(a, pivot)
    along, up = _base(b, pivot)
    aside = up.cross(along)
    if aside.dot(was) < 0:
        aside = aside * -1.0  # it stays on its own side of the other beam

    turn, lean = math.radians(angle), math.radians(slope)
    flat = along * math.cos(turn) + aside * math.sin(turn)
    now = flat * math.cos(lean) + up * math.sin(lean)

    def moved(point: Point) -> Point:
        reach = (point - pivot).dot(was)
        return Point(*[round(value, 3) for value in pivot + now * reach])

    upright = up * math.cos(lean) - flat * math.sin(lean)
    turned = replace(
        beams[0],
        centerline=Line(moved(a.start), moved(a.end)),
        z_vector=Vector(*[round(value, 6) for value in upright]),
    )
    return (turned, *beams[1:])


def with_beams(beams: tuple[BeamSpec, ...], count: int) -> tuple[BeamSpec, ...]:
    """`beams`, made up to `count` with mirrors of the first one, meeting the joint from the other side."""
    if len(beams) >= count:
        return beams
    first = beams[0]
    pivot = _meeting_point(first.centerline, beams[:2][-1].centerline)
    start, end = (Point(*[2 * p - e for p, e in zip(pivot, point, strict=True)]) for point in first.centerline)
    mirrored = replace(first, centerline=Line(start, end))
    return (*beams, *[mirrored] * (count - len(beams)))
