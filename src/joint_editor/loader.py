"""Loads a Joint Module from source text into a fresh namespace and selects
the `Joint` subclass a Fixture runs.

Per ADR-0011, a Fixture binds to a class, not a module: candidates are
classes that subclass `Joint` and are *defined in this module* - an imported
base class is not a candidate, which matters because real modules import
their bases. Exactly one candidate is selected silently. Several require the
Fixture's stored `joint_class` choice to disambiguate; without one, callers
get `AmbiguousJointClass` and can offer a picker. None raises
`NoJointClassFound`.
"""

from __future__ import annotations

import types
from typing import Optional

from compas_timber.connections import Joint


class NoJointClassFound(ValueError):
    """Raised when a module defines no `Joint` subclass."""


class AmbiguousJointClass(ValueError):
    """Raised when a module defines several `Joint` subclasses and no stored
    choice (or an unrecognised one) picks among them."""

    def __init__(self, candidates: tuple[str, ...]):
        self.candidates = candidates
        names = ", ".join(candidates)
        super().__init__(f"module defines several Joint subclasses ({names}); a joint_class choice is required")

    def __reduce__(self) -> tuple:
        # `BaseException.__reduce__` defaults to `(cls, self.args)`, and
        # `self.args` holds only the formatted message `__init__` never
        # accepts back - unpickling would then pass that message string
        # where `candidates` belongs. Needed for this exception to survive
        # a pickle round trip when it propagates across the Worker process
        # boundary (issue 06).
        return (self.__class__, (self.candidates,))


def find_joint_classes(source: str, filename: str = "<joint_module>") -> tuple[type, ...]:
    """Executes `source` in a fresh module namespace and returns every `Joint`
    subclass defined in it - imported bases excluded - in definition order."""
    module = types.ModuleType(filename)
    module.__dict__["__file__"] = filename
    code = compile(source, filename, "exec")
    exec(code, module.__dict__)

    return tuple(
        obj
        for obj in vars(module).values()
        if isinstance(obj, type) and issubclass(obj, Joint) and obj is not Joint and obj.__module__ == filename
    )


def select_joint_class(
    source: str,
    filename: str = "<joint_module>",
    *,
    preferred_name: Optional[str] = None,
) -> type:
    """Selects the `Joint` subclass a Fixture runs.

    `preferred_name` is the Fixture's stored `joint_class` choice, used only
    to disambiguate when the module defines several candidates.
    """
    candidates = find_joint_classes(source, filename)

    if not candidates:
        raise NoJointClassFound(f"no Joint subclass is defined in {filename}")

    if len(candidates) == 1:
        return candidates[0]

    if preferred_name is not None:
        for candidate in candidates:
            if candidate.__name__ == preferred_name:
                return candidate

    raise AmbiguousJointClass(tuple(c.__name__ for c in candidates))
