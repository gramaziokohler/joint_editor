"""Trials: the joint run on every Fixture, at each parameter's low and high (ADR-0025).

The strip under the view says whether the joint runs on each everyday Fixture
as it is now. Trials ask the wider question, on request: does it still run
when a parameter goes to the ends of its range, and on the presets
(`joint_editor.presets`) as well?

A trial is one Fixture and one column. The first column is the joint as it
is; each other one moves one parameter, the rest staying where they are.
One at a time rather than every combination: a column says which parameter
it was, and the count stays the Fixtures times one plus two per parameter.

Planned here, run by the bridge, in a Worker of its own (`joint_editor.server`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: The column with every parameter where it is.
AS_IS = "as is"

# How far a parameter with no range of its own is moved, either way: half and
# one and a half times its value.
SPREAD = 0.5


@dataclass(frozen=True)
class TrialParam:
    """A parameter trials can move: its value now, and its range if it has one."""

    name: str
    value: bool | int | float
    low: float | None = None
    high: float | None = None


@dataclass(frozen=True)
class Column:
    """One column of trials: a parameter at one value, or none moved (`AS_IS`)."""

    id: str
    label: str
    params: dict[str, Any]


def _number(value: float, like: float) -> float:
    """`value` as an int when the parameter is one, else rounded to a readable float."""
    return round(value) if isinstance(like, int) else round(value, 3)


def values(param: TrialParam, zero_reach: float | None = None) -> tuple[Any, ...]:
    """The values trials try `param` at, other than the one it has.

    A yes/no parameter is tried the other way. A number goes to its range's
    ends, or without one to half and one and a half times its value; a zero
    without a range gives nothing to scale, so it goes to `zero_reach`, the
    joint's scale, or is left where it is without one.
    """
    if isinstance(param.value, bool):
        return (not param.value,)
    value = param.value
    low = param.low if param.low is not None else value * (1 - SPREAD) if value else None
    high = param.high if param.high is not None else value * (1 + SPREAD) if value else zero_reach
    found = []
    for end in (low, high):
        if end is None:
            continue
        tried = _number(end, value)
        if tried != value and tried not in found:
            found.append(tried)
    return tuple(found)


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"{value:g}"


def columns(params: tuple[TrialParam, ...], zero_reach: float | None = None) -> tuple[Column, ...]:
    """The columns of trials: the joint as it is, then each parameter at each of its `values`."""
    found = [Column(AS_IS, AS_IS, {})]
    found.extend(
        Column(f"{param.name}={_shown(value)}", f"{param.name} {_shown(value)}", {param.name: value})
        for param in params
        for value in values(param, zero_reach)
    )
    return tuple(found)


def from_design(design: dict) -> tuple[TrialParam, ...]:
    """The parameters of a timeline's design that trials can move.

    The exposed ones whose value is a number or yes/no as written: those are
    the joint's constructor arguments, so a Fixture can set them. One worked
    out from others is moved by moving those.
    """
    from joint_editor.timeline.design import parameter_range  # noqa: PLC0415 - only a timeline needs it
    from joint_editor.timeline.expressions import ExpressionError  # noqa: PLC0415

    found = []
    for parameter in design.get("parameters", ()):
        if not parameter.get("exposed", True):
            continue
        text = str(parameter.get("expression", "")).strip()
        if parameter.get("kind") == "bool":
            if text in ("True", "False"):
                found.append(TrialParam(parameter["name"], text == "True"))
            continue
        try:
            value = float(text)
        except ValueError:
            continue
        try:
            low, high = parameter_range(parameter)
        except ExpressionError:
            low, high = None, None
        found.append(
            TrialParam(parameter["name"], int(value) if value.is_integer() and "." not in text else value, low, high)
        )
    return tuple(found)


def from_run(params: tuple[Any, ...]) -> tuple[TrialParam, ...]:
    """The parameters a Run reported (`JointParam`s): a hand-written joint's, which have no range."""
    return tuple(TrialParam(param.name, param.value) for param in params)
