# SPDX-License-Identifier: Apache-2.0
"""A job's source as the person set it (``[jobs.<job>]`` in config/ui.toml), checked.

    [jobs.assistant]
    source = "program"                       # built_in (the default), program or online
    address = "http://127.0.0.1:11434/v1"    # the base the requests go under
    model = "qwen3:8b"                       # as the program or service names it
    program = "ollama"                       # its row in programs.toml, or "generic"
    mine = false                             # another computer of theirs, on their network
    plain_http = false                       # plain http to another computer, on their network
    fallback = "built_in"                    # when it fails: built_in, or none

The key is never here (``keys.py``).

One gate for everything that isn't this Mac (``JobSource.leaves``): broadcast radio, and
another kind only where the person turned it on and confirmed it may leave (``send_out``),
whatever the source says. ``mine`` is accepted only for an address on the person's own network
(``is_private``) and changes only the wording ("another computer of yours" rather than
"online"), never what may be sent. A model the program runs elsewhere (``remote``: an Ollama
cloud model) is online.
"""

from __future__ import annotations

import ipaddress
import re
import urllib.parse
from dataclasses import asdict, dataclass
from typing import Any

from wavescribe import platform
from wavescribe.outside import JOBS, SOURCES

FALLBACKS = ("built_in", "none")
KEYS = ("source", "address", "model", "program", "mine", "plain_http", "fallback")
MODEL_MAX = 200
# The person's own network: private IPv4 (RFC 1918), IPv6 unique local, link-local.
PRIVATE_NETS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "fc00::/7",
        "fe80::/10",
    )
)
# Inside those ranges, never "the person's network": cloud machines' own metadata services.
NOT_PRIVATE = frozenset(ipaddress.ip_address(a) for a in ("169.254.169.254", "fd00:ec2::254"))
# A model a program forwards to its maker's servers, by its name (Ollama: gemma4:cloud,
# gpt-oss:120b-cloud); the program's own list says so too (``Assistant``, ``programs.py``).
CLOUD_NAME = re.compile(r"(?:^|[:\-])cloud$", re.IGNORECASE)


class SourceError(ValueError):
    """A job's source that can't be used as written, said in plain words."""


@dataclass(frozen=True)
class JobSource:
    job: str
    source: str = "built_in"
    address: str = ""
    model: str = ""
    program: str = "generic"
    mine: bool = False
    plain_http: bool = False
    fallback: str = "built_in"
    remote: bool = False  # the program runs the model elsewhere (an Ollama cloud model)

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self.address).hostname or "" if self.address else ""

    @property
    def loopback(self) -> bool:
        return bool(self.address) and is_loopback(self.host)

    @property
    def leaves(self) -> bool:
        """What it is sent leaves this Mac: everything but the built-in model and a program on
        this Mac that runs the model here. An online source leaves even at an address on this
        Mac (a program passing requests on). Then only what may go online is sent."""
        if self.source == "built_in":
            return False
        return self.source == "online" or self.remote or not self.loopback

    @property
    def where(self) -> str:
        """Where it runs, as the person is told: ``built_in``, ``program`` (on this Mac, or
        another computer of theirs on their network) or ``online``. Only the wording: what may
        be sent is ``leaves``."""
        if self.source == "built_in":
            return "built_in"
        if self.remote:
            return "online"
        if self.source == "program" and (self.loopback or (self.mine and is_private(self.host))):
            return "program"
        return "online"

    @property
    def online(self) -> bool:
        return self.where == "online"

    @property
    def plain(self) -> bool:
        """Plain http to another computer: no key goes with it (``client.py``)."""
        return urllib.parse.urlsplit(self.address).scheme == "http" and not self.loopback

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("job")
        d.pop("remote")
        return d


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


# Where an answer was made, kept with it (an answer read a week later says where it was made,
# not where the assistant runs now): an id and its words, never an address or a key. The words
# call the machine what it is (``platform.MACHINE``); the ids stay as they are.
PLACES = {
    "built_in": "on this {machine}",
    "this_mac": "in a model program on this {machine}",
    "own_computer": "on another computer of yours",
    "online": "online",
}
LEAVING = frozenset({"own_computer", "online"})


def place_of(src: JobSource) -> str:
    """Where ``src`` runs, as an id of ``PLACES``."""
    if src.source == "built_in":
        return "built_in"
    if not src.leaves:
        return "this_mac"
    return "own_computer" if src.where == "program" else "online"


def place_fields(place: str | None) -> dict[str, object]:
    """``place``, its words and whether it left this Mac, as answers carry them; None (an
    answer from before they were kept) gives nothing."""
    if place not in PLACES:
        return {}
    words = PLACES[place].format(machine=platform.MACHINE)
    return {"place": place, "place_words": words, "leaves": place in LEAVING}


def is_ip_with_dot(host: str) -> bool:
    """An IP address written with a dot at the end (``10.0.0.5.``), which some resolvers take
    as a name: refused, so what an address is never depends on how it is read."""
    name = host.strip("[]")
    if not name.endswith("."):
        return False
    try:
        ipaddress.ip_address(name.rstrip("."))
    except ValueError:
        return False
    return True


