"""What a module says about itself without being run (ADR-0015).

Two questions have to be answered before anything Runs: whether a `.py`
file is a Joint Module at all, and - when it has no Fixture of its own -
which topology its Stock Fixture should have. Both are answered here from
the source alone, for two reasons:

- **Cost.** The extension asks about every Python file the developer opens.
  Answering by import would pay for `compas_timber` and the geometry kernel
  on each of them, and by Run would need a Worker. This module imports
  nothing beyond the standard library, which is also what lets it run in an
  interpreter that has neither installed.
- **Broken code.** A module mid-edit often does not import, and is no less
  a Joint Module for it. Parsing is the most a broken module can still
  answer, and where it does not even parse, a looser read of its `class`
  lines still recognises one.

The rule is ADR-0011's candidate rule read statically: a class counts when
one of its bases is named like a joint (`Joint`, `TButtJoint`,
`compas_timber.connections.Joint`) or is itself a candidate defined earlier
in the same module. It cannot tell `Joint` from an unrelated class that
happens to be called `Joint`; a Run can, and says so.

Runnable as `python -m joint_editor.outline`, reading a module's source on
stdin and writing one JSON object to stdout - the extension's way in.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass

# How compas_timber declares a joint's topology, on the class itself.
TOPOLOGY_ATTRIBUTE = "SUPPORTED_TOPOLOGY"

# A `class` line as a regex can see it, for a module that does not parse.
_CLASS_LINE = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)", re.MULTILINE)


@dataclass(frozen=True)
class ClassOutline:
    """One candidate `Joint` subclass, as its source declares it.

    Attributes
    ----------
    name
        The class name.
    bases
        The base class names, each as written but without any module path.
    topology
        The `JointTopology` member its `SUPPORTED_TOPOLOGY` names (e.g.
        `"TOPO_T"`) - its own, or inherited from a candidate earlier in the
        module. `None` where the source does not say, which includes a class
        inheriting it from an imported base.
    """

    name: str
    bases: tuple[str, ...]
    topology: str | None = None


def _base_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _declared_topology(body: list[ast.stmt]) -> str | None:
    for statement in body:
        if isinstance(statement, ast.Assign):
            targets, value = statement.targets, statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets, value = [statement.target], statement.value
        else:
            continue
        if not any(isinstance(t, ast.Name) and t.id == TOPOLOGY_ATTRIBUTE for t in targets):
            continue
        name = _base_name(value)
        if name is not None and name.startswith("TOPO_"):
            return name
    return None


def _looks_like_a_joint(base: str, candidates: dict[str, ClassOutline]) -> bool:
    return base.endswith("Joint") or base in candidates


def outline(source: str) -> tuple[ClassOutline, ...]:
    """The candidate `Joint` subclasses `source` defines, in definition order.

    Parameters
    ----------
    source
        The module's text, which need not import or even parse.

    Returns
    -------
    One `ClassOutline` per candidate. A module that does not parse yields
    its candidates with no topology, since only a parse can find one.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return _outline_unparsed(source)

    candidates: dict[str, ClassOutline] = {}
    # Top level only: a class defined inside a function is not one the
    # loader can find either.
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        bases = tuple(name for name in (_base_name(base) for base in node.bases) if name is not None)
        if not any(_looks_like_a_joint(base, candidates) for base in bases):
            continue
        topology = _declared_topology(node.body)
        if topology is None:
            inherited = (candidates[base].topology for base in bases if base in candidates)
            topology = next((t for t in inherited if t is not None), None)
        candidates[node.name] = ClassOutline(node.name, bases, topology)
    return tuple(candidates.values())


def _outline_unparsed(source: str) -> tuple[ClassOutline, ...]:
    candidates: dict[str, ClassOutline] = {}
    for match in _CLASS_LINE.finditer(source):
        bases = tuple(part.strip().rsplit(".", 1)[-1] for part in match.group(2).split(",") if part.strip())
        if any(_looks_like_a_joint(base, candidates) for base in bases):
            candidates[match.group(1)] = ClassOutline(match.group(1), bases)
    return tuple(candidates.values())


def is_joint_module(source: str) -> bool:
    """Whether `source` defines a `Joint` subclass, as far as its source can say."""
    return bool(outline(source))


def main() -> int:
    """Read a module from stdin and say whether it is a Joint Module, as one JSON line.

    Returns
    -------
    The process exit status.
    """
    classes = outline(sys.stdin.read())
    json.dump(
        {
            "joint_module": bool(classes),
            "classes": [{"name": c.name, "topology": c.topology} for c in classes],
        },
        sys.stdout,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
