"""What each action in the timeline's panels does to a design.

Pure, and free of geometry: a design and a message in, the next design out.
The bridge writes the result to the developer's file (`session`), so an
action that cannot be done raises `EditError` with the reason in words, and
nothing is written.
"""

from __future__ import annotations

import copy
import keyword
from typing import Any

from joint_editor.timeline import catalogue
from joint_editor.timeline.design import PARAMETER_KINDS
from joint_editor.timeline.design import REFERENCE_KINDS
from joint_editor.timeline.design import TOPOLOGIES
from joint_editor.timeline.design import new_beam
from joint_editor.timeline.design import new_parameter
from joint_editor.timeline.design import new_step
from joint_editor.timeline.design import remove_role
from joint_editor.timeline.design import rename_parameter
from joint_editor.timeline.design import rename_references
from joint_editor.timeline.design import rename_role

# The topologies of two beams, L and T, and what each is called with a third beam.
WITH_MORE_BEAMS = {"L": "Y"}
WITH_TWO_BEAMS = {"Y": "L"}
PAIR = 2


class EditError(ValueError):
    """An action the design does not allow, said in words the developer can act on."""


def _name(value: object) -> str:
    """`value` as a name the code can use: it becomes a class, an argument or a property."""
    name = str(value).strip()
    if not name.isidentifier() or keyword.iskeyword(name):
        message = f"{name!r} can't be a name in Python: use letters, digits and _, and no digit first"
        raise EditError(message)
    return name


def _index(design: dict, step_id: str) -> int:
    for index, step in enumerate(design["steps"]):
        if step["id"] == step_id:
            return index
    message = f"no step {step_id!r}"
    raise EditError(message)


def _set_design(design: dict, data: dict, _selected: str | None) -> None:
    field, value = data["field"], data["value"]
    if field == "roles":
        for old, new in zip(list(design["roles"]), [_name(role) for role in value], strict=True):
            if old != new:
                if new in design["roles"]:
                    message = f"{new!r} is another beam's role"
                    raise EditError(message)
                rename_role(design, old, new)
    elif field == "faces":
        index, role = value
        if role not in design["roles"] or role == design["roles"][index]:
            message = "a beam faces another beam"
            raise EditError(message)
        design["beams"][index]["faces"] = role
    elif field == "topology" and value not in TOPOLOGIES:
        message = f"unknown topology {value!r}"
        raise EditError(message)
    elif field in ("name", "description", "topology"):
        design[field] = _name(value) if field == "name" else value
    else:
        message = f"unknown field {field!r}"
        raise EditError(message)


def _add_parameter(design: dict, data: dict, _selected: str | None) -> None:
    design["parameters"].append(new_parameter(design, data.get("kind", "length")))


def _set_parameter(design: dict, data: dict, _selected: str | None) -> None:
    parameter, field, value = design["parameters"][data["index"]], data["field"], data["value"]
    if field == "name":
        name = _name(value)
        rename_parameter(design, parameter["name"], name)
        parameter["name"] = name
    elif field == "kind" and value in PARAMETER_KINDS:
        parameter["kind"] = value
    elif field in ("expression", "description"):
        parameter[field] = str(value)
    elif field in ("min", "max"):
        parameter[field] = str(value).strip()
    elif field == "range":
        parameter["min"], parameter["max"] = (str(bound).strip() for bound in value)
    elif field == "exposed":
        parameter["exposed"] = bool(value)
    else:
        message = f"unknown field {field!r}"
        raise EditError(message)


def _remove_parameter(design: dict, data: dict, _selected: str | None) -> None:
    design["parameters"].pop(data["index"])


def _move_parameter(design: dict, data: dict, _selected: str | None) -> None:
    parameters, index = design["parameters"], data["index"]
    to = index + data["delta"]
    if 0 <= to < len(parameters):
        parameters.insert(to, parameters.pop(index))


def _add_step(design: dict, data: dict, selected: str | None) -> str:
    """Add a step after the selected one, or where the timeline is rolled back to; answers its id.

    It works on the beam `data` names, if it is a kind that works on one.
    """
    steps, marker = design["steps"], design.get("marker")
    if selected is not None and any(step["id"] == selected for step in steps):
        position = _index(design, selected) + 1
    else:
        position = len(steps) if marker is None else marker
    step = new_step(data["kind"], design, position, data.get("beam"))
    steps.insert(position, step)
    if marker is not None and position <= marker:
        design["marker"] = marker + 1
    return step["id"]


def _set_step(design: dict, data: dict, _selected: str | None) -> None:
    step, field, value = design["steps"][_index(design, data["id"])], data["field"], data["value"]
    if field == "label":
        step["label"] = str(value).strip() or catalogue.STEP_KINDS[step["kind"]]["label"]
    elif field == "condition":
        step["condition"] = str(value)
    elif field == "suppressed":
        step["suppressed"] = bool(value)
    elif field in step["fields"]:
        if field == "name" and step["kind"] in REFERENCE_KINDS:
            value = _name(value)
            rename_references(design, step["fields"]["name"], value)
        step["fields"][field] = value
    else:
        message = f"unknown field {field!r}"
        raise EditError(message)


def _remove_step(design: dict, data: dict, _selected: str | None) -> None:
    index, marker = _index(design, data["id"]), design.get("marker")
    design["steps"].pop(index)
    if marker is not None:
        marker = marker - 1 if index < marker else marker
        design["marker"] = None if marker >= len(design["steps"]) else marker


def _move_step(design: dict, data: dict, _selected: str | None) -> None:
    steps = design["steps"]
    step = steps.pop(_index(design, data["id"]))
    steps.insert(max(0, min(len(steps), data["to"])), step)


def _set_marker(design: dict, data: dict, _selected: str | None) -> None:
    marker = data.get("index")
    design["marker"] = None if marker is None or marker >= len(design["steps"]) else max(0, int(marker))


def _add_beam(design: dict, _data: dict, _selected: str | None) -> None:
    role, spec = new_beam(design)
    design["roles"].append(role)
    design["beams"].append(spec)
    if len(design["roles"]) == PAIR + 1:
        design["topology"] = WITH_MORE_BEAMS.get(design["topology"], "K")


def _remove_beam(design: dict, data: dict, _selected: str | None) -> None:
    remove_role(design, int(data["index"]))
    if len(design["roles"]) == PAIR:
        design["topology"] = WITH_TWO_BEAMS.get(design["topology"], "T")


EDITS = {
    "set_design": _set_design,
    "add_parameter": _add_parameter,
    "set_parameter": _set_parameter,
    "remove_parameter": _remove_parameter,
    "move_parameter": _move_parameter,
    "add_step": _add_step,
    "set_step": _set_step,
    "remove_step": _remove_step,
    "move_step": _move_step,
    "set_marker": _set_marker,
    "add_beam": _add_beam,
    "remove_beam": _remove_beam,
}


def edited(
    design: dict, action: str, data: dict[str, Any], selected: str | None = None
) -> tuple[dict, str | None]:
    """`design` after `action`, and the id of the step it added, if it added one.

    Raises
    ------
    EditError
        If the design does not allow it. `design` itself is never changed.
    """
    after = copy.deepcopy(design)
    try:
        added = EDITS[action](after, data, selected)
    except EditError:
        raise
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else f"{action}: {exc!r}"
        raise EditError(message) from exc
    return after, added
