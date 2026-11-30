# SPDX-License-Identifier: Apache-2.0
"""Where a job's key for an online service or a model program is kept: never in a settings
file, an address, a log, ``doctor``'s report or any answer of the API, which says only that one
is set, where, and its last four characters when it is long enough to spare them.

- **macOS Keychain** (the default on a Mac): a generic password, service ``Wavescribe model
  key``, account ``<job>@<host>``, so a key works only for the host it was entered for. Written
  and read with the system's own ``security`` tool, the key given on its standard input, never
  as an argument another program could see.
- **A file** (``WAVESCRIBE_KEY_STORE=file``, or where there is no Keychain): ``config/keys/
  <job>.key`` in Wavescribe's folder, readable by its owner only (0600); one that others can
  read is refused. Its first line is the host, its second the key.
- **The environment**: ``WAVESCRIBE_KEY_<JOB>`` (``WAVESCRIBE_KEY_ASSISTANT``), read once when
  Wavescribe starts and taken out of the environment, so no program it starts inherits it. It is
  for the address in ``[jobs.<job>]``, and can't be forgotten from the page.
"""

from __future__ import annotations

import os
import secrets
import stat
import subprocess
import sys
import threading
from pathlib import Path
from typing import Protocol

SERVICE = "Wavescribe model key"
STORE_ENV = "WAVESCRIBE_KEY_STORE"
ENV_PREFIX = "WAVESCRIBE_KEY_"
KEY_MAX = 512
BAD_CHARS = set("'\"\\`$")


class KeyError_(ValueError):
    """A key that can't be kept as given, said in plain words (never the key itself)."""


def check_key(key: object) -> str:
    if not isinstance(key, str) or not key.strip():
        raise KeyError_("the key is empty")
    key = key.strip()
    if len(key) > KEY_MAX:
        raise KeyError_(f"the key is longer than {KEY_MAX} characters")
    if any(c.isspace() or not c.isprintable() or c in BAD_CHARS or ord(c) > 126 for c in key):
        raise KeyError_("the key has a space, a quote or a character a key doesn't have")
    return key


def check_host(host: str) -> str:
    """The host a key is kept for: a host name, or an IPv4 or IPv6 address, as an address's host
    reads. Nothing else, so it can't end the Keychain's quoted word or the key file's line."""
    if not host or not all(c.isalnum() or c in "._:%-" for c in host):
        raise KeyError_("the address's host has a character a host name doesn't have; give the "
                        "job its address again")  # fmt: skip
    return host


def shown(key: str) -> str | None:
    """What may be shown of a key: its last four characters when it is long enough."""
    return key[-4:] if len(key) >= 16 else None


class Backend(Protocol):
    name: str

    def get(self, job: str, host: str) -> str | None: ...
    def set(self, job: str, host: str, key: str) -> None: ...
    def forget(self, job: str, host: str) -> None: ...


class Keychain:
    """The macOS Keychain, through ``/usr/bin/security``."""

    name = "keychain"

    def __init__(self, tool: str = "/usr/bin/security") -> None:
        self.tool = tool

    @staticmethod
    def available() -> bool:
        return sys.platform == "darwin" and Path("/usr/bin/security").exists()

    def get(self, job: str, host: str) -> str | None:
        r = subprocess.run([self.tool, "find-generic-password", "-s", SERVICE, "-a",
                            f"{job}@{host}", "-w"], capture_output=True, text=True,
                           timeout=10)  # fmt: skip
        if r.returncode != 0:
            return None
        key = r.stdout.strip()
        return key or None

    def set(self, job: str, host: str, key: str) -> None:
        # -U replaces one already kept for this job and host. The key (check_key) and the host
        # (check_host) hold no quote, backslash or space, so neither can end its quoted word.
        check_host(host)
        command = f"add-generic-password -U -s '{SERVICE}' -a '{job}@{host}' -w '{key}'\n"
        r = subprocess.run([self.tool, "-i"], input=command, capture_output=True, text=True,
                           timeout=10)  # fmt: skip
        if r.returncode != 0 or "error" in r.stderr.lower():
            raise KeyError_("the Keychain didn't keep the key (security add-generic-password "
                            "failed)")  # fmt: skip

    def forget(self, job: str, host: str) -> None:
        subprocess.run([self.tool, "delete-generic-password", "-s", SERVICE, "-a",
                        f"{job}@{host}"], capture_output=True, timeout=10)  # fmt: skip


