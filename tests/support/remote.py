# SPDX-License-Identifier: Apache-2.0
"""Another machine for the tests: a line it sends, and when."""

NOW = 1_795_010_600.0
EVENT = {
    "type": "utterance",
    "version": 1,
    "id": 4182,
    "node": {"name": "kitchen-mac", "url": "http://kitchen-mac.local:8766"},
    "station": {"id": "tsf", "name": "TSF", "language": "pt-PT"},
    "time": "2026-11-26T14:03:12Z",
    "t_start": NOW - 8,
    "duration": 6.2,
    "language": "pt-PT",
    "text": "A circulação na ponte está cortada.",
    "translations": {"en": "Traffic on the bridge is closed."},
    "flags": ["lang:es"],
    "rules": ["roads"],
}
