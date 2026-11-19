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
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any

from compas_timber.connections import Joint

if TYPE_CHECKING:
    import ast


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


def find_joint_classes(
    program: str | ast.Module,
    filename: str = "<joint_module>",
    *,
    extra_globals: dict[str, Any] | None = None,
    namespace: dict[str, Any] | None = None,
) -> tuple[type, ...]:
    """Execute `program` in a fresh namespace and return the `Joint` subclasses it defines.

    Imported bases are excluded; the order is definition order.

    Parameters
    ----------
    program
        The Joint Module, as its text or as the tree it parses to. A tree,
        because a Run may have an observation of its own inserted into it
        (`joint_editor.probes`, ADR-0014) - and inserting that as text would
        move every line number after it, which the editor's diagnostics
        point at.
    filename
        The name the module is compiled under, and what tracebacks report.
    extra_globals
        Names bound in the module's namespace before it executes. The one
        caller is a Run seeding its Probe observer; a Joint Module has no
        way to ask for anything here.
    namespace
        The dict to execute in, instead of a fresh module's, for a caller
        that reads the module's names afterwards: an agent's `evaluate`
        (ADR-0018).

    Returns
    -------
    Every `Joint` subclass defined in `program`, in definition order.
    """
    scope = vars(types.ModuleType(filename)) if namespace is None else namespace
    scope["__name__"] = filename
    scope["__file__"] = filename
    # A module inside a package - every joint in compas_timber itself -
    # imports its siblings relatively, and a relative import resolves
    # against `__package__`. `__name__` stays the filename, which is how the
    # classes defined here are told apart from the ones imported.
    scope["__package__"] = _package_of(filename)
    if extra_globals:
        scope.update(extra_globals)
    code = compile(program, filename, "exec")
    # Executing the developer's own module is what this tool is for; the
    # source is theirs, opened in their editor, and already trusted.
    exec(code, scope)  # noqa: S102

    return tuple(
        obj
        for obj in scope.values()
        if isinstance(obj, type) and issubclass(obj, Joint) and obj is not Joint and obj.__module__ == filename
    )


def _package_of(filename: str) -> str | None:
    """The dotted package `filename` sits in, by its `__init__.py` files, or `None` if none."""
    parts: list[str] = []
    directory = Path(filename).parent
    if filename.startswith("<"):
        return None
    while (directory / "__init__.py").is_file():
        parts.insert(0, directory.name)
        directory = directory.parent
    return ".".join(parts) or None


def select_joint_class(
    program: str | ast.Module,
    filename: str = "<joint_module>",
    *,
    preferred_name: str | None = None,
    extra_globals: dict[str, Any] | None = None,
    namespace: dict[str, Any] | None = None,
) -> type:
    """Selects the `Joint` subclass a Fixture runs.

    `preferred_name` is the Fixture's stored `joint_class` choice, used only
    to disambiguate when the module defines several candidates.
    `extra_globals` and `namespace` are passed through to `find_joint_classes`.
    """
    candidates = find_joint_classes(program, filename, extra_globals=extra_globals, namespace=namespace)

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
