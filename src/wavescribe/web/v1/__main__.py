# SPDX-License-Identifier: Apache-2.0
"""``python -m wavescribe.web.v1``: the API description, as docs/openapi.json holds it."""

import sys

from wavescribe.web.v1.openapi import text

sys.stdout.write(text())
