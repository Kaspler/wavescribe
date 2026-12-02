# SPDX-License-Identifier: Apache-2.0
"""The API description (OpenAPI 3.1), made from the route table: never written by hand.

``GET /api/v1/openapi.json`` serves it, and docs/openapi.json is the same document, committed;
a test fails when they differ. Make the file again after changing a route::

    uv run python -m wavescribe.web.v1 > docs/openapi.json
"""

from __future__ import annotations

import json
import re
from typing import Any

from wavescribe.web.v1.table import PREFIX, REFUSAL, ROUTES, Call, Route, obj, route, s

TITLE = "Wavescribe API"
INTRO = (
    "The API for programs and agents (docs/API.md). Every request but this description's "
    "carries a token as `Authorization: Bearer <token>`, but the page's own: one from the "
    "Wavescribe machine, not through a proxy, with the header `X-Wavescribe: 1` and no token, "
    "is given admin and everything kept; where the page's reads need no token, one with no "
    "token reads what was said, as a read token from another machine does. `x-scope` on each "
    "operation is the scope it needs (read, control or admin). A refusal is `{error, code}`."
)
REFUSAL_REF = {"$ref": "#/components/schemas/Refusal"}


def _prose(text: str) -> str:
    """A docstring as Markdown: paragraphs joined, ``code`` as `code`."""
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text.strip())]
    return "\n\n".join(p for p in paragraphs if p).replace("``", "`")


def operation(r: Route) -> dict[str, Any]:
    params: list[dict[str, Any]] = [
        {"name": name, "in": "path", "required": True, "schema": r.path_schema(name)}
        for name in re.findall(r"\{(\w+)\}", r.path)
    ]
    params += [
        {
            "name": p.name,
            "in": "query",
            "required": p.required,
            "description": p.description,
            "schema": p.schema,
            **({"style": "form", "explode": False} if p.schema.get("type") == "array" else {}),
        }
        for p in r.params
    ]
    if r.stream:
        content = {r.stream: {"schema": r.response, "example": r.example}}
    else:
        content = {"application/json": {"schema": r.response, "example": r.example}}
    description = _prose(r.description)
    if r.refusals:
        codes = ", ".join(f"`{c}`" for c in r.refusals)
        description = f"{description}\n\nRefusal codes: {codes}.".strip()
    op: dict[str, Any] = {
        "operationId": r.name,
        "summary": r.summary,
        "tags": [r.tag],
        "x-scope": r.scope,
        "security": [{"bearer": []}] if r.scope else [],
        "responses": {
            str(r.status): {"description": r.summary, "content": content},
            "default": {
                "description": "a refusal (docs/API.md#refusals)",
                "content": {"application/json": {"schema": REFUSAL_REF}},
            },
        },
    }
    if description:
        op["description"] = description
    if params:
        op["parameters"] = params
    if r.refusals:
        op["x-refusals"] = list(r.refusals)
    if r.wait_s:
        op["x-wait-s"] = r.wait_s
    if r.core:
        op["x-core"] = True
    if r.body is not None:
        op["requestBody"] = {
            "required": bool(r.body.get("required")),
            "content": {"application/json": {"schema": r.body}},
        }
    return op


def document() -> dict[str, Any]:
    paths: dict[str, dict[str, Any]] = {}
    for r in ROUTES:
        paths.setdefault(f"{PREFIX}{r.path}", {})[r.method.lower()] = operation(r)
    return {
        "openapi": "3.1.0",
        "info": {"title": TITLE, "version": "1", "description": INTRO},
        "servers": [{"url": "http://localhost:8765"}],
        "tags": [{"name": t} for t in dict.fromkeys(r.tag for r in ROUTES)],
        "paths": paths,
        "components": {
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "schemas": {"Refusal": REFUSAL},
        },
    }


def text() -> str:
    """The document as docs/openapi.json holds it."""
    return json.dumps(document(), indent=2, ensure_ascii=False) + "\n"


@route(
    "GET",
    "/openapi.json",
    name="get_openapi",
    scope=None,
    tag="api",
    summary="This API's description (OpenAPI 3.1), made from its route table; no token needed",
    response=obj(["openapi", "info", "paths"], openapi=s(), info=obj(), paths=obj()),
    example={"openapi": "3.1.0", "info": {"title": TITLE, "version": "1"}, "paths": {}},
)
def _openapi(call: Call) -> Any:
    return document()
