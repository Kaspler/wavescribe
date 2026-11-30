# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: the API for programs and agents, made from one route table (docs/API.md).

``table`` holds the table and serves it; each module after it adds its routes. ``parity``
says which of the page's routes the API stands for.
"""

from wavescribe.web.v1 import (  # noqa: F401  (their routes join the table)
    core,
    digests,
    find,
    heard,
    jobs,
    journey,
    later,
    openapi,
    plan,
    radio,
    rds,
    settings,
    terms,
    tuner,
)
from wavescribe.web.v1.table import PREFIX, ROUTES, Call, Refused, handle, route

__all__ = ["PREFIX", "ROUTES", "Call", "Refused", "handle", "route"]
