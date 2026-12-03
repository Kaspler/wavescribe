#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Writes frontend/src/lib/api-types.ts from docs/openapi.json: for each /api/v1 operation, the
path parameters, query, body and answer the API's description declares, as TypeScript types the
page's requests are checked against (`v1` in frontend/src/lib/http.ts).

    python3 scripts/openapi_types.py            # write the file
    python3 scripts/openapi_types.py --check    # exit 1 if the file is out of date

Run it after docs/openapi.json changes (`uv run python -m wavescribe.web.v1 > docs/openapi.json`).
The commit checks hold the file to docs/openapi.json (scripts/commit_checks.py). A schema no type
here can say as meant (oneOf, anyOf, allOf, not, nullable, a $ref outside the shared schemas) stops
it with an error, never a looser type. Standard library only, so the commit checks run it without
the project's environment.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OPENAPI = "docs/openapi.json"
TYPES = "frontend/src/lib/api-types.ts"
METHODS = ("get", "post", "put", "patch", "delete")
IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
SHARED = "#/components/schemas/"
# What a type here can't say as the description means it: a schema that uses one is refused,
# never typed `unknown`, so a change of the API's description can't quietly loosen the page's
# types (OpenAPI 3.0's `nullable` is a list of types in 3.1).
REFUSED = ("oneOf", "anyOf", "allOf", "not", "nullable")
JSON = "application/json"

HEAD = """\
// Made by scripts/openapi_types.py from docs/openapi.json: don't edit it, run the script after the
// API's description changes. For each /api/v1 operation, what its path holds (`params`), the query
// it takes, the body it is sent and the answer it gives; lib/http.ts's v1() checks a request
// against them. The commit checks hold this file to docs/openapi.json.
"""


def pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in re.split(r"[^A-Za-z0-9]+", name) if part)


def key(name: str) -> str:
    return name if IDENTIFIER.match(name) else json.dumps(name)


def doc(text: str | None, pad: str) -> list[str]:
    """A JSDoc line for ``text``, on one line, never closing early."""
    if not text:
        return []
    one = " ".join(str(text).split()).replace("*/", "*\\/")
    return [f"{pad}/** {one} */"]


def array(t: str) -> str:
    """An array of ``t``: ``t[]`` for a plain name, ``Array<t>`` for a union or an object."""
    return f"{t}[]" if IDENTIFIER.match(t) or t.endswith("[]") else f"Array<{t}>"


def ts(schema: Any, pad: str = "") -> str:
    """The TypeScript type of a JSON schema, as the API's description writes them: a $ref to a
    shared schema, a type or a list of types, enum and const, properties with required and
    additionalProperties, items. Bounds and patterns say nothing a type can. Anything else is a
    ValueError: see REFUSED, a $ref outside the shared schemas, a type JSON schema hasn't."""
    if schema is True:
        return "unknown"
    if schema is False:
        return "never"
    if not isinstance(schema, dict):
        raise ValueError(f"a schema is an object or true or false, not {schema!r}")
    used = [k for k in REFUSED if k in schema]
    if used:
        raise ValueError(f"{used[0]} can't be typed here: {json.dumps(schema)[:120]}")
    if "$ref" in schema:
        ref = str(schema["$ref"])
        if not ref.startswith(SHARED) or "/" in ref[len(SHARED) :]:
            raise ValueError(f"a $ref names a schema under {SHARED}, not {ref}")
        return ref[len(SHARED) :]
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"]) or "never"
    kinds = schema.get("type")
    if kinds is None:
        kinds = "object" if "properties" in schema else None
    if kinds is None:
        return "unknown"
    names = kinds if isinstance(kinds, list) else [kinds]
    out: list[str] = []
    for kind in names:
        t = one(kind, schema, pad)
        if t not in out:
            out.append(t)
    return " | ".join(out)


def one(kind: str, schema: dict[str, Any], pad: str) -> str:
    if kind in ("string", "boolean", "null"):
        return kind
    if kind in ("number", "integer"):
        return "number"
    if kind == "array":
        return array(ts(schema["items"], pad)) if "items" in schema else "unknown[]"
    if kind == "object":
        return obj(schema, pad)
    raise ValueError(f"{kind!r} isn't a JSON schema type")


def obj(schema: dict[str, Any], pad: str) -> str:
    props: dict[str, Any] = schema.get("properties") or {}
    more = schema.get("additionalProperties")
    if not props:
        if isinstance(more, dict):
            return f"Record<string, {ts(more, pad)}>"
        return "Record<string, never>" if more is False else "Record<string, unknown>"
    need = set(schema.get("required") or [])
    inner = pad + "  "
    lines = ["{"]
    for name, sub in props.items():
        lines += doc(sub.get("description") if isinstance(sub, dict) else None, inner)
        mark = "" if name in need else "?"
        lines.append(f"{inner}{key(name)}{mark}: {ts(sub, inner)};")
    if more is True or isinstance(more, dict):
        # what isn't named may hold anything: a named field keeps its own type
        lines.append(f"{inner}[field: string]: unknown;")
    lines.append(f"{pad}}}")
    return "\n".join(lines)


