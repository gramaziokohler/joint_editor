"""Generated files: writing a design to one, and reading the design back from one."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from joint_editor.timeline.codegen import generate
from joint_editor.timeline.design import VERSION
from joint_editor.timeline.design import normalized


class NotADesignError(ValueError):
    """A file the designer can't open: it has no ``JOINT_DESIGN``, or a broken one."""


def read_design(source: str) -> dict:
    """The design in a generated file's text: its ``JOINT_DESIGN``.

    The file is not run: ``JOINT_DESIGN`` is read as a literal (``ast.literal_eval``), so
    opening a file can't run any of its code.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise NotADesignError(f"Not a Python file: {error.msg} (line {error.lineno})") from None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "JOINT_DESIGN" for t in node.targets):
            try:
                design = ast.literal_eval(node.value)
            except ValueError:
                raise NotADesignError("JOINT_DESIGN is not plain data") from None
            if not isinstance(design, dict) or "steps" not in design:
                raise NotADesignError("JOINT_DESIGN is not a joint's design")
            if design.get("version", VERSION) > VERSION:
                raise NotADesignError(f"Made by a newer Joint Editor (design version {design['version']})")
            return normalized(design)
    raise NotADesignError("Not made on the timeline: it has no JOINT_DESIGN")


def file_name(design: dict) -> str:
    """The file name for a design's joint: ``NotchedTButtJoint`` -> ``notched_t_butt_joint.py``."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", design["name"]).lower()
    return f"{name}.py"


def save(design: dict, path) -> Path:
    """Writes a design's joint to `path` (a file, or a folder for `file_name`); returns the file."""
    path = Path(path)
    if path.is_dir():
        path = path / file_name(design)
    path.write_text(generate(design).source, encoding="utf-8")
    return path


def load(path) -> dict:
    """The design in the generated file at `path`."""
    return read_design(Path(path).read_text(encoding="utf-8"))
