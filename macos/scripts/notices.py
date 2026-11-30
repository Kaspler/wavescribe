# SPDX-License-Identifier: Apache-2.0
"""Third-party notices for the Mac app.

build/python/bin/python3 -I macos/scripts/notices.py BUILD_DIR REPOSITORY [TAG]
    Run with the app's own Python, so it reads the packages that ship. Writes
    BUILD_DIR/licenses/THIRD-PARTY-NOTICES.txt: every part with its version and licence, then
    each part's licence texts (Python packages from their metadata or macos/licenses/,
    CPython and the libraries built into it, FFmpeg and libopus, the receiver tools). Fails if
    a package has no licence text. The notices say where the exact sources of the LGPL and GPL
    parts are: attached to the release of TAG in REPOSITORY, or, for a build that isn't from a
    tag, in BUILD_DIR.
"""

from __future__ import annotations

import importlib
import importlib.metadata as md
import importlib.util
import json
import re
import sys
import textwrap
from pathlib import Path

MACOS = Path(__file__).resolve().parent.parent
LICENCE_NAME = re.compile(
    r"^(LICEN[CS]E|COPYING|NOTICE|AUTHORS|COPYRIGHT|THIRD.?PARTY.?NOTICES)", re.I
)


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def licence(dist: md.Distribution) -> str:
    """The package's licence as its metadata states it: the SPDX expression, a short License
    field, or the licence classifiers."""
    meta = dist.metadata
    if expr := meta.get("License-Expression"):
        return expr.strip()
    field = (meta.get("License") or "").strip()
    if field and len(field) <= 80 and "\n" not in field:
        return field
    classifiers = [
        c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")
    ]
    return "; ".join(classifiers) or ("see the licence text" if field else "not stated")


def texts(dist: md.Distribution) -> list[tuple[str, str]]:
    """(name, text) for each licence file in the package's metadata folder or at the top of its
    package folder; else the License field when it holds the full text; else the file kept in
    macos/licenses/<name>/ for exactly this version."""
    out = []
    for f in dist.files or []:
        parts = f.parts
        in_meta = parts[0].endswith(".dist-info") and (
            parts[1:2] in (("licenses",), ("license_files",)) or LICENCE_NAME.match(parts[-1])
        )
        at_top = len(parts) == 2 and not parts[0].endswith(".dist-info")
        if in_meta or (at_top and LICENCE_NAME.match(parts[-1])):
            path = Path(str(dist.locate_file(f)))
            if path.is_file():
                name = "/".join(parts if at_top else parts[1:])
                out.append((name, path.read_text(errors="replace")))
    field = (dist.metadata.get("License") or "").strip()
    if not out and (len(field) > 80 or "\n" in field):
        out.append(("License field of the package metadata", field))
    kept = MACOS / "licenses" / norm(dist.metadata["Name"])
    if not out and kept.is_dir():
        source = (kept / "SOURCE").read_text().strip()
        if f"/v{dist.version}/" not in source and f"/{dist.version}/" not in source:
            raise SystemExit(f"{kept}/LICENSE is from {source}, not version {dist.version}")
        out.append((f"LICENSE, from {source}", (kept / "LICENSE").read_text()))
    return out


def section(title: str) -> str:
    return f"\n{'=' * 78}\n{title}\n{'=' * 78}\n"


