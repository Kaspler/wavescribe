# SPDX-License-Identifier: Apache-2.0
"""The part of JSON Schema the API's route table is written in, and a checker for it.

Request bodies are checked against their schema before a route runs; the tests check the answers
against theirs. Only these keywords are used, so the checker is small and needs no library: ``type``
(one or a list), ``enum``, ``const``, ``properties``, ``required``, ``additionalProperties`` (true,
false or a schema), ``items``, ``minItems``, ``maxItems``, ``minLength``, ``maxLength``,
``pattern``, ``minimum`` and ``maximum``; null is a ``type``. ``description``, ``example``,
``format``, ``title`` and ``default`` are carried into the API description and not checked (a value
of the wrong type is told the ``example``); so is ``writeOnly``, which marks a secret (a key) that
no answer holds, no agent tool takes and ``wavescribe api`` reads only from standard input. A
keyword the checker doesn't know fails loudly (``KNOWN``), so a schema never says more than is
checked.
"""

from __future__ import annotations

import json
import re
from typing import Any

KNOWN = frozenset(
    {
        "type",
        "enum",
        "const",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "minItems",
        "maxItems",
        "minLength",
        "maxLength",
        "pattern",
        "minimum",
        "maximum",
        "description",
        "example",
        "format",
        "title",
        "default",
        "writeOnly",
    }
)

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list, tuple),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


def _is(value: Any, kind: str) -> bool:
    if kind in ("integer", "number") and isinstance(value, bool):
        return False  # True is an int in Python, not in JSON
    if kind == "integer" and isinstance(value, float):
        return value.is_integer()
    return isinstance(value, _TYPES[kind])


def validate(value: Any, schema: dict[str, Any], where: str = "") -> list[str]:
    """What is wrong with ``value`` against ``schema``, one sentence each (empty: nothing).
    ``where`` names the place, as ``body.translate_to[1]``."""
    unknown = set(schema) - KNOWN
    if unknown:
        raise ValueError(f"schema at {where or 'top'} uses {sorted(unknown)}, which isn't checked")
    name = where or "the value"
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else list(kinds)
        if not any(_is(value, k) for k in kinds):
            shown = f", e.g. {json.dumps(schema['example'])}" if "example" in schema else ""
            return [f"{name} must be {' or '.join(kinds)}{shown}"]
    if "const" in schema and value != schema["const"]:
        return [f"{name} must be {json.dumps(schema['const'])}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{name} must be one of {_either(schema['enum'])}"]
    if isinstance(value, str):
        return _string(value, schema, name)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return [f"{name} must be at least {schema['minimum']}"]
        if "maximum" in schema and value > schema["maximum"]:
            return [f"{name} must be at most {schema['maximum']}"]
        return []
    if isinstance(value, (list, tuple)):
        return _array(value, schema, where)
    if isinstance(value, dict):
        return _object(value, schema, where)
    return []


def _either(values: list[Any]) -> str:
    """The values as JSON writes them (``"hour"``, ``null``), the last after "or"."""
    shown = [json.dumps(v) for v in values]
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} or {shown[-1]}"


def _string(value: str, schema: dict[str, Any], name: str) -> list[str]:
    if "minLength" in schema and len(value) < schema["minLength"]:
        return [f"{name} must have at least {schema['minLength']} characters"]
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        return [f"{name} must have at most {schema['maxLength']} characters"]
    if "pattern" in schema and not re.search(schema["pattern"], value):
        return [f"{name} must match {schema['pattern']}"]
    return []


def _array(value: list | tuple, schema: dict[str, Any], where: str) -> list[str]:
    name = where or "the value"
    if "minItems" in schema and len(value) < schema["minItems"]:
        return [f"{name} must have at least {schema['minItems']} items"]
    if "maxItems" in schema and len(value) > schema["maxItems"]:
        return [f"{name} must have at most {schema['maxItems']} items"]
    items = schema.get("items")
    if items is None:
        return []
    return [e for i, v in enumerate(value) for e in validate(v, items, f"{where}[{i}]")]


def _object(value: dict, schema: dict[str, Any], where: str) -> list[str]:
    errors: list[str] = []
    props = schema.get("properties", {})
    for key in schema.get("required", ()):
        if key not in value:
            errors.append(f"{_at(where, key)} is required")
    extra = schema.get("additionalProperties", True)
    for key, v in value.items():
        if key in props:
            errors += validate(v, props[key], _at(where, key))
        elif extra is False:
            errors.append(f"{_at(where, key)} isn't known here")
        elif isinstance(extra, dict):
            errors += validate(v, extra, _at(where, key))
    return errors


def _at(where: str, key: str) -> str:
    return f"{where}.{key}" if where else key


def walk(schema: dict[str, Any]):
    """Every schema inside ``schema``, itself first (for checks over a whole table)."""
    yield schema
    for sub in schema.get("properties", {}).values():
        yield from walk(sub)
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            yield from walk(schema[key])
