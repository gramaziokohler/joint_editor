"""The Fixture: the non-code input to a Run.

This is the minimal slice issue 01 needs — two beams, Role Bindings, and joint
parameters. The full schema (COMPAS `Data` parameters, editability reporting,
a published JSON schema) is issue 02.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Union

from compas.geometry import Line, Point


@dataclass(frozen=True)
class BeamSpec:
    """One beam's centerline and cross-section."""

    centerline: Line
    width: float
    height: float

    @classmethod
    def from_dict(cls, data: dict) -> "BeamSpec":
        start, end = data["centerline"]
        return cls(
            centerline=Line(Point(*start), Point(*end)),
            width=float(data["width"]),
            height=float(data["height"]),
        )


@dataclass(frozen=True)
class Fixture:
    """The complete non-code input to a Run.

    `role_bindings` maps a joint's constructor parameter name (e.g. `main_beam`)
    to an index into `beams`. `params` holds the joint's remaining constructor
    parameter values.
    """

    beams: tuple[BeamSpec, ...]
    role_bindings: dict[str, int]
    params: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "Fixture":
        return cls(
            beams=tuple(BeamSpec.from_dict(b) for b in data["beams"]),
            role_bindings=dict(data["role_bindings"]),
            params=dict(data.get("params", {})),
        )

    @classmethod
    def from_json(cls, path: Union[str, Path]) -> "Fixture":
        return cls.from_dict(json.loads(Path(path).read_text()))