class KeyFile:
    """``config/keys/<job>.key``, owner-only."""

    name = "file"

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def path(self, job: str) -> Path:
        return self.folder / f"{job}.key"

    def get(self, job: str, host: str) -> str | None:
        p = self.path(job)
        if not p.exists():
            return None
        if stat.S_IMODE(p.stat().st_mode) & 0o077:
            raise KeyError_(f"{p} can be read by others: make it readable by you only "
                            f"(chmod 600 {p})")  # fmt: skip
        lines = p.read_text().splitlines()
        if len(lines) < 2 or lines[0].strip() != host:
            return None
        return lines[1].strip() or None

    def set(self, job: str, host: str, key: str) -> None:
        """Written to a new owner-only file that no link can stand in for (``O_EXCL`` and
        ``O_NOFOLLOW``: a file or link already there is refused), then moved over the old."""
        self.folder.mkdir(parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        p = self.path(job)
        tmp = p.with_name(f".{p.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(f"{host}\n{key}\n")
            os.replace(tmp, p)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def forget(self, job: str, host: str) -> None:
        self.path(job).unlink(missing_ok=True)


def from_environment(jobs: tuple[str, ...], hosts: dict[str, str]) -> dict[str, tuple[str, str]]:
    """``WAVESCRIBE_KEY_<JOB>`` for each job, taken out of the environment as it is read, with
    the host the job had at the start (``hosts``): the key goes to that host only. A job with no
    address at the start gets none from the environment."""
    out = {}
    for job in jobs:
        value = os.environ.pop(f"{ENV_PREFIX}{job.upper()}", None)
        if value and value.strip() and hosts.get(job):
            out[job] = (hosts[job], value.strip())
    return out


class KeyStore:
    """A job's key: written where it is kept (``backend``), read from there, else from the
    environment as it was at the start, for the host the job had then (another address has no
    key until one is kept for it)."""

    def __init__(self, backend: Backend,
                 environment: dict[str, tuple[str, str]] | None = None) -> None:  # fmt: skip
        self.backend = backend
        self._env = dict(environment or {})
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str], str | None] = {}

    @classmethod
    def default(cls, config_dir: Path, jobs: tuple[str, ...],
                hosts: dict[str, str] | None = None) -> KeyStore:  # fmt: skip
        env = from_environment(jobs, hosts or {})
        if os.environ.get(STORE_ENV, "").lower() != "file" and Keychain.available():
            return cls(Keychain(), env)
        return cls(KeyFile(Path(config_dir) / "keys"), env)

    def _from_env(self, job: str, host: str) -> str | None:
        kept = self._env.get(job)
        return kept[1] if kept is not None and host and kept[0] == host else None

    def get(self, job: str, host: str) -> str | None:
        with self._lock:
            if (job, host) not in self._cache:
                self._cache[job, host] = self.backend.get(job, host)
            key = self._cache[job, host]
        return key or self._from_env(job, host)

    def set(self, job: str, host: str, key: str) -> None:
        key = check_key(key)
        if not host:
            raise KeyError_("give the job an address first: a key is kept for its host")
        check_host(host)
        with self._lock:
            self.backend.set(job, host, key)
            self._cache = {k: v for k, v in self._cache.items() if k[0] != job}
            self._cache[job, host] = key

    def forget(self, job: str, host: str) -> None:
        with self._lock:
            self.backend.forget(job, host)
            self._cache = {k: v for k, v in self._cache.items() if k[0] != job}

    def status(self, job: str, host: str) -> dict[str, object] | None:
        """``{"where", "ends"}`` for the key this job would send to ``host``, or None."""
        try:
            kept = self.get(job, host) if host else None
        except KeyError_ as e:
            return {"where": self.backend.name, "ends": None, "error": str(e)}
        if kept is None:
            return None
        with self._lock:
            own = self._cache.get((job, host))
        where = self.backend.name if own else "environment"
        return {"where": where, "ends": shown(kept)}
