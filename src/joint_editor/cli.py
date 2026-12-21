"""The terminal entry point.

One Run, from a Joint Module path and optionally a Fixture path, with the result pushed
to a browser viewport - and the Starter that gives a first Run something to
run. No VS Code involved.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from joint_editor.fixture import Fixture
from joint_editor.fixture_file import only_timeline
from joint_editor.fixture_file import set_fixture
from joint_editor.loader import AmbiguousJointClassError
from joint_editor.loader import NoJointClassFoundError
from joint_editor.loader import select_joint_class
from joint_editor.loop import diagnostics_from_result
from joint_editor.params import joint_params
from joint_editor.run import run
from joint_editor.starter import DEFAULT_FIXTURE_SUFFIX
from joint_editor.starter import InvalidModuleNameError
from joint_editor.starter import StarterExistsError
from joint_editor.starter import fixture_path_for
from joint_editor.starter import scaffold
from joint_editor.starter import scaffold_timeline
from joint_editor.stock import choose_fixture
from joint_editor.timeline.templates import TEMPLATES
from joint_editor.viewport import DEFAULT_HOST
from joint_editor.viewport import DEFAULT_PORT
from joint_editor.viewport import Viewport

if TYPE_CHECKING:
    from collections.abc import Sequence

    from joint_editor.result import RunResult


def _prompt_for_joint_class(candidates: Sequence[str]) -> str:
    print("This module defines several Joint subclasses:")
    for i, name in enumerate(candidates, start=1):
        print(f"  {i}. {name}")
    while True:
        choice = input(f"Which one should this Fixture run? [1-{len(candidates)}]: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(candidates):
            return candidates[int(choice) - 1]
        print("Not a valid choice.")


def _run(args: argparse.Namespace) -> int:
    source = args.module.read_text()
    if args.fixture is not None and not only_timeline(args.fixture):
        fixture = Fixture.from_json(args.fixture)
    else:
        # The module's own Fixture if it has one, a Stock Fixture if not -
        # the same choice the extension's bridge makes (ADR-0015).
        choice = choose_fixture(source, args.fixture or fixture_path_for(args.module))
        if choice.fixture is None:
            print(f"error: {choice.problem}", file=sys.stderr)
            return 1
        print(f"running against {choice.label}", file=sys.stderr)
        fixture = choice.fixture

    try:
        result = run(source, fixture, filename=str(args.module))
    except AmbiguousJointClassError as exc:
        if args.fixture is None:
            print(f"error: {exc}. Give it a Fixture to store the choice in.", file=sys.stderr)
            return 1
        chosen = _prompt_for_joint_class(exc.candidates)
        fixture = fixture.with_joint_class(chosen)
        set_fixture(args.fixture, fixture)  # persists the choice across Runs
        result = run(source, fixture, filename=str(args.module))
    except NoJointClassFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    _report_result(result)

    viewport = Viewport.connect(host=args.host, port=args.port)
    viewport.push(result)
    if args.hide_ref_sides:
        viewport.hide_ref_sides()
    if args.hide_debug_marks:
        viewport.hide_debug_marks()
    viewport.show()
    return 0


def _report_result(result: RunResult) -> None:
    """Print a Run's failures to stderr.

    Goes through the same `diagnostics_from_result` the extension's bridge
    (issue 07) uses to build VS Code diagnostics - so the terminal and the
    editor always agree on what a Run means.
    """
    for diagnostic in diagnostics_from_result(result):
        print(f"{diagnostic.severity}: {diagnostic.message}", file=sys.stderr)


def _params(args: argparse.Namespace) -> int:
    source = args.module.read_text()
    fixture = Fixture(beams=()) if only_timeline(args.fixture) else Fixture.from_json(args.fixture)

    try:
        joint_class = select_joint_class(source, str(args.module), preferred_name=fixture.joint_class)
    except (AmbiguousJointClassError, NoJointClassFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for spec in joint_params(joint_class, fixture.role_bindings.keys()):
        status = "editable" if spec.editable else f"not editable, left at default ({spec.default!r})"
        print(f"{spec.name}: {status}")
    return 0


def _templates() -> int:
    """Print what `new --timeline` can start from, as JSON, for the extension's list."""
    rows = [{"key": key, "label": label, "detail": detail} for key, (label, detail, _) in TEMPLATES.items()]
    print(json.dumps(rows))
    return 0


def _new(args: argparse.Namespace) -> int:
    try:
        if args.timeline is not None:
            paths = scaffold_timeline(args.module, args.timeline, fixture_suffix=args.fixture_suffix)
        else:
            paths = scaffold(args.module, fixture_suffix=args.fixture_suffix)
    except (InvalidModuleNameError, StarterExistsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Paths only, one per line: the extension reads these back to know what
    # to open, so anything chattier belongs on stderr.
    print(*paths, sep="\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse `argv` and dispatch to a subcommand, returning its exit status.

    Parameters
    ----------
    argv
        Arguments to parse, defaulting to `sys.argv[1:]`.

    Returns
    -------
    The process exit status.
    """
    parser = argparse.ArgumentParser(prog="joint-editor")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run a Joint Module against a Fixture and show it.")
    run_parser.add_argument("module", type=Path, help="Path to the Joint Module (.py file).")
    run_parser.add_argument(
        "fixture",
        type=Path,
        nargs="?",
        help="Path to the Fixture (.json file). Defaults to the one beside the module, or a Stock Fixture.",
    )
    run_parser.add_argument("--host", default=DEFAULT_HOST)
    run_parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    run_parser.add_argument(
        "--hide-ref-sides", action="store_true", help="Don't draw reference-side frames."
    )
    run_parser.add_argument(
        "--hide-debug-marks", action="store_true", help="Don't draw the Joint Module's debug.show() marks."
    )

    params_parser = subparsers.add_parser(
        "params", help="Report the joint's constructor parameters and which are editable through the Fixture."
    )
    params_parser.add_argument("module", type=Path, help="Path to the Joint Module (.py file).")
    params_parser.add_argument("fixture", type=Path, help="Path to the Fixture (.json file).")

    new_parser = subparsers.add_parser(
        "new", help="Start a new Joint Module from the T-butt Starter, with its Fixture beside it."
    )
    new_parser.add_argument("module", type=Path, help="Path of the Joint Module to create (.py file).")
    new_parser.add_argument(
        "--fixture-suffix",
        default=DEFAULT_FIXTURE_SUFFIX,
        help=f"What replaces .py in the Fixture's filename (default {DEFAULT_FIXTURE_SUFFIX}).",
    )

    new_parser.add_argument(
        "--timeline",
        choices=list(TEMPLATES),
        help="Start from this template and edit it on the timeline, instead of from the Starter.",
    )
    subparsers.add_parser("templates", help="List the timeline's templates, as JSON.")

    args = parser.parse_args(argv)

    if args.command == "run":
        return _run(args)
    if args.command == "params":
        return _params(args)
    if args.command == "new":
        return _new(args)
    if args.command == "templates":
        return _templates()

    return 0


if __name__ == "__main__":
    sys.exit(main())
