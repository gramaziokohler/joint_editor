"""The published JSON Schema for a Fixture file.

Written out beside a Fixture so the editor already open on it - the one a
developer used to write the Joint Module - gives completion and validation
for free, via the `$schema` key JSON tooling already understands.
"""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE_SCHEMA_FILENAME = "fixture.schema.json"

FIXTURE_JSON_SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "Joint Editor Fixture",
    "description": (
        "The non-code input to a Run: beam centrelines and cross-sections, "
        "Role Bindings, and joint constructor parameters."
    ),
    "type": "object",
    "required": ["beams"],
    "additionalProperties": False,
    "properties": {
        "$schema": {"type": "string"},
        "beams": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["centerline", "width", "height"],
                "additionalProperties": False,
                "properties": {
                    "centerline": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 2,
                        "items": {
                            "type": "array",
                            "minItems": 3,
                            "maxItems": 3,
                            "items": {"type": "number"},
                        },
                        "description": "[start, end] points, each [x, y, z].",
                    },
                    "width": {"type": "number", "exclusiveMinimum": 0},
                    "height": {"type": "number", "exclusiveMinimum": 0},
                    "z_vector": {
                        "type": "array",
                        "minItems": 3,
                        "maxItems": 3,
                        "items": {"type": "number"},
                        "description": (
                            "[x, y, z]: the direction the beam's height points in. Leave it out for "
                            "compas_timber's default, which suits beams lying in a horizontal plane."
                        ),
                    },
                },
            },
        },
        "role_bindings": {
            "type": "object",
            "additionalProperties": {"type": "integer", "minimum": 0},
            "description": (
                "Maps a joint constructor parameter name to an index into `beams`. Leave it out to have "
                "the beams bound to the joint's first parameters, in order."
            ),
        },
        "params": {
            "type": "object",
            "description": (
                "The joint's remaining constructor parameter values. A COMPAS `Data` value is held "
                'serialized as {"dtype": ..., "data": ...}; a parameter that cannot be expressed this '
                "way is left at its class default and is not settable here."
            ),
        },
        "joint_class": {
            "type": "string",
            "description": "The name of the `Joint` subclass this Fixture runs, when the module defines several.",
        },
    },
}


def publish_fixture_schema(directory: str | Path) -> Path:
    """Writes the Fixture JSON Schema into `directory`, returning its path.

    Idempotent and cheap enough to call on every Run, so the schema next to a
    Fixture never drifts from what this version of joint_editor accepts.
    """
    path = Path(directory) / FIXTURE_SCHEMA_FILENAME
    path.write_text(json.dumps(FIXTURE_JSON_SCHEMA, indent=2) + "\n")
    return path
