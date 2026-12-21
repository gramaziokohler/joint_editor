"""The Fixture: the complete non-code input to a Run.

Beam centrelines and cross-sections, the Role Bindings, and the joint's
remaining constructor parameter values - declarative and serializable, never
Python (ADR-0011). A parameter that is COMPAS `Data` is held serialized; see
`joint_editor.params` for which parameters that is possible for. Also carries
the Fixture's stored class choice, for modules with several `Joint`
subclasses (ADR-0011, `joint_editor.loader`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any

from compas.data import DataDecoder
from compas.data import DataEncoder
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Vector

from joint_editor.schema import FIXTURE_SCHEMA_FILENAME
from joint_editor.schema import publish_fixture_schema

if TYPE_CHECKING:
    from compas_timber.elements import Beam


@dataclass(frozen=True)
class BeamSpec:
    """One beam's centerline and cross-section.

    `z_vector` orients the cross-section about the centerline, as
    `Beam.from_centerline` takes it: the direction the beam's height points
    in. `None` leaves it to compas_timber's default, which is only right for
    beams lying in a horizontal plane - a free-form design needs it stated.
    """

    centerline: Line
    width: float
    height: float
    z_vector: Vector | None = None

    @classmethod
    def from_dict(cls, data: dict) -> BeamSpec:
        """Rebuild a BeamSpec from its `to_dict` form."""
        start, end = data["centerline"]
        return cls(
            centerline=Line(Point(*start), Point(*end)),
            width=float(data["width"]),
            height=float(data["height"]),
            z_vector=Vector(*data["z_vector"]) if data.get("z_vector") is not None else None,
        )

    def to_dict(self) -> dict:
        """Represent this beam as plain JSON-serializable values."""
        data: dict = {
            "centerline": [list(self.centerline.start), list(self.centerline.end)],
            "width": self.width,
            "height": self.height,
        }
        if self.z_vector is not None:
            data["z_vector"] = list(self.z_vector)
        return data

    def to_beam(self) -> Beam:
        """A fresh `Beam` built from this spec."""
        from compas_timber.elements import Beam  # noqa: PLC0415 - only a Run needs it; the bridge stays light

        return Beam.from_centerline(self.centerline, width=self.width, height=self.height, z_vector=self.z_vector)


@dataclass(frozen=True)
class NamedFixture:
    """One of the Fixtures a joint is tried against (ADR-0019).

    `own` is whether it is in the module's Fixture file, and so the
    developer's to change; the others ship with the tool. `preset` is
    one of the wider set only trials use (ADR-0021), not one the strip shows.
    """

    name: str
    fixture: Fixture
    own: bool = False
    preset: bool = False

    @property
    def id(self) -> str:
        """What tells it apart from every other one offered: an own and a shipped one may share a name."""
        return f"{'own' if self.own else 'preset' if self.preset else 'stock'}:{self.name}"


@dataclass(frozen=True)
class Fixture:
    """The complete non-code input to a Run.

    `role_bindings` maps a joint's constructor parameter name (e.g. `main_beam`)
    to an index into `beams`; empty, they are guessed from the class a Run
    selects (`joint_editor.params.guess_role_bindings`). `params` holds the joint's remaining constructor
    parameter values. `joint_class` is the Fixture's stored choice of which
    `Joint` subclass to run, when its module defines several.
    """

    beams: tuple[BeamSpec, ...]
    role_bindings: dict[str, int] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    joint_class: str | None = None

    @classmethod
    def from_dict(cls, data: dict) -> Fixture:
        """Rebuild a Fixture from its `to_dict` form."""
        # A file may hold only named Fixtures (ADR-0019); the first is the one it stands for.
        beams = data["beams"] if "beams" in data else data["fixtures"][0]["beams"]
        return cls(
            beams=tuple(BeamSpec.from_dict(b) for b in beams),
            role_bindings=dict(data.get("role_bindings", {})),
            params=dict(data.get("params", {})),
            joint_class=data.get("joint_class"),
        )

    @classmethod
    def from_json(cls, path: str | Path) -> Fixture:
        """Read a Fixture from the JSON file at `path`."""
        # DataDecoder reconstructs any COMPAS `Data` values serialized in `params`;
        # plain JSON values pass through unchanged.
        return cls.from_dict(json.loads(Path(path).read_text(), cls=DataDecoder))

    def to_dict(self) -> dict:
        """Represent this Fixture as plain JSON-serializable values, without its `$schema`."""
        data: dict = {
            "beams": [beam.to_dict() for beam in self.beams],
            "role_bindings": dict(self.role_bindings),
            "params": dict(self.params),
        }
        if self.joint_class is not None:
            data["joint_class"] = self.joint_class
        return data

    def to_json(self, path: str | Path) -> None:
        """Write this Fixture to `path`.

        A freshly published JSON Schema goes alongside it, referenced via
        `$schema` for editor completion.
        """
        path = Path(path)
        publish_fixture_schema(path.parent)
        data = {"$schema": f"./{FIXTURE_SCHEMA_FILENAME}", **self.to_dict()}
        # DataEncoder serializes any COMPAS `Data` values in `params`; plain
        # JSON values pass through unchanged.
        path.write_text(json.dumps(data, cls=DataEncoder, indent=2) + "\n")

    def with_joint_class(self, name: str) -> Fixture:
        """A copy of this Fixture with its class choice stored, so it survives the session."""
        return replace(self, joint_class=name)
