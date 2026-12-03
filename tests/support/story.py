# SPDX-License-Identifier: Apache-2.0
"""A made-up story for the story fixture (tests/story_fixture.py): the one its tests and the page
flows tell."""

from __future__ import annotations

from typing import Any

STORY: dict[str, Any] = {
    "start": "2026-12-02T09:30:00",
    "stations": {
        "fjordlys": {"name": "Radio Fjordlys", "ps": "FJORDLYS", "lang": "da", "source": "radio"},
        "pineta": {"name": "Radio Pineta", "lang": "it", "source": "internet"},
    },
    "lines": [
        {
            "id": "e-1",
            "at_s": -1200,
            "station": "fjordlys",
            "text": "Færgen sejler en time senere i eftermiddag.",
            "translations": {"en": "The ferry sails an hour later this afternoon."},
        },
        {
            "id": "e-2",
            "at_s": -600,
            "station": "pineta",
            "text": "Il mercato si sposta in piazza domani.",
            "translations": {"en": "The market moves to the square tomorrow."},
        },
        {
            "id": "l-1",
            "at_s": 0.5,
            "station": "fjordlys",
            "text": "Broen ved havnen er lukket i dag.",
            "translations": {"en": "The bridge by the harbour is closed today."},
        },
        {
            "id": "l-2",
            "at_s": 1.5,
            "station": "pineta",
            "text": "Stasera concerto gratuito in piazza.",
            "translations": {"en": "A free concert in the square tonight."},
        },
    ],
    "rules": [{"id": "bridge-closed", "words": ["lukket"], "languages": ["da"]}],
    "alert": {"line": "l-1"},
    "described_rules": [
        {"id": "ferry", "text": "Tell me when the ferry times change.", "matches": ["e-1"]}
    ],
    "summary": {
        "at_s": -300,
        "points": [
            {"text": "The ferry sails an hour later this afternoon.", "lines": ["e-1"]},
            {"text": "The market moves to the square tomorrow.", "lines": ["e-2"]},
        ],
    },
    "ask": [
        {
            "question": "What did they say about the ferry?",
            "answer": "It sails an hour later this afternoon.",
            "sources": ["e-1"],
        }
    ],
    "suggest": {"da": ["lukket", "omkørsel"]},
    "scenes": {
        "fresh": {"home": "fresh"},
        "one": {
            "receivers": {"a": {"antenna": "dipole", "size_cm": 75}},
            "memory_gb": 16,
            "free_gb": 80,
        },
    },
}
