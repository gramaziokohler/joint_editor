"""Reading a design back: from a Fixture file's data, or from a module written before it was kept there."""
from __future__ import annotations

import ast

from joint_editor.timeline.design import VERSION
from joint_editor.timeline.design import normalized


class NotADesignError(ValueError):
    """Not a joint's design, or one this version can't read."""


def as_design(data) -> dict:
    """`data` as a design, with what is missing filled in."""
    if not isinstance(data, dict) or "steps" not in data:
        raise NotADesignError("not a joint's design")
    if data.get("version", VERSION) > VERSION:
        raise NotADesignError(f"Made by a newer Joint Editor (design version {data['version']})")
    return normalized(data)


def read_design(source: str) -> dict:
    """The design at the end of a module from before ADR-0024: its ``JOINT_DESIGN``.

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
                return as_design(ast.literal_eval(node.value))
            except ValueError as error:
                raise NotADesignError(f"JOINT_DESIGN can't be read: {error}") from None
    raise NotADesignError("it has no JOINT_DESIGN")
