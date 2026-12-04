# SPDX-License-Identifier: Apache-2.0
"""The order of ``/api/v1``'s route table, and so of docs/openapi.json, is the one
``table.MODULES`` lists, each module's routes as its file declares them: importing the modules in
another order gives the same table."""

from __future__ import annotations

import json
import subprocess
import sys

from wavescribe.web.v1 import ROUTES
from wavescribe.web.v1.table import MODULES

# The modules imported one by one in the reverse of the table's order, without the package's
# own start (which imports them in its order): each sibling a module imports comes first.
REVERSED = """
import importlib, json, sys, types
from pathlib import Path

import wavescribe.web as web

package = types.ModuleType("wavescribe.web.v1")
package.__path__ = [str(Path(web.__file__).parent / "v1")]
sys.modules["wavescribe.web.v1"] = package
from wavescribe.web.v1 import table

for name in reversed(table.MODULES):
    importlib.import_module(f"wavescribe.web.v1.{name}")
imported = [r.key for r in table.ROUTES]
print(json.dumps([imported, [r.key for r in table.in_order(table.ROUTES)]]))
"""


def test_the_table_is_the_same_whatever_order_its_modules_load_in() -> None:
    out = subprocess.run(
        [sys.executable, "-c", REVERSED], capture_output=True, text=True, timeout=120, check=True
    )
    imported, ordered = json.loads(out.stdout.splitlines()[-1])
    assert imported != [r.key for r in ROUTES]  # the import order alone would change it
    assert ordered == [r.key for r in ROUTES]


def test_every_module_with_routes_is_listed_once() -> None:
    assert len(set(MODULES)) == len(MODULES)
    assert {r.fn.__module__.rpartition(".")[2] for r in ROUTES} == set(MODULES)
