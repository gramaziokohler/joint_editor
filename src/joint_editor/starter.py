"""Scaffolding a Starter into the developer's checkout (issue 08).

A Starter is a (Joint Module, Fixture) pair, and the two are only ever
written together: a module's `SUPPORTED_TOPOLOGY` has to agree with the
beams it runs against, so either half alone is incoherent on its first Run.

Everything here is decided on this side of the seam (ADR-0005) - which files,
what the class is called, whether writing is safe - so the extension's
command and `joint-editor new` are the same operation behind two front doors.
"""

from __future__ import annotations

import keyword
import re
from importlib import resources
from typing import TYPE_CHECKING

from joint_editor.fixture_file import set_timeline
from joint_editor.schema import publish_fixture_schema
from joint_editor.timeline import templates
from joint_editor.timeline.codegen import generate

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_FIXTURE_SUFFIX = ".fixture.json"

# The one Starter there is: v1 ships a T topology only (docs/v1-scope.md).
_TEMPLATE_MODULE = "t_butt.py"
_TEMPLATE_FIXTURE = "t_butt.fixture.json"
_TEMPLATE_CLASS = "StarterTButtJoint"


class StarterExistsError(FileExistsError):
    """Raised when scaffolding would overwrite a module or Fixture already there."""

    def __init__(self, existing: tuple[Path, ...]) -> None:
        self.existing = existing
        names = ", ".join(str(path) for path in existing)
        super().__init__(f"not overwriting {names}")


class InvalidModuleNameError(ValueError):
    """Raised when a module path's stem cannot be imported as a Python module."""


def class_name_for(stem: str) -> str:
    """The `Joint` subclass name a module called `stem` starts with.

    `my_t_lap` becomes `MyTLapJoint`, and `corner_joint` becomes
    `CornerJoint` rather than `CornerJointJoint`.

    Parameters
    ----------
    stem
        The module's filename without `.py`.

    Returns
    -------
    A PascalCase class name ending in `Joint`.
    """
    name = "".join(part[:1].upper() + part[1:] for part in stem.split("_") if part)
    return name if name.endswith("Joint") else f"{name}Joint"


def fixture_path_for(module_path: Path, fixture_suffix: str = DEFAULT_FIXTURE_SUFFIX) -> Path:
    """The Fixture paired with `module_path` - the extension's naming convention, from this side.

    Parameters
    ----------
    module_path
        Path to the Joint Module.
    fixture_suffix
        What replaces `.py`, as configured by `jointEditor.fixtureSuffix`.

    Returns
    -------
    The Fixture's path, beside the module.
    """
    return module_path.with_name(module_path.stem + fixture_suffix)


def _importable_stem(module_path: Path) -> str:
    """`module_path`'s stem, once it is known to be one Python can import."""
    stem = module_path.stem
    if module_path.suffix != ".py" or not stem.isidentifier() or keyword.iskeyword(stem):
        message = f"{module_path.name} is not an importable module name - use something like my_joint.py"
        raise InvalidModuleNameError(message)
    return stem


def scaffold_timeline(
    module_path: Path, template: str, fixture_suffix: str = DEFAULT_FIXTURE_SUFFIX
) -> tuple[Path, Path]:
    """Write one of the timeline's templates as `module_path`, its class named after the file (ADR-0020).

    Its steps go in the Fixture file beside it (ADR-0024), and no beams: a
    timeline's topology is always known, so it has the Stock Fixtures from
    its first Run (ADR-0019). Answers both paths.

    Raises
    ------
    InvalidModuleNameError
        If the path does not end in `.py`, or its stem is not an identifier.
    StarterExistsError
        If either file already exists. Neither is touched.
    ValueError
        If there is no such template.
    """
    stem = _importable_stem(module_path)
    fixture_path = fixture_path_for(module_path, fixture_suffix)
    existing = tuple(path for path in (module_path, fixture_path) if path.exists())
    if existing:
        raise StarterExistsError(existing)
    design = templates.template(template)
    design["name"] = class_name_for(stem)
    module_path.parent.mkdir(parents=True, exist_ok=True)
    module_path.write_text(generate(design).source, encoding="utf-8")
    set_timeline(fixture_path, design)
    return module_path, fixture_path


def scaffold(module_path: Path, fixture_suffix: str = DEFAULT_FIXTURE_SUFFIX) -> tuple[Path, Path]:
    """Write the T-butt Starter as `module_path` and its Fixture beside it.

    The class is renamed after the module, so two joints scaffolded into one
    package do not both define `StarterTButtJoint`. Nothing is written unless
    both files can be: a module without its Fixture is never left behind.

    Parameters
    ----------
    module_path
        Where the Joint Module goes. Its stem has to be importable, since the
        module is meant to end up in a package.
    fixture_suffix
        What replaces `.py` in the Fixture's filename.

    Returns
    -------
    The module's and the Fixture's paths, as written.

    Raises
    ------
    InvalidModuleNameError
        If the path does not end in `.py`, or its stem is not an identifier.
    StarterExistsError
        If either file already exists. Neither is touched.
    """
    stem = _importable_stem(module_path)
    fixture_path = fixture_path_for(module_path, fixture_suffix)
    existing = tuple(path for path in (module_path, fixture_path) if path.exists())
    if existing:
        raise StarterExistsError(existing)

    starters = resources.files("joint_editor") / "starters"
    source = (starters / _TEMPLATE_MODULE).read_text()
    source = re.sub(rf"\b{_TEMPLATE_CLASS}\b", class_name_for(stem), source)

    module_path.parent.mkdir(parents=True, exist_ok=True)
    module_path.write_text(source)
    fixture_path.write_text((starters / _TEMPLATE_FIXTURE).read_text())
    publish_fixture_schema(module_path.parent)
    return module_path, fixture_path
