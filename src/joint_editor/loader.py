"""Loads a Joint Module from source text into a fresh namespace and locates
the `Joint` subclass under edit.

Full class-selection rules (several candidates offer a picker, none reports
plainly) are issue 02. Here we assume the happy path: the module defines
exactly one `Joint` subclass.
"""

from __future__ import annotations

import types

from compas_timber.connections import Joint


def load_joint_class(source: str, filename: str = "<joint_module>") -> type:
    """Executes `source` in a fresh module namespace and returns its one `Joint` subclass.

    A class counts as a candidate only if it is defined in this module, not merely
    imported into it — an imported base class is not a candidate (ADR-0011).
    """
    module = types.ModuleType(filename)
    module.__dict__["__file__"] = filename
    code = compile(source, filename, "exec")
    exec(code, module.__dict__)

    candidates = [
        obj
        for obj in vars(module).values()
        if isinstance(obj, type)
        and issubclass(obj, Joint)
        and obj is not Joint
        and obj.__module__ == filename
    ]
    if len(candidates) != 1:
        raise ValueError(f"expected exactly one Joint subclass defined in the module, found {len(candidates)}")
    return candidates[0]
