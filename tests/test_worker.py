from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from joint_editor.loader import AmbiguousJointClassError
from joint_editor.result import WorkerDeath
from joint_editor.run import run
from joint_editor.worker import Worker
from tests.conftest import AMBIGUOUS_BUTT_JOINT_SOURCE
from tests.conftest import CRASH_SOURCE
from tests.conftest import HANG_SOURCE
from tests.conftest import T_BUTT_JOINT_SOURCE
from tests.conftest import t_fixture

if TYPE_CHECKING:
    from compas.datastructures import Mesh


def _mesh_signature(mesh: Mesh):
    return sorted(tuple(round(c, 9) for c in xyz) for xyz in mesh.vertices_attributes("xyz"))


def test_the_worker_produces_the_same_result_as_the_primary_seam():
    expected = run(T_BUTT_JOINT_SOURCE, t_fixture())

    with Worker() as worker:
        result = worker.run(T_BUTT_JOINT_SOURCE, t_fixture())

    expected_main = next(b for b in expected.beams if b.role == "main_beam")
    actual_main = next(b for b in result.beams if b.role == "main_beam")
    assert _mesh_signature(actual_main.mesh) == _mesh_signature(expected_main.mesh)
    assert [rs.index for rs in actual_main.ref_sides] == [1, 2, 3, 4, 5, 6]


def test_the_worker_propagates_class_selection_outcomes_like_the_primary_seam():
    with Worker() as worker, pytest.raises(AmbiguousJointClassError) as excinfo:
        worker.run(AMBIGUOUS_BUTT_JOINT_SOURCE, t_fixture())

    assert set(excinfo.value.candidates) == {"First", "Second"}


def test_a_second_run_does_not_repay_the_geometry_kernel_import_cost():
    with Worker() as worker:
        start = time.monotonic()
        worker.run(T_BUTT_JOINT_SOURCE, t_fixture())
        first_duration = time.monotonic() - start

        start = time.monotonic()
        worker.run(T_BUTT_JOINT_SOURCE, t_fixture())
        second_duration = time.monotonic() - start

    assert second_duration < first_duration / 2


def test_the_worker_holds_no_state_between_runs():
    fixture = t_fixture()
    other_source = """
from compas_timber.connections import LButtJoint


class MyLButtJoint(LButtJoint):
    pass
"""
    with Worker() as worker:
        baseline = worker.run(T_BUTT_JOINT_SOURCE, fixture)
        worker.run(other_source, fixture)  # an unrelated Run in between
        after = worker.run(T_BUTT_JOINT_SOURCE, fixture)

    assert [_mesh_signature(b.mesh) for b in baseline.beams] == [_mesh_signature(b.mesh) for b in after.beams]


def test_starting_up_does_not_count_against_the_leash():
    # A leash shorter than an interpreter takes to start: if starting counted,
    # every fresh Worker would be killed before its first Run - and so would
    # every replacement, for good. The warm-up is what keeps the first Run's
    # own share of it short too.
    with Worker(timeout=0.3) as worker:
        result = worker.run(T_BUTT_JOINT_SOURCE, t_fixture())

    assert result.load_failure is None
    assert all(beam.live for beam in result.beams)


def test_a_hang_is_cut_short_and_reported_as_worker_death():
    with Worker() as worker:
        worker.run(T_BUTT_JOINT_SOURCE, t_fixture())  # pay the import cost before timing the hang

        result = worker.run(HANG_SOURCE, t_fixture(), timeout=0.5)

    assert isinstance(result.load_failure, WorkerDeath)
    assert len(result.beams) == 2
    assert all(b.mesh is None and b.live is False for b in result.beams)


def test_a_crash_is_survived_and_reported_as_worker_death():
    with Worker() as worker:
        result = worker.run(CRASH_SOURCE, t_fixture())

    assert isinstance(result.load_failure, WorkerDeath)
    assert len(result.beams) == 2
    assert all(b.mesh is None and b.live is False for b in result.beams)


def test_the_run_after_a_crash_produces_the_correct_result_with_no_intervention():
    with Worker() as worker:
        worker.run(CRASH_SOURCE, t_fixture())

        result = worker.run(T_BUTT_JOINT_SOURCE, t_fixture())

    assert result.load_failure is None
    main = next(b for b in result.beams if b.role == "main_beam")
    assert main.live is True
    assert main.mesh is not None


def test_the_run_after_a_timeout_produces_the_correct_result_with_no_intervention():
    with Worker() as worker:
        worker.run(T_BUTT_JOINT_SOURCE, t_fixture())  # pay the import cost before timing the hang
        worker.run(HANG_SOURCE, t_fixture(), timeout=0.5)

        result = worker.run(T_BUTT_JOINT_SOURCE, t_fixture())

    assert result.load_failure is None
    main = next(b for b in result.beams if b.role == "main_beam")
    assert main.live is True
    assert main.mesh is not None


# The parent's whole job is to own a warm Worker and then die without any
# chance to clean up. It prints the Worker's pid only once the Worker has
# finished a Run, so the kernel import is behind it and - in the hung case -
# the next request is what it is busy with when the parent goes.
_DOOMED_PARENT = """
import sys, time
from joint_editor.worker import Worker
from tests.conftest import HANG_SOURCE, T_BUTT_JOINT_SOURCE, t_fixture

worker = Worker(timeout=600)
worker.run(T_BUTT_JOINT_SOURCE, t_fixture())
print(worker._process.pid, flush=True)
if sys.argv[1] == "hung":
    worker.run(HANG_SOURCE, t_fixture())
time.sleep(600)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL is how a parent dies without cleaning up")
@pytest.mark.parametrize("state", ["idle", "hung"])
def test_a_worker_does_not_outlive_a_parent_that_was_killed(state):
    """A bridge killed outright cannot close its Worker, and nothing else will.

    Idle, the Worker waits forever on a queue it holds both ends of, so it
    never sees EOF; hung, it spins a core at 100% until someone notices.
    """
    repo = Path(__file__).resolve().parent.parent
    parent = subprocess.Popen(  # noqa: S603 - our own interpreter running our own script
        [sys.executable, "-c", _DOOMED_PARENT, state], cwd=repo, stdout=subprocess.PIPE, text=True
    )
    try:
        assert parent.stdout is not None
        worker_pid = int(parent.stdout.readline())
        time.sleep(0.5)  # let the hang get going
    finally:
        parent.send_signal(signal.SIGKILL)
        parent.wait()

    deadline = time.monotonic() + 10
    while _alive(worker_pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if _alive(worker_pid):
        os.kill(worker_pid, signal.SIGKILL)
        pytest.fail(f"worker {worker_pid} outlived its parent")


def test_the_worker_evaluates_an_agents_expression_across_the_process_boundary():
    with Worker() as worker:
        evaluation = worker.evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "self.main_beam.centerline")

    assert evaluation.ok
    assert evaluation.geometry is not None


def test_an_evaluate_that_crashes_the_worker_is_a_failed_evaluation():
    with Worker() as worker:
        evaluation = worker.evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "__import__('os').abort()")
        assert not evaluation.ok
        assert "died" in evaluation.text
        # And the next call gets a fresh subprocess.
        assert worker.evaluate(T_BUTT_JOINT_SOURCE, t_fixture(), "1 + 1").text == "2"
