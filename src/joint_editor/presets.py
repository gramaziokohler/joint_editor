"""The wider set of Fixtures a joint's trials run on (ADR-0021).

The Stock Fixtures (ADR-0019) are the everyday situations, few enough to run
at every keystroke and to list under the view. Trials go further: the angles
near the limits, a slope together with an angle, a beam rolled about its own
axis, sections of other proportions. Those are the situations where a joint
that looks finished stops working.

They are not written out as JSON. Each is a line of `PRESETS` - an angle, a
slope, a roll, sections - applied to the topology's first Stock Fixture, the
square one, with the same turn the Fixture form uses (`joint_editor.situation`).
A new situation is one more line.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import replace
from typing import TYPE_CHECKING

from compas.geometry import Vector

from joint_editor.fixture import NamedFixture
from joint_editor.situation import arrange
from joint_editor.situation import situation

if TYPE_CHECKING:
    from joint_editor.fixture import BeamSpec
    from joint_editor.fixture import Fixture


@dataclass(frozen=True)
class Preset:
    """One situation, as changes to the square Stock Fixture.

    Attributes
    ----------
    name
        What the trials grid calls it.
    angle, slope
        Of the first beam to the second, in degrees, as the Fixture form says them.
    roll
        How far the first beam is turned about its own axis, in degrees.
    sections
        `(width, height)` of each beam, or `None` to keep the stock ones.
    """

    name: str
    angle: float = 90.0
    slope: float = 0.0
    roll: float = 0.0
    sections: tuple[tuple[float, float], tuple[float, float]] | None = None


PRESETS: tuple[Preset, ...] = (
    # Angles, out towards the limits.
    Preset("30°", angle=30),
    Preset("45°", angle=45),
    Preset("60°", angle=60),
    Preset("75°", angle=75),
    Preset("105°", angle=105),
    Preset("120°", angle=120),
    Preset("135°", angle=135),
    Preset("150°", angle=150),
    # Slopes, either way.
    Preset("Sloped 15°", slope=15),
    Preset("Sloped 30°", slope=30),
    Preset("Sloped 45°", slope=45),
    Preset("Sloped -30°", slope=-30),
    # Both at once: the ones a joint tried one way at a time never meets.
    Preset("60°, sloped 30°", angle=60, slope=30),
    Preset("45°, sloped 15°", angle=45, slope=15),
    Preset("120°, sloped 30°", angle=120, slope=30),
    # Rolled about its own axis: the faces a joint picks are no longer square to anything.
    Preset("Rolled 15°", roll=15),
    Preset("Rolled 45°", roll=45),
    # Sections, first beam then second, width x height in mm.
    Preset("Square sections", sections=((100, 100), (100, 100))),
    Preset("Thick on thin", sections=((100, 200), (60, 100))),
    Preset("Flat on edge", sections=((120, 60), (60, 120))),
    Preset("Deep second beam", sections=((60, 120), (60, 240))),
)


def _rolled(beam: BeamSpec, degrees: float) -> BeamSpec:
    """`beam` turned about its own centreline by `degrees`; its height direction goes with it."""
    axis = Vector(*beam.centerline.direction).unitized()
    z = Vector(*(beam.z_vector or Vector(0, 0, 1)))
    z = (z - axis * axis.dot(z)).unitized()
    turn = math.radians(degrees)
    # Rodrigues' rotation, with z already square to the axis.
    rolled = z * math.cos(turn) + axis.cross(z) * math.sin(turn)
    return replace(beam, z_vector=Vector(*[round(value, 6) for value in rolled]))


def build(preset: Preset, square: Fixture) -> Fixture:
    """`square`, the topology's first Stock Fixture, put in the situation `preset` describes."""
    beams = square.beams
    if (preset.angle, preset.slope) != (90.0, 0.0) or preset.roll:
        beams = arrange(beams, angle=preset.angle, slope=preset.slope)
    if preset.roll:
        beams = (_rolled(beams[0], preset.roll), *beams[1:])
    if preset.sections is not None:
        beams = (
            tuple(
                replace(beam, width=float(width), height=float(height))
                for beam, (width, height) in zip(beams, preset.sections, strict=False)
            )
            + beams[len(preset.sections) :]
        )
    return replace(square, beams=beams)


def _key(fixture: Fixture) -> tuple:
    """What makes two Fixtures the same situation: how the beams meet, their roll and their sections."""
    meeting = situation(fixture.beams)
    return (
        None if meeting is None else (meeting.angle, meeting.slope),
        tuple(
            (beam.width, beam.height, None if beam.z_vector is None else tuple(round(v, 3) for v in beam.z_vector))
            for beam in fixture.beams
        ),
    )


def preset_fixtures(stock: tuple[NamedFixture, ...]) -> tuple[NamedFixture, ...]:
    """The presets for a topology whose Stock Fixtures are `stock`, the square one first.

    One with the name of a Stock Fixture is left out: that situation is
    tried already. So is one that comes out as a situation already in the
    list - on an X, 75° and 105° are one crossing - and one the square
    Fixture cannot be put in.
    """
    if not stock or len(stock[0].fixture.beams) != 2:  # noqa: PLR2004 - a situation is two beams
        return ()
    taken = {named.name for named in stock}
    seen = {_key(named.fixture) for named in stock}
    found = []
    for preset in PRESETS:
        if preset.name in taken:
            continue
        try:
            fixture = build(preset, stock[0].fixture)
        except ValueError:
            continue
        if _key(fixture) in seen:
            continue
        seen.add(_key(fixture))
        found.append(NamedFixture(preset.name, fixture, preset=True))
    return tuple(found)
