"""The terminal entry point: one Run, from a Joint Module path and a Fixture
path, with the result pushed to a browser viewport. No VS Code involved."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .fixture import Fixture
from .run import run
from .viewport import DEFAULT_HOST, DEFAULT_PORT, Viewport


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="joint-editor")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run a Joint Module against a Fixture and show it.")
    run_parser.add_argument("module", type=Path, help="Path to the Joint Module (.py file).")
    run_parser.add_argument("fixture", type=Path, help="Path to the Fixture (.json file).")
    run_parser.add_argument("--host", default=DEFAULT_HOST)
    run_parser.add_argument("--port", type=int, default=DEFAULT_PORT)

    args = parser.parse_args(argv)

    if args.command == "run":
        source = args.module.read_text()
        fixture = Fixture.from_json(args.fixture)
        result = run(source, fixture, filename=str(args.module))

        viewport = Viewport.connect(host=args.host, port=args.port)
        viewport.push(result)
        viewport.show()

    return 0


if __name__ == "__main__":
    sys.exit(main())
