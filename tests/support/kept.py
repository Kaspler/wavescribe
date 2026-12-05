# SPDX-License-Identifier: Apache-2.0
"""What the app keeps, for the tests: a line kept as heard a minute ago on a station of a kind, an
alert on it, and a line as another machine pushes it."""

import time

from wavescribe.store import Store


def kept(
    store: Store, station_id: str, text: str, privacy: str = "broadcast", ago: float = 60
) -> int:
    """An utterance in the store as if heard ``ago`` seconds ago on a station of that class."""
    import dataclasses

    from tests.support.pipeline import result

    r = result(station_id, text, time.time() - ago)
    r.station = dataclasses.replace(r.station, privacy=privacy)
    segment_id = store.add_transcript(r)
    assert segment_id is not None
    return segment_id


def alert_on(
    store: Store, station_id: str, quote: str, segment_id: int, privacy: list[str], ago: float = 0
):
    from wavescribe.alerts import Alert

    now = time.time() - ago
    alert = Alert(
        "water",
        "high",
        [station_id],
        "pt-PT",
        quote,
        ["água"],
        now,
        now,
        segment_ids=[segment_id],
        privacy=privacy,
    )
    store.add_alert(alert)
    return alert


def heard(station: str, text: str = "Olá", **more) -> dict:
    """An utterance event as another machine pushes it."""
    return {
        "type": "utterance",
        "station": {"id": station, "name": station.upper(), "language": "pt-PT"},
        "t_start": time.time(),
        "duration": 2.0,
        "language": "pt-PT",
        "text": text,
        **more,
    }
