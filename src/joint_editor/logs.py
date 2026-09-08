"""Where the Python half of the live loop says what it is doing.

The bridge's stdout *is* the wire protocol (see `joint_editor.server`), so
every log line goes to stderr, which is the stream the extension reads and
folds into its own output channel and log file. That is the whole
arrangement: one file, both halves of a Run, in the order they happened. No
handler here writes to a file of its own - a second file would only be a
second thing to correlate by timestamp.

Two levels, one switch. `JOINT_EDITOR_LOG_LEVEL` (default `INFO`) sets what
*this package* says; everything else in the process - uvicorn, websockets,
whatever `compas_threejs` pulls in - is held at `WARNING`, so third-party
failures are never silently swallowed but third-party chatter never buries
a Run either. Set the level to `DEBUG` and that floor drops to `INFO` too,
because by then the viewer stack usually *is* the suspect.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import IO

DEFAULT_LEVEL = "INFO"

_configured = False


def configure(stream: IO[str] | None = None, level: str | None = None) -> None:
    """Install the one stderr handler this process logs through.

    Idempotent, and safe to call from a Worker subprocess: `spawn` gives that
    subprocess a fresh interpreter with no handler installed, so it calls
    this for itself rather than inheriting anything.
    """
    global _configured  # noqa: PLW0603 - one handler per process is the point
    if _configured:
        return

    resolved = (level or os.environ.get("JOINT_EDITOR_LOG_LEVEL") or DEFAULT_LEVEL).upper()
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
    )

    # The handler goes on the root logger rather than on `joint_editor`, so
    # that a library blowing up somewhere below us reaches the same stream
    # instead of vanishing into `logging.lastResort`. The two levels below
    # are what keep that from also meaning "every websocket frame".
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO if resolved == "DEBUG" else logging.WARNING)
    logging.getLogger("joint_editor").setLevel(resolved)

    _configured = True
