# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: the API for programs and agents, made from one route table (docs/API.md).

``table`` holds the table and serves it; each module it lists (``table.MODULES``) adds its
routes, put in that order whatever order they were imported in. ``parity`` says which of the
page's routes the API stands for.
"""

import importlib

from wavescribe.web.v1.table import MODULES, PREFIX, ROUTES, Call, Refused, handle, in_order, route

for _name in MODULES:  # their routes join the table
    importlib.import_module(f"{__name__}.{_name}")
ROUTES[:] = in_order(ROUTES)

__all__ = ["PREFIX", "ROUTES", "Call", "Refused", "handle", "route"]
