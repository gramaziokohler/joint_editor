"""The secondary test seam (issue 06).

The same `(source, Fixture) -> RunResult` contract as `joint_editor.run.run`,
crossing a real OS process boundary.

ADR-0002's central claim - that Runs are pure enough for killing the process
running one to always be safe - is untestable in-process. This module makes
the Worker an actual subprocess so that claim can be exercised for real:
a hang, a segfault, a respawn.

Three behaviours (PRD "Surviving the developer"):

- **Leash.** `Worker.run()` waits at most `timeout` seconds (generous
  against the ~25 ms observed worst-case warm Run) for a response before
  deciding the Run has hung, killing the subprocess itself.
- **Crash recovery.** Whether the subprocess died on its own (a segfault -
  routine here, since writing new cutting geometry is exactly how
  degenerate boolean input gets produced, per ADR-0002) or was killed for
  exceeding the leash, `Worker.run()` reports it as a `WorkerDeath` Stale
  result rather than raising or hanging, and quietly drops the dead
  subprocess so the *next* `.run()` call starts a fresh one - no caller
  intervention needed.
- **Warm imports.** The subprocess pays the geometry kernel's ~1.3 s import
  once, at its own startup (deferred inside `_worker_main`, never at this
  module's import time) - not once per Run, and never in the calling
  process at all. It says when that is done, and the leash only starts
  then: starting an interpreter is not the Run's time to spend, and a leash
  that counted it would kill every cold Worker on a slow enough machine -
  and so every replacement for one, for good.

The Worker holds no state between Runs, same as the primary seam: each
request is independently `(source, Fixture)` in, `RunResult` out. That is
what makes killing it, at any point, always safe.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import queue
import threading
import time
from typing import TYPE_CHECKING
from typing import Any

from joint_editor import logs
from joint_editor.result import BeamResult
from joint_editor.result import RunResult
from joint_editor.result import WorkerDeath

if TYPE_CHECKING:
    from joint_editor.fixture import Fixture
    from joint_editor.probes import Probe

logger = logging.getLogger(__name__)

# Generous against the ~25 ms observed worst-case warm Run (PRD), and against
# the ~1.3 s geometry-kernel import a cold subprocess also has to pay on its
# very first Run.
DEFAULT_TIMEOUT = 10.0

# How long a fresh subprocess may take to start and pay its imports, before
# it counts as dead. Generous: a first start in a new environment also
# compiles every module it imports.
STARTUP_TIMEOUT = 120.0


def _worker_main(request_queue: Any, response_queue: Any) -> None:
    """The subprocess's whole life: take Runs off a queue and put results back.

    The geometry-kernel import happens on the first loop iteration below -
    deferred rather than at module level - so it is paid once per subprocess
    lifetime, never in the parent.
    """
    # A `spawn`ed subprocess is a fresh interpreter: it inherits no handler
    # from the parent and has to install its own, or anything it logs -
    # including the traceback behind a Run that never came back - is dropped.
    # Its stderr is the parent's, so the lines land in the same place.
    logs.configure()
    _exit_with_parent()
    from joint_editor import run as run_module  # noqa: PLC0415 - the deferred kernel import

    _warm_up(run_module)
    response_queue.put(("ready", None))
    while True:
        message = request_queue.get()
        if message is None:
            return
        source, fixture, filename, probe = message
        try:
            result = run_module.run(source, fixture, filename=filename, probe=probe)
        except Exception as exc:  # noqa: BLE001 - forwarded verbatim, as the primary seam does
            response_queue.put(("raise", exc))
            continue
        response_queue.put(("result", result))


# What the Worker runs once before saying it is ready. The geometry kernel
# initialises itself on first use - a cut, a boolean, a mesh - and that costs
# more than a warm Run by an order of magnitude, so it is paid here rather
# than by the developer's first Run, against its leash.
_WARM_UP_SOURCE = """
from compas_timber.connections import TButtJoint


