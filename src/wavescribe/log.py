# SPDX-License-Identifier: Apache-2.0
"""Structured logging: human-readable on stderr, JSON lines in a size-capped rotating file.

Pipeline stages log an ``event`` with timing fields. The JSON log is how we prove the latency
and capacity targets. Both name a receiver by its id, never by its dongle's serial (``masked``).
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import re
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from wavescribe.units import MB

LOG_FILE_MAX_BYTES = 10 * MB
LOG_FILE_BACKUPS = 5  # disk use is capped at 60 MB
# Held while descriptor 2 points elsewhere for a moment (native_stderr) or is moved to a new file
# (service.rotate_open_log), so neither puts back a descriptor the other has just replaced.
FD_LOCK = threading.RLock()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": round(record.created, 3),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": masked_text(record.getMessage()),
        }
        fields = getattr(record, "fields", None)
        if fields:
            entry.update(masked(fields))
        if record.exc_info:
            entry["exc"] = masked_text(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


# How the rtl tools list a dongle's serial; one masked already ("…1234") stays as it is.
_SN = re.compile(r"(SN:\s*)([^\s…]\S*)")


def masked(fields: dict[str, Any]) -> dict[str, Any]:
    """An event's fields as both logs write them, since people paste either anywhere: a
    receiver is named by its id (``device``), never by its serial; a serial without a receiver
    to name it by shows its last digits only (``masked_serial``), as does one an rtl tool's
    words list (``masked_text``), in any text field. The event's own fields are left as they
    are, for the other handlers."""
    out = dict(fields)
    if "serial" in out:
        serial = str(out.pop("serial"))
        if "device" not in out:
            out["serial"] = _masked_serial(serial)
    return {k: _masked_value(v) for k, v in out.items()}


def masked_text(text: str) -> str:
    """Text with each serial an rtl tool lists ("SN: 00001234") down to its last digits."""
    return _SN.sub(lambda m: m[1] + _masked_serial(m[2]), text)


def _masked_value(value: Any) -> Any:
    if isinstance(value, str):
        return masked_text(value)
    if isinstance(value, dict):
        return {k: _masked_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_masked_value(v) for v in value]
    if type(value) is tuple:
        return tuple(_masked_value(v) for v in value)
    return value


def _masked_serial(serial: str) -> str:
    from wavescribe.radio.words import masked_serial

    return masked_serial(serial)


# A field's value goes bare while it reads back as one word; anything else (a space, a quote,
# an equals sign, a line break, nothing at all) is quoted as JSON quotes a string, so a line
# split back into its key=value pairs gives every value whole, and no value can pass for
# another field or another line.
_BARE = re.compile(r'[^\s"=\\]+')


def field_text(value: Any) -> str:
    """A field's value as the terminal's line writes it after ``key=``."""
    text = str(value)
    return text if _BARE.fullmatch(text) else json.dumps(text, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    """A line per event for the terminal, masked as the JSON log is (``masked``)."""

    def format(self, record: logging.LogRecord) -> str:
        stamp = time.strftime("%H:%M:%S", time.localtime(record.created))
        text = f"{stamp} {record.levelname.lower():7} {record.name}: {record.getMessage()}"
        fields = masked(getattr(record, "fields", None) or {})
        if fields:
            text += " " + " ".join(f"{k}={field_text(v)}" for k, v in fields.items())
        text = masked_text(text)  # the message, and what a field's own text shows
        if record.exc_info:
            text += "\n" + masked_text(self.formatException(record.exc_info))
        return text


LOG_FILE_FAILED = (
    "The log file can't be written: its disk may be full or unplugged. What happens is still "
    "shown here."
)


class _FileHandler(logging.handlers.RotatingFileHandler):
    """The log file. A line that can't be written (a full disk, one unplugged) is said once on
    the terminal, not with a traceback for each line; said again only after a line went in."""

    failing = False

    def emit(self, record: logging.LogRecord) -> None:
        self._failed = False
        super().emit(record)  # calls handleError when the write fails
        if not self._failed:
            self.failing = False

    def handleError(self, record: logging.LogRecord) -> None:
        self._failed = True
        if not self.failing:
            self.failing = True
            with suppress(OSError, ValueError):  # nowhere to say it either; logging never raises
                print(LOG_FILE_FAILED, file=sys.stderr, flush=True)


def setup_logging(log_dir: Path | None, *, console_level: int = logging.WARNING) -> None:
    root = logging.getLogger("wavescribe")
    root.setLevel(logging.DEBUG)
    root.handlers.clear()
    root.propagate = False
    _quiet_libraries(verbose=console_level <= logging.INFO)

    console = logging.StreamHandler()
    console.setLevel(console_level)
    console.setFormatter(ConsoleFormatter())
    root.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = _FileHandler(
            log_dir / "wavescribe.jsonl",
            maxBytes=LOG_FILE_MAX_BYTES,
            backupCount=LOG_FILE_BACKUPS,
            encoding="utf-8",
        )
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(JsonFormatter())
        root.addHandler(file_handler)


_USER_TRANSFORMERS = os.environ.get("TRANSFORMERS_VERBOSITY")  # set before Wavescribe started


def _quiet_libraries(*, verbose: bool) -> None:
    """Libraries that print their own notes past this logger show them on the terminal only
    with -v: transformers, as it loads a tokenizer, says it ignores a setting of it, and that
    it found no PyTorch (none is needed). Errors still show. A verbosity the user set stays."""
    if _USER_TRANSFORMERS:
        return
    level = "warning" if verbose else "error"
    os.environ["TRANSFORMERS_VERBOSITY"] = level  # read when transformers is first imported
    if "transformers" in sys.modules:
        logging.getLogger("transformers").setLevel(level.upper())


@contextmanager
def native_stderr(logger: logging.Logger, noise: tuple[str, ...]) -> Iterator[None]:
    """What C and C++ libraries write to file descriptor 2 while this runs (past Python, so no
    logger can catch it), read back: lines with any of ``noise`` in them go to ``logger`` at
    debug, the rest to stderr as they were. LiteRT says it created its XNNPACK delegate each
    time it opens a model. Anything else written to stderr meanwhile comes out at the end."""
    with FD_LOCK, tempfile.TemporaryFile() as caught:
        sys.stderr.flush()
        saved = os.dup(2)
        os.dup2(caught.fileno(), 2)
        try:
            yield
        finally:
            sys.stderr.flush()
            os.dup2(saved, 2)
            os.close(saved)
            caught.seek(0)
            text = caught.read().decode(errors="replace")
    for line in text.splitlines():
        if any(n in line for n in noise):
            logger.debug("native: %s", line)
        elif line.strip():
            sys.stderr.write(line + "\n")
    sys.stderr.flush()


def event(logger: logging.Logger, name: str, level: int = logging.INFO, **fields: Any) -> None:
    """Log a structured event; ``fields`` become top-level keys in the JSON log."""
    logger.log(level, name, extra={"fields": fields})
