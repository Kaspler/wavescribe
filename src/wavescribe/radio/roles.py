# SPDX-License-Identifier: Apache-2.0
"""What each receiver is for: ``look`` (looking around), ``stations`` (writing stations) or
``both``. A preference, not a wall: a look around takes the free receivers set to look (or to
both) when there is one, and uses whatever is free when there is none, saying so; a receiver set
to look can still be given a station; changing a role stops nothing by itself.

Kept per receiver in ``config/ui.toml`` (``[radio.receiver.<id>] role``), beside its antenna;
``radio.plan.role`` reads it from here. Unset, the default: with several receivers, one that
carries stations of its own writes stations, and the others (and a lone receiver) do both, so a
look around takes every idle receiver and a plan may move one, as before roles. The order
the receivers are set up in is also the order the page colours them in (``colour_order``), so
the first run and the Radio tab agree."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from wavescribe.log import event
from wavescribe.refusal import Refusal

if TYPE_CHECKING:
    from wavescribe.app import App

log = logging.getLogger(__name__)

ROLES = ("look", "stations", "both")
LOOKS = frozenset({"look", "both"})  # the roles a look around prefers


class RoleError(Refusal):
    """A role that can't be set; ``code`` names why."""


def _stored(app: App) -> dict[str, str]:
    receivers = (app.settings.get("radio") or {}).get("receiver") or {}
    return {
        rid: t["role"]
        for rid, t in receivers.items()
        if isinstance(t, dict) and t.get("role") in ROLES
    }


def colour_order(app: App) -> list[str]:
    """The receivers in the order they are set up: the order the page colours them in."""
    return [d.id for d in app.config.devices]


def roles(app: App) -> dict[str, dict[str, Any]]:
    """Each receiver's ``role``, whether it is the default (``role_default``), and which role
    the default is (``role_when_default``), so that a chosen role equal to it can be sent as null,
    back to the default, which follows the receiver's stations as they change."""
    devices = app.config.devices
    stored = _stored(app)
    carrying = {s.receiver for s in app.config.stations if s.sdr is not None and s.receiver}
    out = {}
    for d in devices:
        default = "stations" if len(devices) > 1 and d.id in carrying else "both"
        out[d.id] = {
            "role": stored.get(d.id, default),
            "role_default": d.id not in stored,
            "role_when_default": default,
        }
    return out


def set_role(app: App, device_id: str, role: object) -> dict[str, Any]:
    """Set what receiver ``device_id`` is for, or None to go back to the default
    (``POST /api/manage/receivers/<id>/role``). Nothing is stopped, retuned or restarted."""
    if all(d.id != device_id for d in app.config.devices):
        raise RoleError(f"There is no receiver {device_id!r}.", "unknown_receiver")
    if role is not None and role not in ROLES:
        raise RoleError(
            f"A receiver's role is one of {', '.join(ROLES)}, or null for the default.", "bad_role"
        )

    def mutate(d: dict[str, Any]) -> None:
        receivers = d.setdefault("radio", {}).setdefault("receiver", {})
        if role is None:
            receivers.get(device_id, {}).pop("role", None)
        else:
            receivers.setdefault(device_id, {})["role"] = role

    app.settings.update(mutate)
    event(log, "receiver_role", receiver=device_id, role=role)
    return {"id": device_id, **roles(app)[device_id], "colour_order": colour_order(app)}


def prefer_for_look(app: App, free: list[Any], held: set[str]) -> tuple[list[Any], bool]:
    """The free receivers a look around takes: those set to look (or both) when one of them is
    free or already held by the look (``held``); else every free one, and True to say so."""
    r = roles(app)
    looks = {rid for rid, v in r.items() if v["role"] in LOOKS}
    if looks & ({d.id for d in free} | held):
        return [d for d in free if d.id in looks], False
    return free, bool(free)
