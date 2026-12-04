# SPDX-License-Identifier: Apache-2.0
"""Model registry: which models exist, their licences, and where they live on disk.

The tracked registry is ``models.toml`` next to this file. A user's private
``config/models.local.toml`` adds bring-your-own models (tier ``byo``: never listed by us).
Downloads happen only through ``wavescribe models fetch``; every other command runs with
``HF_HUB_OFFLINE=1``.

The licence gate (docs/LICENSING.md): default-tier models need nothing. Opt-in models need the
user's acceptance of their licence, and restricted (non-commercial) ones also an explicit
non-commercial acknowledgement, both recorded in ``data/licenses-accepted.json``. Chains skip a
model that isn't accepted, and naming one explicitly fails with the command that accepts it.

A download that stops continues where it stopped (partfiles.py): a model from a URL with a
checksum, and every file of a Hugging Face model of BIG_FILE bytes or more, which Wavescribe
downloads itself over HTTP. The library downloads the rest; a file of its own that is cut off
starts again from its beginning, because it keeps nothing of it.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from importlib import resources
from pathlib import Path
from typing import IO, Any, BinaryIO

from wavescribe import damaged, jsonsafe, modelfiles, partfiles
from wavescribe.files import write_atomic
from wavescribe.home import CONFIG_DIR, DATA_DIR
from wavescribe.httpclient import trust_store
from wavescribe.invocation import typed
from wavescribe.refusal import Refusal

log = logging.getLogger(__name__)

TIERS = ("default", "opt-in", "restricted", "byo")
MODELS_DIR_ENV = "WAVESCRIBE_MODELS_DIR"
LOCAL_MODELS_PATH = CONFIG_DIR / "models.local.toml"
# Models added from the page's online catalogue. Machine-written, and parsed like models.toml
# (tiers kept, so opt-in and restricted models still need an acceptance), unlike the
# bring-your-own file, whose entries are all tier byo.
CATALOG_MODELS_PATH = CONFIG_DIR / "models.catalog.toml"
# What a model added from the catalogue downloads: weights, settings (JSON), tokenizer and
# vocabulary files and chat templates; never code, nor weights in a format that runs code as it
# loads. Some loaders run code a repo brings when its settings name it (mlx-audio passes
# trust_remote_code=True for some families, which Wavescribe can't change): without code
# files, and with such settings refused (refuse_own_code), there is nothing for them to run.
CATALOG_FILES = ("*.safetensors", "*.npz", "*.json", "*.txt", "*.model", "*.tiktoken", "*.jinja")
# The settings in which a repo can name code of its own for the loading library (``auto_map``).
CODE_SETTINGS = (
    "config.json",
    "tokenizer_config.json",
    "preprocessor_config.json",
    "processor_config.json",
)
LEDGER_PATH = DATA_DIR / "licenses-accepted.json"
PART_SUFFIX = partfiles.SUFFIX  # a download that the next one continues (partfiles.py)
# A download that nothing continues: the library's own, and a URL model's without a checksum.
TEMP_SUFFIX = ".incomplete"
BIG_FILE = 100_000_000  # a Hugging Face file this large downloads so that a rerun continues it
# What a failed download tells the person to do. The page shows the same sentences and puts its
# own words here (downloads.py), so every such sentence uses this constant.
RETRY = "run the same command again"


class ModelError(RuntimeError):
    """A model is unknown, not installed, or unusable for the requested language."""


class LicenseError(ModelError):
    """A model's licence hasn't been accepted (opt-in and restricted tiers)."""


class ModelRefusal(Refusal, ModelError):
    """Something asked of a model that can't be done now, for a reason the person can act on,
    with a ``code`` for a program (refusal.py): ``no_room`` for its download, ``not_downloading``
    when there is no download of it to stop, ``own_model`` for removing one of their own. Still
    a ``ModelError``, so whatever catches those says it as before."""


@dataclass(frozen=True)
class ModelEntry:
    id: str
    capability: str
    backend: str
    source: str  # "hf:<repo>" or "url:<https url>"
    upstream: str
    license: str
    license_url: str
    tier: str
    gated: bool
    languages: tuple[str, ...]
    attribution: str
    revision: str | None = None
    sha256: str | None = None
    files: tuple[str, ...] | None = None
    notes: str = ""
    # Target languages the model was measured inventing content for: never used for alerts there.
    unsafe_targets: tuple[str, ...] = ()
    size_gb: float | None = None  # download (weights) size, for "will it fit" before fetching
    tested: str = ""  # what was measured, e.g. "bake-off, pt-PT: 63x real time"
    origin: str = "registry"  # registry (models.toml), catalog (added from the page), local (byo)
    # How the page names it ("Parakeet TDT 0.6B v3") and says what it does for the person, in one
    # short sentence without a full stop or a size ("Writes down speech in 25 European
    # languages"). Both optional: without them the page shows the id.
    name: str = ""
    summary: str = ""
    # Models of the same job this one does better, by its makers' word or ours, and that word
    # in one sentence for someone choosing (no full stop): the plan offers it on a Mac with room.
    stronger_than: tuple[str, ...] = ()
    stronger_why: str = ""
    # The model family, where what Wavescribe does depends on it: "whisper" can be told the
    # station's language and can say which one it hears (asr/recheck.py, asr/language.py).
    family: str = ""

    def __post_init__(self) -> None:
        # One written without a family (a person's own, or one added from a search before
        # entries said it) is a Whisper when its id says so, as it always was.
        if not self.family and "whisper" in self.id.lower():
            object.__setattr__(self, "family", "whisper")

    @property
    def kind(self) -> str:
        return self.source.split(":", 1)[0]

    @property
    def location(self) -> str:
        return self.source.split(":", 1)[1]

    def supports(self, language: str) -> bool:
        if "*" in self.languages:
            return True
        lang = language.lower()
        primary = lang.split("-", 1)[0]
        return any(tag.lower() in (lang, primary) for tag in self.languages)


def hub_cache() -> Path:
    """The Hugging Face cache, where the library puts what it downloads: read from the same
    variables it reads, in the same order (HF_HUB_CACHE, HUGGINGFACE_HUB_CACHE, HF_HOME,
    XDG_CACHE_HOME), as they are now."""
    env = os.environ
    home = env.get("HF_HOME") or str(Path(env.get("XDG_CACHE_HOME", "~/.cache")) / "huggingface")
    hub = env.get("HF_HUB_CACHE") or env.get("HUGGINGFACE_HUB_CACHE") or str(Path(home) / "hub")
    return Path(os.path.expandvars(os.path.expanduser(hub)))


def repo_folder(entry: ModelEntry) -> str:
    """A Hugging Face model's folder in the cache: models--<owner>--<name>."""
    return "models--" + entry.location.replace("/", "--")


