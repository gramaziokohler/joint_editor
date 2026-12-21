"""Changing the Fixtures in a module's own Fixture file (ADR-0019).

The file is the developer's and is edited by hand too, so a change rewrites
the one entry it is about and keeps the rest as it found it. `beams` at the
top level, the only form there was before, reads as one more entry; it is
called `UNNAMED` and stays where it is when it is changed.

It also holds the steps of a module made on the timeline (ADR-0024). A file
with nothing else leaves the beams to the Stock Fixtures.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any

from compas.data import DataDecoder
from compas.data import DataEncoder

from joint_editor.fixture import Fixture
from joint_editor.fixture import NamedFixture
from joint_editor.timeline.files import as_design

if TYPE_CHECKING:
    from collections.abc import Iterable

    from joint_editor.fixture import BeamSpec

UNNAMED = "Own"
TIMELINE = "timeline"

# What a file used to name as its schema, a copy beside it; the extension has the schema now.
_OLD_SCHEMA = "./fixture.schema.json"


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"), cls=DataDecoder) if path.is_file() else {}


def _write(path: Path, data: dict[str, Any]) -> None:
    if data.get("$schema") == _OLD_SCHEMA:
        data = {key: value for key, value in data.items() if key != "$schema"}
    # Not written in place: cut short, that would lose the only copy of a timeline.
    unfinished = path.with_name(f"{path.name}.tmp")
    unfinished.write_text(json.dumps(data, cls=DataEncoder, indent=2) + "\n", encoding="utf-8")
    unfinished.replace(path)


def read_timeline(path: str | Path) -> dict | None:
    """The design of the module the file at `path` belongs to; `None` if it was not made on the timeline."""
    data = _read(Path(path))
    return as_design(data[TIMELINE]) if TIMELINE in data else None


def set_timeline(path: str | Path, design: dict) -> None:
    """Keep `design` in the file, making the file if there is none."""
    path = Path(path)
    # A design from before ADR-0023 has the beams' geometry too, which is the Fixtures' to say.
    beams = [{"faces": beam["faces"]} for beam in design["beams"]]
    _write(path, {**_read(path), TIMELINE: {**design, "beams": beams}})


def only_timeline(path: str | Path) -> bool:
    """Whether the file at `path` holds a timeline and no beams."""
    data = _read(Path(path))
    return TIMELINE in data and "beams" not in data and "fixtures" not in data


def own_fixtures(path: str | Path) -> tuple[NamedFixture, ...]:
    """The Fixtures in the file at `path`, in its order; none if there is no file.

    Role Bindings, parameters and the class choice are the file's, so every
    Fixture in it has them.
    """
    data = _read(Path(path))
    found = []
    if "beams" in data:
        found.append(NamedFixture(UNNAMED, Fixture.from_dict(data), own=True))
    found.extend(
        NamedFixture(entry["name"], Fixture.from_dict({**data, "beams": entry["beams"]}), own=True)
        for entry in data.get("fixtures", ())
    )
    return tuple(found)


def _entry(data: dict[str, Any], name: str) -> dict[str, Any]:
    """The part of the file holding the beams of the Fixture called `name`."""
    for entry in data.get("fixtures", ()):
        if entry["name"] == name:
            return entry
    if name == UNNAMED and "beams" in data:
        return data
    message = f"no Fixture called {name!r} in the file"
    raise KeyError(message)


def _free_name(wanted: str, taken: Iterable[str]) -> str:
    taken = set(taken)
    name, number = wanted, 2
    while name in taken:
        name, number = f"{wanted} {number}", number + 1
    return name


def add_fixture(path: str | Path, name: str, beams: Iterable[BeamSpec]) -> str:
    """Add a Fixture to the file, making the file if there is none; answers the name it got."""
    path = Path(path)
    data = _read(path)
    name = _free_name(name, [named.name for named in own_fixtures(path)])
    data.setdefault("fixtures", []).append({"name": name, "beams": [beam.to_dict() for beam in beams]})
    _write(path, data)
    return name


def set_beams(path: str | Path, name: str, beams: Iterable[BeamSpec]) -> None:
    """Give the Fixture called `name` these beams."""
    path = Path(path)
    data = _read(path)
    _entry(data, name)["beams"] = [beam.to_dict() for beam in beams]
    _write(path, data)


def rename_fixture(path: str | Path, name: str, new: str) -> str:
    """Call a Fixture `new`; answers the name it got."""
    path = Path(path)
    data = _read(path)
    entry = _entry(data, name)
    new = _free_name(new.strip() or name, [named.name for named in own_fixtures(path) if named.name != name])
    if entry is data:
        data.setdefault("fixtures", []).insert(0, {"name": new, "beams": data.pop("beams")})
    else:
        entry["name"] = new
    _write(path, data)
    return new


def remove_fixture(path: str | Path, name: str) -> None:
    """Take a Fixture out of the file, and the file away once it says nothing any more."""
    path = Path(path)
    data = _read(path)
    entry = _entry(data, name)
    if entry is data:
        del data["beams"]
    else:
        data["fixtures"].remove(entry)
    if not data.get("fixtures"):
        data.pop("fixtures", None)
    if "beams" in data or "fixtures" in data:
        _write(path, data)
        return
    if any(value for key, value in data.items() if key not in ("$schema", TIMELINE)):
        message = "the last Fixture stays: the file also holds parameters or role bindings"
        raise ValueError(message)
    if TIMELINE in data:
        _write(path, data)
    else:
        path.unlink()


def set_fixture(path: str | Path, fixture: Fixture) -> None:
    """Make `fixture` the file's unnamed one, and its parameters, Role Bindings and class choice the file's."""
    path = Path(path)
    _write(path, {**_read(path), **fixture.to_dict()})


def set_params(path: str | Path, params: dict[str, Any]) -> None:
    """Keep these joint parameter values in the file, over the ones it has."""
    path = Path(path)
    data = _read(path)
    data["params"] = {**data.get("params", {}), **params}
    _write(path, data)
