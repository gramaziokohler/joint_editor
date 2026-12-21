"""What the cursor is standing on, when the source alone cannot say what it holds.

`joint_editor.knobs` answers "which variable is the cursor on" and stops
where the answer stops being readable from the text: a `Knob` needs a
literal, because `ast.literal_eval` is the whole of how that module learns a
value. `face = self.cross_beam.ref_sides[facing_index]` holds the frame the
joint turns on and holds it only while the module is running.

A `Probe` is the other outcome of the same question (ADR-0014). It carries
no value - just the name the assignment binds and where it binds it - and a
Run supplies the rest by observing that name where it is bound.

Two pure functions, for the same reason everything in `knobs` is pure:

- `find_probe` - the source-side half, from (source, cursor line) to a
  `Probe`. Runs on every cursor move.
- `instrument` - the Run-side half, from (source, `Probe`) to the program to
  compile: the same module with one call to `OBSERVER` inserted after the
  assignment, borrowing that statement's own line number.

The insertion is into the tree rather than into the text, and the difference
matters twice. A trailing comment already owns the end of the line
(`depth = 12.0  # [0..40]` is a line knobs.py specifically expects), and a
statement spliced in as text shifts every line number after it - so the
Run's diagnostics would point one line off from the buffer that produced
them. Every original node keeps the position `ast` gave it here.

What is observed is the *bound name*, never the expression at the cursor.
Re-evaluating `self.cutting_plane` to see what it returns would run
`self.setback += 5` a second time (it is a property, in the starter module)
and draw a plane the Run never used. Reading a name the program itself just
bound cannot do that.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from joint_editor.knobs import assignments_at

# The name `instrument` calls, and the name `joint_editor.run` seeds into
# the module's globals before executing it. Dunder-ish and unlikely to
# collide, because it shares a namespace with the developer's own module.
OBSERVER = "__joint_editor_observe__"

# How many times one Probe is observed before a Run stops recording it. A
# probed line inside a per-beam loop is a short sequence and wants keeping;
# a probed line inside a mesh-building loop is tens of thousands of values,
# each of which would be pickled out of the Worker and drawn. Lives here
# rather than beside the Run that enforces it, so the Panel can name the
# same number without importing the geometry kernel.
PROBE_LIMIT = 32

# How much of a value's `repr` reaches the Panel. A mesh's runs to
# kilobytes, and the readout is one line.
REPR_LIMIT = 200


@dataclass(frozen=True)
class Probe:
    """A variable the Run is asked to observe, because the source cannot say what it holds.

    `name` is the assignment's target as it is written - `face`,
    `self.setback` - and `line` is the line that assignment *starts* on,
    which is what `instrument` matches against.

    Deliberately picklable and free of AST nodes: a Probe crosses the
    process boundary into the Worker with the source it applies to.
    """

    name: str
    line: int


def find_probe(source: str, line: int) -> Probe | None:
    """The Probe for the assignment the cursor is in, if it wants one.

    `line` is 1-based, like `find_knob`'s.

    Returns None for anything that is not a single dotted assignment - the
    same rule `assignments_at` implements - and for one whose value is a
    literal, since that is a `Knob` and a Knob is the better answer: it can
    be dragged, and it needs no Run to say what it holds.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None

    for assignment in assignments_at(tree, line):
        if _is_literal(assignment.value):
            # A Knob's variable. `find_knob` will claim it, or no control
            # claims its type yet - either way, observing it would put a
            # value in the Panel that is already visible in the source.
            continue
        return Probe(name=assignment.name, line=assignment.statement.lineno)
    return None


def instrument(source: str, probe: Probe) -> ast.Module:
    """The program to run: `source` with an observation of `probe` inserted.

    The inserted node is `OBSERVER("<name>", <name>)`, placed immediately
    after the assignment that binds the name, in whatever body that
    statement lives in - a function, a class, the module. It borrows the
    assignment's own line number, so nothing in the program moves.

    Returns the module unchanged when the Probe does not match anything in
    it, which is the ordinary state of a buffer edited since the cursor last
    moved rather than an error.

    Raises `SyntaxError` if `source` does not parse - the caller is already
    handling that outcome for the uninstrumented case.
    """
    tree = ast.parse(source)
    for parent in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(parent, field, None)
            if not isinstance(body, list):
                continue
            for index, statement in enumerate(body):
                if not _binds(statement, probe):
                    continue
                body.insert(index + 1, _observation(probe, statement))
                # Positions are copied from real nodes rather than
                # invented, but the inserted subtree still has nodes of its
                # own (the `Load` contexts, the constant) that carry none.
                return ast.fix_missing_locations(tree)
    return tree


def _is_literal(value: ast.expr) -> bool:
    """Whether `value` is something `find_knob` could read without running anything."""
    try:
        ast.literal_eval(value)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return False
    return True


def _binds(statement: ast.stmt, probe: Probe) -> bool:
    """Whether `statement` is the assignment `probe` names, at the line it names."""
    if statement.lineno != probe.line:
        return False
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, (ast.AnnAssign, ast.AugAssign)):
        targets = [statement.target]
    else:
        return False
    return len(targets) == 1 and _dotted(targets[0]) == probe.name


def _dotted(target: ast.expr) -> str | None:
    """`target` as the dotted name it is written as, or None if it is not one.

    The same shape `knobs._target_name` accepts, and for the same reason:
    a name is what can be read back, and a subscript's key is an expression
    with no stable identity.
    """
    parts = []
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if not isinstance(target, ast.Name):
        return None
    parts.append(target.id)
    return ".".join(reversed(parts))


def _observation(probe: Probe, statement: ast.stmt) -> ast.Expr:
    """`OBSERVER("<name>", <name>)` as a statement positioned on `statement`'s line.

    The name is re-read rather than the assignment's value being captured,
    which is what makes an attribute work: `self.setback += 5` binds through
    `__setattr__`, and the value the joint goes on to use is the one that
    comes back out.
    """
    call = ast.Expr(
        value=ast.Call(
            func=ast.Name(id=OBSERVER, ctx=ast.Load()),
            args=[ast.Constant(value=probe.name), _read(probe.name)],
            keywords=[],
        )
    )
    return ast.copy_location(call, statement)


def _read(name: str) -> ast.expr:
    """A load of the dotted `name`: `face`, `self.setback`, `self.cut.depth`."""
    head, *rest = name.split(".")
    node: ast.expr = ast.Name(id=head, ctx=ast.Load())
    for attribute in rest:
        node = ast.Attribute(value=node, attr=attribute, ctx=ast.Load())
    return node