def download_patterns(entry: ModelEntry) -> list[str] | None:
    """The files a download of ``entry`` takes: the ones the registry names, the catalogue's
    allowed kinds for a model added from it, else all of them."""
    if entry.files:
        return list(entry.files)
    return list(CATALOG_FILES) if entry.origin == "catalog" else None


def asks_to_run_code(folder: Path) -> bool:
    """Whether the model in ``folder`` names code of its own to run as it loads (``auto_map``
    in its settings), read without loading it."""
    if not folder.is_dir():
        return False
    for name in CODE_SETTINGS:
        try:
            data = jsonsafe.loads((folder / name).read_bytes())
        except (OSError, ValueError):  # not there, or unreadable: the loader says so itself
            continue
        if isinstance(data, dict) and data.get("auto_map"):
            return True
    return False


def refuse_own_code(entry: ModelEntry, path: Path) -> None:
    """Refuse a model from the catalogue that asks to run code of its own, before anything
    loads it; a download from an earlier version may still have code files. A model the person
    added to config/models.local.toml is theirs to run."""
    if entry.origin == "catalog" and asks_to_run_code(path):
        log.warning("%s: its settings name code of its own (auto_map); not loaded", entry.id)
        raise ModelError(
            f"Can't use {entry.name or entry.id}: it came from the Hugging Face catalogue and "
            "asks to run a program of its own, which Wavescribe doesn't do for catalogue "
            "models. Nothing is broken; its download is kept. To use it anyway, add it yourself "
            f"to {LOCAL_MODELS_PATH.as_posix()} (docs/MODELS.md)."
        )


def accept_command(entry: ModelEntry) -> str:
    nc = " --non-commercial" if entry.tier == "restricted" else ""
    return typed(f"models accept {entry.id} --license '{entry.license}'{nc}")


