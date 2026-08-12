"""The terminal entry point: one Run, from a Joint Module path and a Fixture
path, with the result pushed to a browser viewport. No VS Code involved."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .fixture import Fixture
from .loader import AmbiguousJointClass, NoJointClassFound, select_joint_class
from .params import joint_params
from .result import RunResult
from .run import run
from .viewport import DEFAULT_HOST, DEFAULT_PORT, Viewport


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
    fixture = Fixture.from_json(args.fixture)

    try:
        result = run(source, fixture, filename=str(args.module))
    except AmbiguousJointClass as exc:
        chosen = _prompt_for_joint_class(exc.candidates)
        fixture = fixture.with_joint_class(chosen)
        fixture.to_json(args.fixture)  # persists the choice across Runs
        result = run(source, fixture, filename=str(args.module))
    except NoJointClassFound as exc:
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
    """Prints a Run's failures to stderr. A stopgap: how these reach the
    editor as real diagnostics is issue 07's concern."""
    if result.load_failure is not None:
        print(f"error: {result.load_failure.message}", file=sys.stderr)
        return
    for beam in result.beams:
        for error in beam.errors:
            label = beam.role or "beam"
            print(f"warning: {label}: {error.message}", file=sys.stderr)


def _params(args: argparse.Namespace) -> int:
    source = args.module.read_text()
    fixture = Fixture.from_json(args.fixture)

    try:
        joint_class = select_joint_class(source, str(args.module), preferred_name=fixture.joint_class)
    except (AmbiguousJointClass, NoJointClassFound) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for spec in joint_params(joint_class, fixture.role_bindings.keys()):
        status = "editable" if spec.editable else f"not editable, left at default ({spec.default!r})"
        print(f"{spec.name}: {status}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="joint-editor")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run a Joint Module against a Fixture and show it.")
    run_parser.add_argument("module", type=Path, help="Path to the Joint Module (.py file).")
    run_parser.add_argument("fixture", type=Path, help="Path to the Fixture (.json file).")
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

    args = parser.parse_args(argv)

    if args.command == "run":
        return _run(args)
    if args.command == "params":
        return _params(args)

    return 0


if __name__ == "__main__":
    sys.exit(main())
