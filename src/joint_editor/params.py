"""A Joint's remaining constructor parameters, and which the Fixture can express.

"Remaining" means not covered by Role Bindings.

Per ADR-0011: a parameter typed as a JSON-native scalar or a COMPAS `Data`
subclass is editable through the Fixture. Anything else - a raw `Beam`, an
untyped or exotic parameter - is left at its class default and reported as
not editable, rather than smuggling a Python expression into the Fixture.
"""

from __future__ import annotations

import inspect
import sys
import typing
from dataclasses import dataclass
from typing import Any

from compas.data import Data

if typing.TYPE_CHECKING:
    from collections.abc import Iterable

_EDITABLE_SCALARS = (int, float, str, bool)


@dataclass(frozen=True)
class ParamSpec:
    """One joint constructor parameter beyond the Role Bindings."""

    name: str
    default: Any
    editable: bool


def joint_params(joint_class: type, role_names: Iterable[str]) -> tuple[ParamSpec, ...]:
    """The joint class's constructor parameters that a Fixture still has to supply.

    Excludes `self` and the names already covered by Role Bindings.

    Parameters
    ----------
    joint_class
        The `Joint` subclass to introspect.
    role_names
        The parameter names already bound to beams.

    Returns
    -------
    One `ParamSpec` per remaining parameter, in signature order.
    """
    role_names = set(role_names)
    signature = inspect.signature(joint_class)

    specs = []
    for name, parameter in signature.parameters.items():
        if name in role_names:
            continue
        if parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue

        default = None if parameter.default is inspect.Parameter.empty else parameter.default
        annotation = _resolve_annotation(joint_class, name)
        specs.append(ParamSpec(name=name, default=default, editable=_is_editable(annotation)))

    return tuple(specs)


def _resolve_annotation(joint_class: type, name: str) -> Any:
    """Walk the MRO for the nearest `__init__` that annotates `name`.

    A concrete subclass's `__init__` often forwards extra parameters through
    `**kwargs` with no annotation of its own; the annotation that matters is
    the one on the base class that actually declares the parameter. String
    annotations (from `from __future__ import annotations`) are evaluated
    against the defining module's own namespace.
    """
    for klass in joint_class.__mro__:
        init = klass.__dict__.get("__init__")
        if init is None:
            continue
        raw = getattr(init, "__annotations__", {}).get(name)
        if raw is None:
            continue
        if not isinstance(raw, str):
            return raw

        module = sys.modules.get(init.__module__)
        namespace = dict(vars(module)) if module else {}
        namespace.setdefault("Optional", typing.Optional)
        namespace.setdefault("Union", typing.Union)
        try:
            return eval(raw, namespace)  # noqa: S307 - trusted, module-local annotation source
        except NameError:
            return inspect.Parameter.empty

    return inspect.Parameter.empty


def _is_editable(annotation: Any) -> bool:
    if annotation is inspect.Parameter.empty:
        return False

    if typing.get_origin(annotation) is typing.Union:
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return len(args) == 1 and _is_editable(args[0])

    if annotation in _EDITABLE_SCALARS:
        return True

    return isinstance(annotation, type) and issubclass(annotation, Data)