class WarmUp(TButtJoint):
    pass
"""


def _warm_up(run_module: Any) -> None:
    from joint_editor.stock import stock_fixture  # noqa: PLC0415 - only the subprocess needs it

    fixture = stock_fixture("TOPO_T")
    try:
        if fixture is not None:
            run_module.run(_WARM_UP_SOURCE, fixture, filename="<warm-up>")
    except Exception:
        # Only ever an optimisation: a Worker that could not warm up is still
        # a Worker, and its first Run will say what is wrong.
        logger.exception("worker warm-up failed")


def _exit_with_parent() -> None:
    """End this subprocess as soon as the process that owns it is gone.

    A parent that exits normally takes a `daemon` Worker with it, but one
    killed outright - a force-quit editor, a SIGKILL - gets no say, and
    nothing else ever closes the Worker. Idle, it would wait forever on a
    request queue it holds both ends of, so it never sees EOF; mid-hang, it
    would spin a core at 100% indefinitely.

    Waits on the parent's sentinel rather than polling `getppid()`, which
    also holds on Windows, where an orphan is not re-parented. A pure-Python
    hang still yields the GIL often enough for this thread to run; a hang
    inside the geometry kernel's own C code may not, and is the one case
    this cannot reach.
    """
    parent = mp.parent_process()
    if parent is None:
        return

    def watch() -> None:
        parent.join()
        os._exit(1)

    threading.Thread(target=watch, name="exit-with-parent", daemon=True).start()


def _roles_by_index(fixture: Fixture) -> dict[int, list[str]]:
    roles: dict[int, list[str]] = {}
    for role, index in fixture.role_bindings.items():
        roles.setdefault(index, []).append(role)
    return roles


def _worker_death_result(fixture: Fixture, message: str) -> RunResult:
    """A Stale result for a Run the Worker never returned.

    Unlike `run._stale_result`, deliberately skips `ref_sides`: building them
    means importing `compas_timber` here, in the *parent* process - exactly
    the cost this module exists to keep out of the caller.
    """
    roles_by_index = _roles_by_index(fixture)
    beams = tuple(
        BeamResult(mesh=None, role=", ".join(sorted(roles_by_index.get(i, []))) or None, live=False)
        for i in range(len(fixture.beams))
    )
    return RunResult(beams=beams, load_failure=WorkerDeath(message=message))


class Worker:
    """A warm subprocess exposing the same Run contract, able to survive its own death.

    The contract is `joint_editor.run.run`'s. Usable as a context manager to
    release the subprocess deterministically:

        with Worker() as worker:
            result = worker.run(source, fixture)
    """

    def __init__(self, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._timeout = timeout
        # OCC's C++ state is not fork-safe; spawning fresh (rather than
        # forking the parent) is what makes the crash-recovery story here
        # trustworthy rather than just usually-working.
        self._context = mp.get_context("spawn")
        self._process: Any | None = None
        self._request_queue: Any | None = None
        self._response_queue: Any | None = None
        # Whether the current subprocess has said its imports are done.
        self._ready = False

    # `Self` would be the annotation PYI034 wants, but it is 3.11+ and this
    # project still supports 3.10. Nothing subclasses `Worker`.
    def __enter__(self) -> Worker:  # noqa: PYI034
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    def start(self) -> None:
        """Start the subprocess now, so the first Run finds it warm.

        Returns at once; the imports carry on in the background.
        """
        self._ensure_started()

    def _ensure_started(self) -> None:
        if self._process is not None and self._process.is_alive():
            return
        self._ready = False
        self._request_queue = self._context.Queue()
        self._response_queue = self._context.Queue()
        self._process = self._context.Process(
            target=_worker_main,
            args=(self._request_queue, self._response_queue),
            daemon=True,
        )
        self._process.start()
        logger.debug("worker subprocess started (pid %s)", self._process.pid)

    def _kill(self) -> None:
        if self._process is not None and self._process.is_alive():
            logger.debug("killing worker subprocess (pid %s)", self._process.pid)
            self._process.kill()
            self._process.join()
        self._process = None
        self._request_queue = None
        self._response_queue = None
        self._ready = False

    def _replace(self) -> None:
        """Kill the subprocess and start its successor straight away.

        So the successor's imports overlap the developer's next keystrokes
        rather than landing on the next Run.
        """
        self._kill()
        self._ensure_started()

    def _await_ready(self, fixture: Fixture) -> RunResult | None:
        """Wait for the subprocess to finish its imports; a death result if it never does."""
        assert self._response_queue is not None  # noqa: S101 - `_ensure_started` set it
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while not self._ready:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning("Worker did not finish starting within %.0f s; killing it", STARTUP_TIMEOUT)
                self._kill()
                return _worker_death_result(fixture, "Worker did not finish starting; killed")
            try:
                kind, _ = self._response_queue.get(timeout=min(0.05, remaining))
            except queue.Empty:
                if self._process is None or not self._process.is_alive():
                    exitcode = getattr(self._process, "exitcode", None)
                    logger.warning("Worker process died while starting (exitcode %s)", exitcode)
                    self._kill()
                    return _worker_death_result(fixture, "Worker process died while starting")
                continue
            # Nothing else can arrive before it: no request has been sent.
            assert kind == "ready"  # noqa: S101
            self._ready = True
        return None

    def run(
        self,
        source: str,
        fixture: Fixture,
        *,
        filename: str = "<joint_module>",
        probe: Probe | None = None,
        timeout: float | None = None,
    ) -> RunResult:
        """Same contract as `joint_editor.run.run`, plus one outcome it cannot produce.

        That outcome is a `WorkerDeath` Stale result, when the subprocess is
        killed for hanging past `timeout` (defaulting to the Worker's own) or
        dies on its own (a crash). Either way, the *next* call to `.run()`
        starts a fresh subprocess automatically.

        Parameters
        ----------
        source
            The Joint Module's text.
        fixture
            The Fixture to run it against.
        filename
            The name the module is compiled under, and what tracebacks report.
        probe
            The variable the cursor is on, for this Run to observe
            (ADR-0014). A plain name and a line number, so it crosses the
            process boundary with the source it applies to.
        timeout
            Wall-clock leash for this Run, defaulting to the Worker's own.

        Returns
        -------
        The Run's result, or a `WorkerDeath` Stale result if it never came back.
        """
        self._ensure_started()
        not_started = self._await_ready(fixture)
        if not_started is not None:
            return not_started
        # `_ensure_started` sets both or raises; narrowing for the type checker.
        assert self._request_queue is not None  # noqa: S101
        assert self._response_queue is not None  # noqa: S101
        self._request_queue.put((source, fixture, filename, probe))

        deadline = time.monotonic() + (self._timeout if timeout is None else timeout)
        poll_interval = 0.05
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning("Run exceeded its wall-clock leash; killing the Worker")
                self._replace()
                return _worker_death_result(fixture, "Run exceeded its wall-clock leash; Worker killed")
            try:
                kind, payload = self._response_queue.get(timeout=min(poll_interval, remaining))
            except queue.Empty:
                if self._process is None or not self._process.is_alive():
                    exitcode = getattr(self._process, "exitcode", None)
                    logger.warning("Worker process died unexpectedly (exitcode %s)", exitcode)
                    self._replace()
                    return _worker_death_result(fixture, "Worker process died unexpectedly")
                continue

            if kind == "raise":
                raise payload
            assert kind == "result"  # noqa: S101 - the only other kind `_worker_main` sends
            return payload

    def close(self) -> None:
        """Shut the subprocess down.

        Not required between Runs - only for releasing it cleanly, e.g. at
        the end of a test or a CLI session.
        """
        if self._process is not None and self._process.is_alive() and self._request_queue is not None:
            self._request_queue.put(None)
            self._process.join(timeout=1.0)
        self._kill()
