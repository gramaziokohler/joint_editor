"""Pure decision functions for the live loop (issue 07).

Given a Run result, decide what to tell the editor and whether that result
should reach the viewport at all. Kept pure and tested at the primary seam - no VS Code, no
socket, no subprocess - per the PRD's own testing decision: "the extension"
itself is unautomated and verified by hand, but "the transport is tested as
a pure function from a Run result to messages, with a recording fake."

Two concerns live here, deliberately factored apart:

- `diagnostics_from_result` - unconditional, every Run: a syntax error
  should reach the editor the instant it's typed.
- `decide_push` - the ghosting fuse (ADR-0004, PRD "Cadence"): Run cadence
  and ghosting cadence are separate, so a Run with live geometry always
  reaches the viewport, but a total-failure Run only does once failure has
  been *continuous* for `fuse_seconds` - a syntax error fixed in two seconds
  must never dim anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from joint_editor.result import BeamJoiningFailure
from joint_editor.result import GeometryFailure

if TYPE_CHECKING:
    from joint_editor.result import RunResult

# v1-scope.md: "ghosting on a 1 s fuse of continuous failure".
DEFAULT_FUSE_SECONDS = 1.0


@dataclass(frozen=True)
class Diagnostic:
    """One line to report back to the editor.

    A message, a severity, and - only when the failure class carries one -
    the source line it points at.
    """

    message: str
    severity: str  # "error" | "warning"
    line: int | None = None


def diagnostics_from_result(result: RunResult) -> tuple[Diagnostic, ...]:
    """Translate a RunResult into what the editor should show.

    Shared by the CLI's stderr report and the extension's VS Code
    diagnostics, so the two stay consistent by construction rather than by
    convention.
    """
    failure = result.load_failure
    if failure is not None:
        line = getattr(failure, "line", None)
        return (Diagnostic(message=failure.message, severity="error", line=line),)

    # A joint that failed, or a beam whose geometry raised, is an error, reported
    # once - on the line it came out of - rather than once per beam that shares it.
    failed: dict[tuple[str, int | None], list[str]] = {}
    warnings = []
    for beam in result.beams:
        label = beam.role or "beam"
        for error in beam.errors:
            if isinstance(error, (BeamJoiningFailure, GeometryFailure)):
                failed.setdefault((error.message, error.line), []).append(label)
            else:
                warnings.append(Diagnostic(message=f"{label}: {error.message}", severity="warning"))
    diagnostics = [
        Diagnostic(message=f"{', '.join(labels)}: {message}", severity="error", line=line)
        for (message, line), labels in failed.items()
    ]
    diagnostics.extend(warnings)

    # A `debug.show()` the viewport can't draw is a warning, not a Run
    # failure: the joint itself ran fine. Reported so the call is visibly
    # ignored rather than silently.
    diagnostics.extend(
        Diagnostic(message=mark_failure.message, severity="warning")
        for mark_failure in result.debug_mark_failures
    )

    return tuple(diagnostics)


@dataclass(frozen=True)
class FuseState:
    """How long a streak of total-failure Runs has been running.

    Opaque to callers beyond threading it through `decide_push` between
    Runs; a fresh session starts from `FuseState()`.
    """

    failing_since: float | None = None


def decide_push(
    state: FuseState, result: RunResult, now: float, fuse_seconds: float = DEFAULT_FUSE_SECONDS
) -> tuple[FuseState, bool]:
    """Advance the fuse by one Run and decide whether its result reaches the viewport.

    A Run with any geometry (a beam that is Live) always pushes and
    clears the fuse - liveness is reported honestly every Run regardless of
    the fuse (ADR-0004); the fuse only ever withholds the no-geometry case.
    A total-failure Run starts the fuse on the first failure of a streak and
    only pushes once `now` is at least `fuse_seconds` past that streak's
    start - so a single transient failure, or one fixed well within the
    fuse window, never reaches the viewport and therefore never ghosts it.
    """
    no_geometry = bool(result.beams) and not any(beam.live for beam in result.beams)
    if result.load_failure is None and not no_geometry:
        return FuseState(failing_since=None), True

    failing_since = state.failing_since if state.failing_since is not None else now
    new_state = FuseState(failing_since=failing_since)
    return new_state, (now - failing_since) >= fuse_seconds
