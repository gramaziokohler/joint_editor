"""The result of a Run: per-beam geometry, ready for the viewport.

Per-beam liveness and attached errors are issue 03's addition; this is the
happy-path shape issue 01 needs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from compas.datastructures import Mesh


@dataclass(frozen=True)
class BeamResult:
    """One beam's final, tessellated geometry."""

    mesh: Mesh
    role: Optional[str]


@dataclass(frozen=True)
class RunResult:
    """Everything one Run produced, in Fixture beam order."""

    beams: tuple[BeamResult, ...]
