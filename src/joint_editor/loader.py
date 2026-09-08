"""Load a Joint Module from source text and select the `Joint` subclass a Fixture runs.

The module is executed in a fresh namespace.

Per ADR-0011, a Fixture binds to a class, not a module: candidates are
classes that subclass `Joint` and are *defined in this module* - an imported
base class is not a candidate, which matters because real modules import
their bases. Exactly one candidate is selected silently. Several require the
Fixture's stored `joint_class` choice to disambiguate; without one, callers
get `AmbiguousJointClassError` and can offer a picker. None raises
`NoJointClassFoundError`.
"""

from __future__ import annotations

import types

from compas_timber.connections import Joint


class NoJointClassFoundError(ValueError):
    """Raised when a module defines no `Joint` subclass."""


class AmbiguousJointClassError(ValueError):
    """Raised when a module defines several `Joint` subclasses and none is picked.

    Either no stored choice, or one this module does not define.
    """

    def __init__(self, candidates: tuple[str, ...]) -> None:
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
    """Execute `source` in a fresh namespace and return the `Joint` subclasses it defines.

    Imported bases are excluded; the order is definition order.

    Parameters
    ----------
    source
        The Joint Module's text.
    filename
        The name the module is compiled under, and what tracebacks report.

    Returns
    -------
    Every `Joint` subclass defined in `source`, in definition order.
    """
    module = types.ModuleType(filename)
    module.__dict__["__file__"] = filename
    code = compile(source, filename, "exec")
    # Executing the developer's own module is what this tool is for; the
    # source is theirs, opened in their editor, and already trusted.
    exec(code, module.__dict__)  # noqa: S102

    return tuple(
        obj
        for obj in vars(module).values()
        if isinstance(obj, type) and issubclass(obj, Joint) and obj is not Joint and obj.__module__ == filename
    )


def select_joint_class(
    source: str,
    filename: str = "<joint_module>",
    *,
    preferred_name: str | None = None,
) -> type:
    """Selects the `Joint` subclass a Fixture runs.

    `preferred_name` is the Fixture's stored `joint_class` choice, used only
    to disambiguate when the module defines several candidates.
    """
    candidates = find_joint_classes(source, filename)

    if not candidates:
        message = f"no Joint subclass is defined in {filename}"
        raise NoJointClassFoundError(message)

    if len(candidates) == 1:
        return candidates[0]

    if preferred_name is not None:
        for candidate in candidates:
            if candidate.__name__ == preferred_name:
                return candidate

    raise AmbiguousJointClassError(tuple(c.__name__ for c in candidates))