def params(found: list[dict[str, Any]], pad: str) -> str:
    """The parameters of one place (path or query) as an object type."""
    inner = pad + "  "
    lines = ["{"]
    for p in found:
        lines += doc(p.get("description"), inner)
        mark = "" if p.get("required") else "?"
        lines.append(f"{inner}{key(p['name'])}{mark}: {ts(p.get('schema'), inner)};")
    lines.append(f"{pad}}}")
    return "\n".join(lines)


def answer(op: dict[str, Any]) -> tuple[str, str | None]:
    """The type of the operation's answer, and a note when it isn't JSON."""
    for status in ("200", "201"):
        got = op.get("responses", {}).get(status)
        if not got:
            continue
        content = got.get("content") or {}
        if JSON in content:
            return ts(content[JSON].get("schema"), "  "), None
        if content:
            return "unknown", f"the answer is {', '.join(content)}, not JSON"
        return "null", None
    return "unknown", None


def operation(path: str, method: str, op: dict[str, Any], shared: list[dict[str, Any]]) -> str:
    name = pascal(op["operationId"])
    every = shared + op.get("parameters", [])
    in_path = [p for p in every if p.get("in") == "path"]
    in_query = [p for p in every if p.get("in") == "query"]
    head = f"{method.upper()} {path}"
    scope = op.get("x-scope")
    head += f" ({scope} token)" if scope else " (no token)"
    head += f": {op.get('summary', '')}".rstrip(": ")
    refusals = op.get("x-refusals") or []
    if refusals:
        head += f". Refusal codes: {', '.join(refusals)}"
    lines = doc(head, "")
    lines.append(f"export interface {name} {{")
    if in_path:
        lines.append(f"  params: {params(in_path, '  ')};")
    if in_query:
        mark = "" if any(p.get("required") for p in in_query) else "?"
        lines.append(f"  query{mark}: {params(in_query, '  ')};")
    body = op.get("requestBody")
    if body:
        schema = (body.get("content") or {}).get(JSON, {}).get("schema")
        mark = "" if body.get("required") else "?"
        lines.append(f"  body{mark}: {ts(schema, '  ')};")
    said, note = answer(op)
    lines += doc(note, "  ")
    lines.append(f"  answer: {said};")
    lines.append("}")
    return "\n".join(lines)


def refs(node: Any) -> Any:
    """Every $ref in ``node``, examples left out (they are data, not schemas)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                yield v
            elif k not in ("example", "examples"):
                yield from refs(v)
    elif isinstance(node, list):
        for v in node:
            yield from refs(v)


def types_ts(spec: dict[str, Any]) -> str:
    """The whole file for the API's description ``spec``; a ValueError for what can't be typed."""
    parts = [HEAD.rstrip("\n")]
    shared = spec.get("components", {}).get("schemas") or {}
    for ref in refs(spec):
        if not ref.startswith(SHARED) or ref[len(SHARED) :] not in shared:
            raise ValueError(f"a $ref names a schema under {SHARED}, and {ref} isn't one")
    for name, schema in shared.items():
        parts.append(
            "\n".join([*doc(schema.get("description"), ""), f"export type {name} = {ts(schema)};"])
        )
    table: list[str] = []
    seen: dict[str, str] = {}
    for path, item in spec.get("paths", {}).items():
        shared = item.get("parameters", [])
        row: list[str] = []
        for method in METHODS:
            op = item.get(method)
            if not op:
                continue
            name = pascal(op["operationId"])
            if name in seen:
                raise ValueError(f"{op['operationId']} and {seen[name]} make the same type name")
            seen[name] = op["operationId"]
            parts.append(operation(path, method, op, shared))
            row.append(f"{method.upper()}: {name}")
        table.append(f"  {json.dumps(path)}: {{ {'; '.join(row)} }};")
    parts.append(
        "/** Every /api/v1 operation, by its path as the description writes it and its method. */\n"
        "export interface V1 {\n" + "\n".join(table) + "\n}"
    )
    return "\n\n".join(parts) + "\n"


def main(argv: list[str]) -> int:
    check = argv[1:] == ["--check"]
    if argv[1:] and not check:
        print(__doc__, file=sys.stderr)
        return 1
    made = types_ts(json.loads((ROOT / OPENAPI).read_text()))
    target = ROOT / TYPES
    if check:
        if not target.is_file() or target.read_text() != made:
            print(f"{TYPES} is out of date: python3 scripts/openapi_types.py", file=sys.stderr)
            return 1
        return 0
    target.write_text(made)
    print(f"wrote {TYPES}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