def notices(build: Path, repository: str, tag: str) -> int:
    licences = build / "licenses"
    sources = build / "sources"
    dists = sorted(md.distributions(), key=lambda d: d.metadata["Name"].lower())
    python = json.loads((licences / "python" / "PYTHON.json").read_text())

    rows = [("CPython", python["python_version"], " AND ".join(python["licenses"]))]
    rows.append(("FFmpeg (ffmpeg, ffprobe)", version(sources / "ffmpeg", "ffmpeg-", ".tar.xz"),
                 "LGPL-2.1-or-later"))  # fmt: skip
    rows.append(("libopus (in FFmpeg)", version(sources / "ffmpeg", "opus-", ".tar.gz"),
                 "BSD-3-Clause"))  # fmt: skip
    rtlsdr = version(sources / "rtlsdr", "librtlsdr-", ".tar.gz")
    libusb = version(sources / "rtlsdr", "libusb-", ".tar.bz2")
    rows.append(("librtlsdr (rtl_sdr, rtl_power, rtl_test)", rtlsdr, "GPL-2.0-or-later"))
    rows.append(("libusb (for librtlsdr)", libusb, "LGPL-2.1-or-later"))
    rows += [(d.metadata["Name"], d.version, licence(d)) for d in dists]
    width = max(len(n) for n, _, _ in rows)

    ffmpeg = version(sources / "ffmpeg", "ffmpeg-", ".tar.xz")
    opus = version(sources / "ffmpeg", "opus-", ".tar.gz")
    archives = (f"ffmpeg-{ffmpeg}.tar.xz, opus-{opus}.tar.gz, soxr-{md.version('soxr')}.tar.gz"
                f" (python-soxr's source), librtlsdr-{rtlsdr}.tar.gz and"
                f" libusb-{libusb}.tar.bz2")  # fmt: skip
    where = (
        f"They are attached to this version's release, {repository}/releases/tag/{tag}, with"
        f" the scripts that built the app, which are also in macos/ of the repository at {tag}."
        if tag else
        f"This build is not from a release tag: they are in the build folder's sources/, and"
        f" the scripts that built the app are in macos/ of {repository}."
    )  # fmt: skip
    lgpl = (
        "FFmpeg is built from its release source without --enable-gpl and --enable-nonfree, so"
        " it is licensed under the LGPL-2.1-or-later; python-soxr contains libsoxr, also"
        " LGPL-2.1-or-later. The receiver tools rtl_sdr, rtl_power and rtl_test are librtlsdr's"
        " programs (GPL-2.0-or-later), run by Wavescribe as separate programs, with librtlsdr and"
        " libusb (LGPL-2.1-or-later) beside them in the app's Helpers folder."
        f" The exact source archives of these parts are {archives}. {where} macos/README.md"
        " there says how to replace FFmpeg, python-soxr or the receiver tools in the app with"
        " your own build."
    )
    out = [
        "Third-party software in Wavescribe for Mac\n",
        "Wavescribe itself is licensed under Apache-2.0. The app contains the parts listed",
        "below, each under its own licence; their licence texts follow the list.\n",
        textwrap.fill(lgpl, 88, break_on_hyphens=False) + "\n",
    ]
    out += [f"  {n:<{width}}  {v:<14}  {lic}" for n, v, lic in rows]

    out.append(section(f"CPython {python['python_version']} and the libraries built into it"))
    for name in python_licence_files(python):
        f = licences / "python" / Path(name).name
        out += [f"--- {f.name} ---\n", f.read_text(errors="replace")]

    out.append(section("FFmpeg and libopus"))
    configuration = (licences / "ffmpeg" / "CONFIGURATION.txt").read_text()
    out += ["--- FFmpeg's configuration ---\n", configuration]
    for name in ("LICENSE.md", "COPYING.LGPLv2.1", "COPYING.opus"):
        out += [f"--- {name} ---\n", (licences / "ffmpeg" / name).read_text(errors="replace")]

    out.append(section("librtlsdr and libusb"))
    for name in ("COPYING.librtlsdr", "COPYING.libusb"):
        out += [f"--- {name} ---\n", (licences / "rtlsdr" / name).read_text(errors="replace")]

    missing = []
    for d in dists:
        found = texts(d)
        if not found:
            missing.append(f"{d.metadata['Name']} {d.version} ({licence(d)})")
            continue
        out.append(section(f"{d.metadata['Name']} {d.version}: {licence(d)}"))
        for name, text in found:
            out += [f"--- {name} ---\n", text]

    if missing:
        sys.exit("no licence text for: " + "; ".join(missing))
    (licences / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(out) + "\n")
    return 0


def python_licence_files(python: dict) -> list[str]:
    """CPython's licence, then those of the libraries linked into the extension modules this
    Python still has (python-build-standalone records them per module in PYTHON.json)."""
    files = [python["license_path"]]
    for module, variants in sorted(python["build_info"]["extensions"].items()):
        if module not in sys.builtin_module_names and importlib.util.find_spec(module) is None:
            continue
        for variant in variants:
            files += [f for f in variant.get("license_paths") or [] if f not in files]
    return files


def version(folder: Path, prefix: str, suffix: str) -> str:
    found = sorted(folder.glob(f"{prefix}*{suffix}"))
    return found[0].name.removeprefix(prefix).removesuffix(suffix) if found else "?"


if __name__ == "__main__":
    sys.exit(notices(Path(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""))