def is_private(host: str) -> bool:
    """An address on the person's own network: a private, unique-local or link-local address
    (not a cloud machine's metadata service, ``NOT_PRIVATE``), or a ``.local`` name. Not this
    Mac (``is_loopback``), and not an IP address written with a dot at the end."""
    if is_ip_with_dot(host):
        return False
    name = host.strip("[]").lower()
    if name.rstrip(".").endswith(".local") and len(name.rstrip(".")) > len(".local"):
        return True
    try:
        ip = ipaddress.ip_address(name.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip not in NOT_PRIVATE and any(ip in net for net in PRIVATE_NETS)


def is_cloud_model(model: str) -> bool:
    return bool(CLOUD_NAME.search(model.strip()))


def check_address(text: str, *, source: str, plain_http: bool) -> str:
    """A base address the requests go under, refused unless it is http:// or https:// with a
    host and nothing else (no name or password, no ?query or #fragment). Plain http is for this
    Mac, or another computer on the person's own network (``is_private``) when they say so; an
    online service always takes https."""
    if not isinstance(text, str) or not text.strip():
        raise SourceError("an address is needed, like http://127.0.0.1:11434/v1")
    text = text.strip()
    if any(c.isspace() or not c.isprintable() for c in text) or len(text) > 300:
        raise SourceError(f"{text[:80]!r} isn't a web address")
    try:
        parts = urllib.parse.urlsplit(text)
        _ = parts.port  # ValueError for one that isn't a port
    except ValueError as e:
        raise SourceError(f"{text[:80]!r} isn't a web address ({e})") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SourceError(f"{text[:80]!r} isn't an http:// or https:// address with a host")
    if parts.username is not None or parts.password is not None:
        raise SourceError("the address has a name or password in it; a key goes in its own field")
    if is_ip_with_dot(parts.hostname):
        raise SourceError("give the address without the dot after its number")
    if parts.query or parts.fragment or "?" in text or "#" in text:
        raise SourceError("the address has a ?query or #fragment: give the base it answers at")
    if parts.scheme == "http" and not is_loopback(parts.hostname):
        if source == "online":
            raise SourceError("an online service needs https://")
        if not plain_http:
            raise SourceError(
                "another computer needs https://, unless you say it is plain http on your own "
                "network (plain_http)"
            )
        if not is_private(parts.hostname):
            raise SourceError(
                "plain http is only for a computer on your own network (an address like "
                "192.168.1.20, 10.0.0.5 or fd00::5, or a name ending .local); anything else "
                "needs https://"
            )
    # The scheme as checked (urlsplit lower-cases it), so "HTTP://" counts as plain everywhere.
    return (parts.scheme + text[len(parts.scheme) :]).rstrip("/")


def check_job(job: str, raw: object, programs: set[str] | None = None) -> JobSource:
    """``[jobs.<job>]`` as written, checked: a ``JobSource``, or ``SourceError``."""
    if job not in JOBS:
        raise SourceError(f"{job!r} isn't a job ({', '.join(JOBS)})")
    if raw is None:
        return JobSource(job)
    if not isinstance(raw, dict):
        raise SourceError(f"[jobs.{job}] must be a table")
    bad = set(raw) - set(KEYS)
    if bad:
        raise SourceError(f"[jobs.{job}]: unknown keys {sorted(bad)} (known: {', '.join(KEYS)})")
    source = raw.get("source", "built_in")
    if source not in SOURCES:
        raise SourceError(f"source: one of {', '.join(SOURCES)}")
    for k in ("mine", "plain_http"):
        if not isinstance(raw.get(k, False), bool):
            raise SourceError(f"{k}: true or false")
    fallback = raw.get("fallback", "built_in")
    if fallback not in FALLBACKS:
        raise SourceError(f"fallback: one of {', '.join(FALLBACKS)}")
    program = raw.get("program", "generic")
    if not isinstance(program, str) or (programs is not None and program not in programs):
        known = ", ".join(sorted(programs or ())) or "generic"
        raise SourceError(f"program: one of {known}")
    if source == "built_in":
        return JobSource(job, fallback=fallback)
    plain = bool(raw.get("plain_http", False))
    address = check_address(raw.get("address", ""), source=source, plain_http=plain)
    model = raw.get("model", "")
    if not isinstance(model, str) or not model.strip():
        raise SourceError("a model name is needed, as the program or service names it")
    model = model.strip()
    if len(model) > MODEL_MAX or any(c.isspace() or not c.isprintable() for c in model):
        raise SourceError("the model name has a space or a control character in it, or is long")
    mine = bool(raw.get("mine", False))
    host = urllib.parse.urlsplit(address).hostname or ""
    if mine and (source != "program" or not (is_private(host) or is_loopback(host))):
        raise SourceError(
            "mine is for a model program on another computer of yours, at an address on your "
            "own network (like 192.168.1.20, 10.0.0.5, fd00::5 or a name ending .local)"
        )
    return JobSource(
        job, source, address, model, program, mine, plain, fallback, remote=is_cloud_model(model)
    )


def jobs_of(settings: dict[str, Any], programs: set[str] | None = None) -> dict[str, JobSource]:
    """Every job's source from the page's settings; one written wrong counts as built in (and
    ``errors_of`` says why), so a bad edit never stops a start."""
    raw = settings.get("jobs") or {}
    out = {}
    for job in JOBS:
        try:
            out[job] = check_job(job, raw.get(job) if isinstance(raw, dict) else None, programs)
        except SourceError:
            out[job] = JobSource(job)
    return out


def start_hosts(settings: dict[str, Any]) -> dict[str, str]:
    """Each job's host as the settings have it now: where a key from the environment may go."""
    return {job: src.host for job, src in jobs_of(settings).items() if src.host}


def errors_of(settings: dict[str, Any], programs: set[str] | None = None) -> dict[str, str]:
    raw = settings.get("jobs") or {}
    out = {}
    for job in JOBS:
        try:
            check_job(job, raw.get(job) if isinstance(raw, dict) else None, programs)
        except SourceError as e:
            out[job] = str(e)
    return out
