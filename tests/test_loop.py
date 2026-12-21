from __future__ import annotations

from joint_editor.loop import Diagnostic
from joint_editor.loop import FuseState
from joint_editor.loop import decide_push
from joint_editor.loop import diagnostics_from_result
from joint_editor.result import BeamJoiningFailure
from joint_editor.result import BeamResult
from joint_editor.result import FeatureFailure
from joint_editor.result import GeometryFailure
from joint_editor.result import LoadFailure
from joint_editor.result import RunResult
from joint_editor.result import SyntaxFailure
from joint_editor.result import WorkerDeath


def _live_result(*, beams=None) -> RunResult:
    return RunResult(beams=beams if beams is not None else (BeamResult(mesh=None, role="main_beam", live=True),))


# --- diagnostics_from_result ---


def test_clean_run_has_no_diagnostics():
    result = _live_result()

    assert diagnostics_from_result(result) == ()


def test_syntax_failure_becomes_one_error_diagnostic_carrying_its_line():
    result = RunResult(beams=(), load_failure=SyntaxFailure(message="invalid syntax", line=4))

    diagnostics = diagnostics_from_result(result)

    assert diagnostics == (Diagnostic(message="invalid syntax", severity="error", line=4),)


def test_load_failure_becomes_one_error_diagnostic_with_no_line():
    result = RunResult(beams=(), load_failure=LoadFailure(message="boom", traceback="..."))

    diagnostics = diagnostics_from_result(result)

    assert diagnostics == (Diagnostic(message="boom", severity="error", line=None),)


def test_worker_death_becomes_one_error_diagnostic_with_no_line():
    result = RunResult(beams=(), load_failure=WorkerDeath(message="Worker process died unexpectedly"))

    diagnostics = diagnostics_from_result(result)

    assert diagnostics == (Diagnostic(message="Worker process died unexpectedly", severity="error", line=None),)


def test_a_joining_failure_is_an_error_on_its_line_and_a_feature_failure_a_warning():
    result = _live_result(
        beams=(
            BeamResult(mesh=None, role="main_beam", live=True, errors=(BeamJoiningFailure(message="refused", line=7),)),
            BeamResult(mesh=None, role="cross_beam", live=True, errors=(FeatureFailure(message="boolean failed"),)),
        )
    )

    diagnostics = diagnostics_from_result(result)

    assert diagnostics == (
        Diagnostic(message="main_beam: refused", severity="error", line=7),
        Diagnostic(message="cross_beam: boolean failed", severity="warning"),
    )


def test_one_joining_failure_shared_by_several_beams_is_reported_once():
    failure = BeamJoiningFailure(message="refused", line=7)
    result = _live_result(
        beams=(
            BeamResult(mesh=None, role="post", live=True, errors=(failure,)),
            BeamResult(mesh=None, role="rafter", live=True, errors=(failure,)),
        )
    )

    assert diagnostics_from_result(result) == (Diagnostic(message="post, rafter: refused", severity="error", line=7),)


def test_a_geometry_failure_is_an_error_on_its_line():
    failure = GeometryFailure(message="AttributeError: boom", line=7)
    result = RunResult(beams=(BeamResult(mesh=None, role="main_beam", live=False, errors=(failure,)),))

    assert diagnostics_from_result(result) == (
        Diagnostic(message="main_beam: AttributeError: boom", severity="error", line=7),
    )


def test_beam_error_falls_back_to_generic_label_when_role_is_unbound():
    result = _live_result(beams=(BeamResult(mesh=None, role=None, live=True, errors=(FeatureFailure("oops"),)),))

    diagnostics = diagnostics_from_result(result)

    assert diagnostics == (Diagnostic(message="beam: oops", severity="warning"),)


def test_a_beam_can_carry_more_than_one_error():
    result = _live_result(
        beams=(
            BeamResult(
                mesh=None,
                role="main_beam",
                live=True,
                errors=(FeatureFailure("first cut failed"), FeatureFailure("second cut failed")),
            ),
        )
    )

    assert len(diagnostics_from_result(result)) == 2


# --- decide_push (the ghosting fuse) ---


def test_a_live_run_always_pushes_and_clears_the_fuse():
    state, push = decide_push(FuseState(failing_since=10.0), _live_result(), now=20.0, fuse_seconds=1.0)

    assert push is True
    assert state == FuseState(failing_since=None)


def test_the_first_failure_of_a_streak_does_not_push():
    result = RunResult(beams=(), load_failure=SyntaxFailure(message="bad", line=1))

    state, push = decide_push(FuseState(), result, now=100.0, fuse_seconds=1.0)

    assert push is False
    assert state == FuseState(failing_since=100.0)


def test_a_run_whose_every_beam_is_stale_waits_on_the_fuse_and_one_live_beam_does_not():
    live, stale = (BeamResult(mesh=None, role=None, live=value) for value in (True, False))

    _, push = decide_push(FuseState(), RunResult(beams=(stale, stale)), now=100.0, fuse_seconds=1.0)
    assert push is False

    _, push = decide_push(FuseState(), RunResult(beams=(live, stale)), now=100.0, fuse_seconds=1.0)
    assert push is True


def test_a_failure_fixed_well_within_the_fuse_window_never_pushed():
    """Simulates typing: a failing Run, then a fix, both inside the fuse window."""
    result = RunResult(beams=(), load_failure=SyntaxFailure(message="bad", line=1))
    state, push = decide_push(FuseState(), result, now=0.0, fuse_seconds=1.0)
    assert push is False

    state, push = decide_push(state, _live_result(), now=0.4, fuse_seconds=1.0)

    assert push is True  # the fix reaches the viewport
    assert state == FuseState(failing_since=None)


def test_failure_continuing_past_the_fuse_duration_pushes_and_therefore_ghosts():
    result = RunResult(beams=(), load_failure=SyntaxFailure(message="bad", line=1))
    state, push = decide_push(FuseState(), result, now=0.0, fuse_seconds=1.0)
    assert push is False

    state, push = decide_push(state, result, now=1.5, fuse_seconds=1.0)

    assert push is True
    assert state == FuseState(failing_since=0.0)  # streak start does not reset while still failing


def test_fuse_boundary_is_inclusive():
    result = RunResult(beams=(), load_failure=SyntaxFailure(message="bad", line=1))
    state, _ = decide_push(FuseState(), result, now=0.0, fuse_seconds=1.0)

    _, push = decide_push(state, result, now=1.0, fuse_seconds=1.0)

    assert push is True


def test_a_new_failure_streak_after_a_recovery_starts_its_own_timer():
    failing = RunResult(beams=(), load_failure=SyntaxFailure(message="bad", line=1))
    state, _ = decide_push(FuseState(), failing, now=0.0, fuse_seconds=1.0)
    state, push = decide_push(state, _live_result(), now=0.5, fuse_seconds=1.0)
    assert push is True

    state, push = decide_push(state, failing, now=10.0, fuse_seconds=1.0)

    assert push is False
    assert state == FuseState(failing_since=10.0)