class Licenses:
    """The local record of licences the user accepted (``data/licenses-accepted.json``)."""

    def __init__(self, path: Path = LEDGER_PATH) -> None:
        self.path = path

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (ValueError, UnicodeDecodeError) as e:  # the cautious side: none accepted
            damaged.set_aside(
                self.path,
                e,
                "no model's licence counts as accepted: each is asked again before it is used",
                name="the list of accepted licences",
                asks_again=("licences",),
            )
            return {}
        return data if isinstance(data, dict) else {}

    def accepted(self, entry: ModelEntry) -> bool:
        if entry.tier in ("default", "byo"):
            return True
        record = self._read().get(entry.id)
        # A licence change upstream voids the old acceptance.
        if not record or record.get("license") != entry.license:
            return False
        return entry.tier != "restricted" or bool(record.get("non_commercial"))

    def accept(self, entry: ModelEntry, license_id: str, *, non_commercial: bool = False) -> None:
        if license_id.strip().lower() != entry.license.lower():
            raise LicenseError(
                f"{entry.id} is under {entry.license!r}, not {license_id!r}; read "
                f"{entry.license_url} and pass that licence id"
            )
        if entry.tier == "restricted" and not non_commercial:
            raise LicenseError(
                f"{entry.id} is non-commercial ({entry.license}): add --non-commercial to confirm "
                "you'll use it only for non-commercial purposes"
            )
        records = self._read()
        records[entry.id] = {
            "license": entry.license,
            "license_url": entry.license_url,
            "tier": entry.tier,
            "revision": entry.revision,
            "non_commercial": non_commercial,
            "accepted_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }
        write_atomic(self.path, json.dumps(records, indent=2, ensure_ascii=False) + "\n")


@dataclass(frozen=True)
class MeasuredSet:
    """Models measured loaded together in one Wavescribe process (docs/MEASUREMENTS.md): the
    process's footprint at its peak and steady, with Wavescribe's cache limit, when and how it
    was measured, and on which chip (as the system names it; "" where not said)."""

    models: tuple[str, ...]
    peak_gb: float
    steady_gb: float | None = None
    measured: str = ""
    chip: str = ""


@dataclass(frozen=True)
class MeasuredCapacity:
    """How many stations one kind of Mac carried at once, measured (docs/MEASUREMENTS.md): its
    chip and memory, the models it ran, how many stations it wrote at once and how many of
    them it translated too, and when and how it was measured. Each of the two is either
    ``_max`` (more didn't keep up) or ``_at_least`` (every step tried kept up: not measured
    higher, so it caps nothing), never both; translating may be neither (not measured)."""

    chip: str
    memory_gb: float
    models: tuple[str, ...]
    write_max: int | None = None
    translate_max: int | None = None
    measured: str = ""
    write_at_least: int | None = None
    translate_at_least: int | None = None


class ModelRegistry:
    def __init__(
        self,
        entries: list[ModelEntry],
        chains: dict[str, list[str]],
        models_dir: Path | None = None,
        licenses: Licenses | None = None,
        measured_memory: Iterable[MeasuredSet] = (),
        measured_capacity: Iterable[MeasuredCapacity] = (),
    ) -> None:
        self._entries = {e.id: e for e in entries}
        self._chains = chains
        self.models_dir = models_dir or Path(os.environ.get(MODELS_DIR_ENV, "models"))
        # Models downloaded but not whole on disk: id -> what is wrong (modelfiles.py)
        self.damaged: dict[str, str] = {}
        self.licenses = licenses or Licenses()
        self.measured_memory = tuple(measured_memory)
        self.measured_capacity = tuple(measured_capacity)
        for capability, ids in chains.items():
            for model_id in ids:
                if model_id not in self._entries:
                    raise ModelError(f"chain {capability!r} names unknown model {model_id!r}")
        for ms in self.measured_memory:
            unknown = [i for i in ms.models if i not in self._entries]
            if unknown:
                raise ModelError(f"measured_memory names unknown model {unknown[0]!r}")
        for mc in self.measured_capacity:
            unknown = [i for i in mc.models if i not in self._entries]
            if unknown:
                raise ModelError(f"measured_capacity names unknown model {unknown[0]!r}")
            if (mc.write_max is None) == (mc.write_at_least is None):
                raise ModelError("measured_capacity needs write_max or write_at_least, not both")
            if mc.translate_max is not None and mc.translate_at_least is not None:
                raise ModelError(
                    "measured_capacity has translate_max or translate_at_least, not both"
                )

    @classmethod
    def load(
        cls,
        models_dir: Path | None = None,
        *,
        local: Path | None = LOCAL_MODELS_PATH,
        ledger: Path = LEDGER_PATH,
        catalog: Path | None = CATALOG_MODELS_PATH,
    ) -> ModelRegistry:
        text = resources.files("wavescribe").joinpath("models.toml").read_text(encoding="utf-8")
        raw = tomllib.loads(text)
        entries = [parse_entry(m) for m in raw.get("model", [])]
        chains = raw.get("chains", {})
        if catalog is not None and catalog.exists():
            ids = {e.id for e in entries}
            try:
                found = tomllib.loads(catalog.read_text(encoding="utf-8")).get("model", [])
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:  # Wavescribe writes it
                damaged.set_aside(
                    catalog,
                    e,
                    "the models added from a search are left out until they are added again",
                    name="the list of models added from a search",
                )
                found = []
            for m in found:
                try:
                    entry = replace(parse_entry(m), origin="catalog")
                except ModelError as e:
                    log.warning("%s: %s", catalog, e)
                    continue
                if entry.id in ids:
                    continue
                entries.append(entry)
                ids.add(entry.id)
                chain = chains.setdefault(entry.capability, [])
                chain.append(entry.id)  # added models go last; the page reorders
        if local is not None and local.exists():
            ids = {e.id for e in entries}
            try:
                yours = tomllib.loads(local.read_text(encoding="utf-8")).get("model", [])
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:  # a person's: left as it is
                damaged.by_hand(
                    local, e, "the models it adds are left out", name="your own models file"
                )
                yours = []
            for m in yours:
                byo = _parse_local_entry(m, local)
                if byo.id in ids:
                    raise ModelError(f"{local}: {byo.id!r} is already in the registry")
                entries.append(byo)
        measured = [
            MeasuredSet(
                tuple(r["models"]),
                float(r["peak_gb"]),
                None if r.get("steady_gb") is None else float(r["steady_gb"]),
                str(r.get("measured", "")),
                str(r.get("chip", "")),
            )
            for r in raw.get("measured_memory", [])
        ]

        def count(r: dict[str, Any], key: str) -> int | None:
            return None if r.get(key) is None else int(r[key])

        capacity = [
            MeasuredCapacity(
                str(r["chip"]),
                float(r["memory_gb"]),
                tuple(r["models"]),
                count(r, "write_max"),
                count(r, "translate_max"),
                str(r.get("measured", "")),
                count(r, "write_at_least"),
                count(r, "translate_at_least"),
            )
            for r in raw.get("measured_capacity", [])
        ]
        return cls(entries, chains, models_dir, Licenses(ledger), measured, capacity)

    def capacity_for(self, chip: str, memory_gb: float) -> MeasuredCapacity | None:
        """The measurement of this kind of Mac: the same chip, with no more memory than this one
        has (the most measured that fits); None when it wasn't measured."""
        fits = [
            mc
            for mc in self.measured_capacity
            if mc.chip == chip and mc.memory_gb <= round(memory_gb) + 0.5
        ]
        return max(fits, key=lambda mc: mc.memory_gb, default=None)

    def entries(self) -> list[ModelEntry]:
        return list(self._entries.values())

    def get(self, model_id: str) -> ModelEntry:
        try:
            return self._entries[model_id]
        except KeyError:
            raise ModelError(f"unknown model {model_id!r}") from None

    def chain(self, capability: str) -> list[ModelEntry]:
        return [self._entries[i] for i in self._chains.get(capability, [])]

    def add(self, entry: ModelEntry) -> None:
        """A model added while running (from the page's catalogue): last in its chain."""
        if entry.id in self._entries:
            raise ModelError(f"{entry.id} is already in the registry")
        self._entries[entry.id] = entry
        self._chains.setdefault(entry.capability, []).append(entry.id)

    def chains(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in self._chains.items()}

    def set_chain(self, capability: str, ids: list[str]) -> None:
        """Reorder (or extend) a capability's chain: the page's choice of preferred models."""
        for model_id in ids:
            entry = self.get(model_id)
            if entry.capability != capability:
                raise ModelError(f"{model_id} is a {entry.capability} model, not {capability}")
        self._chains[capability] = list(dict.fromkeys(ids))

    def resolve(self, capability: str, language: str = "*") -> tuple[ModelEntry, Path]:
        """The first installed, licence-cleared model in the chain that supports ``language``."""
        candidates = [e for e in self.chain(capability) if e.supports(language)]
        if not candidates:
            raise ModelError(f"no {capability} model in the registry supports {language!r}")
        for entry in candidates:
            if not self.licenses.accepted(entry):
                log.info("%s skipped: its licence (%s) isn't accepted", entry.id, entry.license)
                continue
            path = self.local_path(entry)
            if path is not None:
                return entry, path
        ids = " ".join(e.id for e in candidates)
        first = candidates[0].id
        if first in self.damaged:
            raise ModelError(
                f"no {capability} model for {language!r} is installed whole: {first} isn't "
                f"({self.damaged[first]}); download it again: {typed('models fetch ' + first)}"
            )
        raise ModelError(
            f"no {capability} model for {language!r} is installed; "
            f"run: {typed('models fetch ' + first)}  (candidates: {ids})"
        )

    def installed(self, model_id: str, language: str = "*") -> tuple[ModelEntry, Path]:
        """A specific model and its path, if it supports ``language`` and is downloaded."""
        entry = self.get(model_id)
        if not entry.supports(language):
            raise ModelError(f"{model_id} does not support {language!r}")
        self.check_license(entry)
        path = self.local_path(entry)
        if path is None and model_id in self.damaged:
            raise ModelError(
                f"{model_id} isn't whole on disk ({self.damaged[model_id]}); download it again: "
                f"{typed('models fetch ' + model_id)}"
            )
        if path is None:
            raise ModelError(
                f"{model_id} is not installed; run: {typed('models fetch ' + model_id)}"
            )
        return entry, path

    def check_license(self, entry: ModelEntry) -> None:
        """The startup gate: refuse an opt-in or restricted model without an acceptance."""
        if not self.licenses.accepted(entry):
            raise LicenseError(
                f"{entry.id} is tier {entry.tier} under {entry.license} ({entry.license_url}). "
                f"Read it, then accept it with: {accept_command(entry)}"
            )
        if entry.tier == "byo" and entry.license.lower() in ("", "unknown", "none"):
            log.warning("%s: no known licence; using it is your responsibility", entry.id)

    # -- local storage -------------------------------------------------------------------

    def local_path(self, entry: ModelEntry) -> Path | None:
        """Where the model is on disk, or None if it isn't fully downloaded. Never downloads."""
        if entry.kind == "local":
            path = Path(entry.location).expanduser()
            return path if path.exists() else None
        if entry.kind == "url":
            path = self._url_target(entry)
            return path if path.exists() else None
        if entry.kind == "hf":
            from huggingface_hub import snapshot_download
            from huggingface_hub.errors import LocalEntryNotFoundError

            try:
                path = Path(
                    snapshot_download(
                        entry.location,
                        revision=entry.revision,
                        allow_patterns=list(entry.files) if entry.files else None,
                        local_files_only=True,
                    )
                )
            except LocalEntryNotFoundError:
                return None
            wrong = modelfiles.damage(path, entry.files, self._record(entry))
            if wrong is None:
                self.damaged.pop(entry.id, None)
                return path
            if self.damaged.get(entry.id) != wrong:  # said once, not at each look
                log.warning("%s isn't whole on disk: %s; download it again", entry.id, wrong)
            self.damaged[entry.id] = wrong
            return None
        raise ModelError(f"{entry.id}: unsupported source {entry.source!r}")

    def fetch(self, entry: ModelEntry) -> Path:
        """Download a model from its rights holder. The only place that touches the network."""
        self.check_license(entry)
        if entry.kind == "local":
            path = self.local_path(entry)
            if path is None:
                raise ModelError(f"{entry.id}: {entry.location} doesn't exist")
            return path
        if entry.kind == "url":
            return self._fetch_url(entry)
        if entry.kind == "hf":
            from huggingface_hub import snapshot_download

            self._drop_damaged(entry)
            self._fetch_big_files(entry)
            path = Path(
                snapshot_download(
                    entry.location,
                    revision=entry.revision,
                    allow_patterns=download_patterns(entry),
                )
            )
            modelfiles.write_record(path, entry.files, self._record(entry))
            self.damaged.pop(entry.id, None)
            refuse_own_code(entry, path)  # said now, not first when a station needs it
            return path
        raise ModelError(f"{entry.id}: unsupported source {entry.source!r}")

    def _url_target(self, entry: ModelEntry) -> Path:
        return self.models_dir / entry.id / entry.location.rsplit("/", 1)[-1]

    def _fetch_url(self, entry: ModelEntry) -> Path:
        target = self._url_target(entry)
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        if entry.sha256:
            return fetch_pinned(entry, entry.location, entry.sha256, target)
        # Nothing to check a continued file against: each download starts from the beginning.
        with tempfile.NamedTemporaryFile(
            dir=target.parent, suffix=TEMP_SUFFIX, delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
            try:
                _download(entry.location, tmp)
                tmp.flush()  # on disk before the rename: after a power cut, whole or absent
                os.fsync(tmp.fileno())
            except BaseException:  # a dropped connection or Ctrl-C: no partial file is left
                tmp_path.unlink()
                raise
        tmp_path.replace(target)
        return target

    def _record(self, entry: ModelEntry) -> Path:
        """What a finished download of ``entry`` had (modelfiles.py), in the registry's own
        folder for it."""
        return self.models_dir / entry.id / modelfiles.RECORD

    def _drop_damaged(self, entry: ModelEntry) -> None:
        """Before a download: remove the files of the snapshot already there that aren't whole,
        so they are fetched again (the library takes any file already there as done)."""
        from huggingface_hub import snapshot_download
        from huggingface_hub.errors import LocalEntryNotFoundError

        try:
            path = Path(
                snapshot_download(entry.location, revision=entry.revision, local_files_only=True)
            )
        except LocalEntryNotFoundError:
            return
        if dropped := modelfiles.drop_damaged(path, entry.files, self._record(entry)):
            log.info("%s: fetching again what wasn't whole: %s", entry.id, ", ".join(dropped))

    def _fetch_big_files(self, entry: ModelEntry) -> None:
        """Download a Hugging Face model's files of BIG_FILE bytes or more into part-files that
        the next download continues, and from there into the library's cache, where
        ``snapshot_download`` finds them whole and only links them. The library downloads the
        others itself. A part-file of a file this revision doesn't have (another revision's)
        is removed."""
        from huggingface_hub import HfApi, get_hf_file_metadata, hf_hub_url
        from huggingface_hub.file_download import http_get
        from huggingface_hub.hf_api import RepoFile
        from huggingface_hub.utils import build_hf_headers, filter_repo_objects

        tree = HfApi().list_repo_tree(entry.location, revision=entry.revision, recursive=True)
        big = [
            (f, f.lfs)
            for f in tree
            if isinstance(f, RepoFile) and f.lfs is not None and f.size >= BIG_FILE
        ]
        patterns = download_patterns(entry)
        big = list(filter_repo_objects(big, allow_patterns=patterns, key=lambda b: b[0].path))
        blobs = hub_cache() / repo_folder(entry) / "blobs"
        wanted = {blobs / (lfs.sha256 + PART_SUFFIX) for _, lfs in big}
        partfiles.remove(p for p in partfiles.found(blobs.parent) if p not in wanted)
        for f, lfs in big:
            if _whole(blobs / lfs.sha256, f.size):
                continue
            url = hf_hub_url(entry.location, f.path, revision=entry.revision)
            meta = get_hf_file_metadata(url)
            blob = blobs / (meta.etag or lfs.sha256)  # the name the library looks for
            if _whole(blob, f.size):
                continue
            headers = build_hf_headers()
            if urllib.parse.urlsplit(meta.location).netloc != urllib.parse.urlsplit(url).netloc:
                headers.pop("authorization", None)  # a signed address elsewhere: no token there
            blobs.mkdir(parents=True, exist_ok=True)
            part = blobs / (lfs.sha256 + PART_SUFFIX)
            with _held(entry, part) as out:
                have = out.seek(0, os.SEEK_END)
                if have > f.size:  # not this file's beginning: start again
                    out.truncate(0)
                    have = 0
                http_get(
                    meta.location,
                    out,
                    resume_size=have,
                    headers=headers,
                    expected_size=f.size,
                    displayed_filename=f.path,
                )
                _install(entry, out, part, blob, lfs.sha256, meta.location)


def fetch_pinned(
    entry: ModelEntry,
    url: str,
    sha256: str,
    target: Path,
    *,
    what: str = "the model",
    schemes: tuple[str, ...] | None = None,
) -> Path:
    """One file pinned by its ``sha256`` from ``url`` to ``target``, as a model from a URL is
    downloaded: into a part-file the next download continues, put in place only once its
    checksum matches (``what`` names it in the sentence when it doesn't). A part-file of the
    same file under another pin is no use to anyone, and goes. ``schemes``: the only ones the
    download may use, redirects included (guide_videos.py: https), with a plain client name."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{target.name}.{sha256[:16]}{PART_SUFFIX}")
    partfiles.remove(
        p
        for p in partfiles.found(target.parent)
        if p != part and p.name.startswith(f"{target.name}.")
    )
    with _held(entry, part) as out:
        _download(url, out, schemes=schemes)
        _install(entry, out, part, target, sha256, url, what=what)
    return target


CLIENT = "Wavescribe"  # the client name a download with ``schemes`` gives: nothing about this Mac


class _OnlySchemes(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to one of ``schemes``."""

    def __init__(self, schemes: tuple[str, ...]) -> None:
        self.schemes = schemes

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        scheme = urllib.parse.urlsplit(newurl).scheme
        if scheme not in self.schemes:
            raise urllib.error.URLError(f"a redirect to {scheme or 'no scheme'} was refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _whole(blob: Path, size: int) -> bool:
    """Whether ``blob`` is there at its full size. One cut short is removed, so it is fetched
    again rather than taken as done."""
    if not blob.exists():
        return False
    if blob.stat().st_size == size:
        return True
    blob.unlink()
    return False


@contextmanager
def _held(entry: ModelEntry, part: Path) -> Iterator[BinaryIO]:
    try:
        with partfiles.held(part) as out:
            yield out
    except partfiles.Busy:
        raise ModelError(
            f"Couldn't download {entry.name or entry.id}: another download of it is under way "
            "(on the page or in another window). Nothing is broken. Let that one finish, or stop "
            f"it, then {RETRY}."
        ) from None


def _download(url: str, out: IO[bytes], *, schemes: tuple[str, ...] | None = None) -> None:
    """Write what ``url`` holds to ``out``, after the bytes ``out`` has already: the download
    continues where an earlier one stopped (an HTTP range request). A server that sends the
    whole file instead has it written from the beginning. ``schemes``: see ``fetch_pinned``."""
    have = out.seek(0, os.SEEK_END)
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"}) if have else url
    try:
        if schemes is None:
            resp = urllib.request.urlopen(request, timeout=60, context=trust_store())
        else:
            scheme = urllib.parse.urlsplit(url).scheme
            if scheme not in schemes:
                raise urllib.error.URLError(f"a download over {scheme or 'no scheme'} was refused")
            headers = {"User-Agent": CLIENT, **({"Range": f"bytes={have}-"} if have else {})}
            opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=trust_store()), _OnlySchemes(schemes)
            )
            resp = opener.open(urllib.request.Request(url, headers=headers), timeout=60)
    except urllib.error.HTTPError as e:
        if have and e.code == 416:  # nothing after what is there: the checksum says if it's whole
            return
        raise
    with resp:
        if have and resp.status != 206:
            out.seek(0)
            out.truncate()
        while block := resp.read(1 << 20):
            out.write(block)


def _install(
    entry: ModelEntry,
    out: BinaryIO,
    part: Path,
    target: Path,
    sha256: str,
    source: str,
    *,
    what: str = "the model",
) -> None:
    """Put a whole part-file in its place once its checksum matches; one that doesn't is
    removed (the next download starts from the beginning)."""
    out.flush()
    got = partfiles.checksum(part)
    if got != sha256:
        part.unlink()
        host = urllib.parse.urlsplit(source).hostname
        log.warning("%s from %s: sha256 %s, want %s", entry.id, host, got, sha256)
        raise ModelError(
            f"Couldn't download {entry.name or entry.id}: what {host} sent isn't {what}, as "
            "happens when a Wi-Fi sign-in page or a proxy answers instead. Nothing was "
            f"installed. Open a web page in a browser to check the connection, then {RETRY}."
        )
    part.replace(target)


CREDITS_PATH = DATA_DIR / "THIRD_PARTY_MODELS.md"


def credits_markdown(registry: ModelRegistry) -> str:
    """Attribution for every installed model (CC-BY and friends require it)."""
    lines = [
        "# Third-party models",
        "",
        f"Models installed by `{typed('models fetch')}`, downloaded from their rights holders.",
        "",
    ]
    for e in registry.entries():
        if registry.local_path(e) is None:
            continue
        lines.append(f"- **{e.id}** ({e.capability}): {e.attribution or e.upstream}  ")
        lines.append(
            f"  Licence: {e.license}"
            + (f" <{e.license_url}>" if e.license_url else "")
            + (f"; source {e.upstream}" if e.upstream else "")
        )
    return "\n".join(lines) + "\n"


def write_credits(registry: ModelRegistry, *, only_if_there: bool = False) -> Path:
    """Write ``data/THIRD_PARTY_MODELS.md`` for what is installed now; with ``only_if_there``,
    only when it exists already (after a model was removed)."""
    if only_if_there and not CREDITS_PATH.exists():
        return CREDITS_PATH
    CREDITS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CREDITS_PATH.write_text(credits_markdown(registry), encoding="utf-8")
    return CREDITS_PATH


def _parse_local_entry(raw: dict[str, Any], path: Path) -> ModelEntry:
    """A bring-your-own entry from ``config/models.local.toml``: fewer rules, all on the user."""
    missing = [
        k for k in ("id", "capability", "backend", "source", "languages", "license") if k not in raw
    ]
    if missing:
        raise ModelError(f"{path}: entry {raw.get('id', '?')} is missing {missing}")
    if raw["source"].startswith("hf:") and not raw.get("revision"):
        log.warning("%s: %s isn't pinned to a revision", path, raw["id"])
    files = raw.get("files")
    return ModelEntry(
        id=raw["id"],
        capability=raw["capability"],
        backend=raw["backend"],
        source=raw["source"],
        upstream=raw.get("upstream", raw["source"]),
        license=raw["license"],
        license_url=raw.get("license_url", ""),
        tier="byo",
        gated=bool(raw.get("gated", False)),
        languages=tuple(raw["languages"]),
        attribution=raw.get("attribution", ""),
        revision=raw.get("revision"),
        sha256=raw.get("sha256"),
        files=tuple(files) if files else None,
        notes=raw.get("note", raw.get("notes", "")),
        size_gb=float(raw["size_gb"]) if raw.get("size_gb") is not None else None,
        origin="local",
        name=str(raw.get("name", "")),
        summary=str(raw.get("summary", "")),
        stronger_than=tuple(raw.get("stronger_than", ())),
        stronger_why=str(raw.get("stronger_why", "")),
        family=str(raw.get("family", "")).lower(),
    )


def parse_entry(raw: dict[str, Any]) -> ModelEntry:
    """One ``[[model]]`` table, as models.toml or the catalogue writes it, as an entry; a field
    missing or that doesn't fit is a ``ModelError``."""
    required = ("id", "capability", "backend", "source", "upstream", "license", "license_url")
    missing = [k for k in (*required, "tier", "languages") if k not in raw]
    if missing:
        raise ModelError(f"registry entry {raw.get('id', '?')}: missing {missing}")
    if raw["tier"] not in TIERS or raw["tier"] == "byo":
        raise ModelError(f"registry entry {raw['id']}: unknown tier {raw['tier']!r}")
    if raw["source"].startswith("hf:") and not raw.get("revision"):
        raise ModelError(f"registry entry {raw['id']}: Hugging Face sources need a pinned revision")
    if raw["source"].startswith("url:") and not raw.get("sha256"):
        raise ModelError(f"registry entry {raw['id']}: URL sources need a sha256")
    files = raw.get("files")
    return ModelEntry(
        id=raw["id"],
        capability=raw["capability"],
        backend=raw["backend"],
        source=raw["source"],
        upstream=raw["upstream"],
        license=raw["license"],
        license_url=raw["license_url"],
        tier=raw["tier"],
        gated=bool(raw.get("gated", False)),
        languages=tuple(raw["languages"]),
        attribution=raw.get("attribution", ""),
        revision=raw.get("revision"),
        sha256=raw.get("sha256"),
        unsafe_targets=tuple(raw.get("unsafe_targets", ())),
        files=tuple(files) if files else None,
        notes=raw.get("notes", ""),
        size_gb=float(raw["size_gb"]) if raw.get("size_gb") is not None else None,
        tested=raw.get("tested", ""),
        name=str(raw.get("name", "")),
        summary=str(raw.get("summary", "")),
        stronger_than=tuple(raw.get("stronger_than", ())),
        stronger_why=str(raw.get("stronger_why", "")),
        family=str(raw.get("family", "")).lower(),
    )
