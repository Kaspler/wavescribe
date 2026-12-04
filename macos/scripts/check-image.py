# SPDX-License-Identifier: Apache-2.0
"""Checks a built disk image for traces of the machine that built it.

build/python/bin/python3 -I -B macos/scripts/check-image.py IMAGE.dmg [--words FILE]

Mounts the image read-only and reads every file in it as bytes, programs and bytecode included.
Paths are from the image's root.

Fails on:
- a path of this machine: the user's home folder, the user's own folder under /var/folders,
  the temporary and the current folder, and `/Users/<the user's name>`; and the machine's name
  or serial number. Other `/Users/` and temporary paths are listed: they are the build folders
  of other projects' build machines, left in the binaries those projects publish.
- anything a running Wavescribe writes: a ready file, settings, history, logs, keys, model
  weights (other than files a package's RECORD lists as its own), numba's cache, and bytecode
  the build didn't write (every `.pyc` must be unchecked-hash, as the build writes them).
- more than one `wavescribe` command, or none: the app's is `COMMAND`, which runs the server
  and every command with the app's environment.
- a program or library (Mach-O) whose deployment target is newer than the app's minimum macOS
  (`LSMinimumSystemVersion`): macOS would refuse to load it there.
- a program or library that imports weakly from macOS's C library (libSystem) a function not
  in `WEAK_OK`: one declared only for releases after the minimum, missing on older ones,
  where calling it crashes unless the code checks first.
- with `--words FILE`: a word from FILE in Wavescribe's own files or their names (the shell,
  its resources, ffmpeg, the wavescribe package). FILE has one word per line, `#` starts a
  comment, matching ignores case and takes whole words, and a trailing `*` also matches longer
  words. Words found only in other projects' files are listed for a person to read: those files
  are the projects' own text.

Also lists the extended attributes the files carry: macOS adds `com.apple.provenance`, a record
number of the Mac's own, to files written by the processes of some apps it tracks.
"""

from __future__ import annotations

import argparse
import getpass
import os
import plistlib
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

PYTHON = "Wavescribe.app/Contents/Resources/python/"
COMMAND = "Wavescribe.app/Contents/Resources/bin/wavescribe"
OURS_IN_PYTHON = (
    "lib/python3.12/site-packages/wavescribe/",
    "lib/python3.12/site-packages/wavescribe-",
)
NOT_OURS = {
    "Wavescribe.app/Contents/Resources/Licenses/THIRD-PARTY-NOTICES.txt",
    "Wavescribe.app/Contents/_CodeSignature/CodeResources",
}
# What a running Wavescribe writes, by name and by ending.
RUNTIME_NAMES = {
    "serve.json",
    "control.key",
    "ui.toml",
    "stations.toml",
    "alerts.toml",
    "models.local.toml",
    ".DS_Store",
}
RUNTIME_ENDINGS = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".log",
    ".jsonl",
    ".nbi",
    ".nbc",
    ".safetensors",
    ".gguf",
    ".ckpt",
    ".pt",
    ".pth",
    ".onnx",
    ".tflite",
    ".wav",
    ".ogg",
    ".opus",
)
MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")  # 64-bit, universal
USERS = re.compile(rb"/Users/([A-Za-z0-9._-]+)")
TEMP = re.compile(rb"/(?:private/)?(?:tmp|var/folders)/[A-Za-z0-9._/-]{1,60}")


def ours(rel: str) -> bool:
    """Whether a file is Wavescribe's own rather than another project's."""
    if rel in NOT_OURS:
        return False
    if rel.startswith(PYTHON):
        return rel.removeprefix(PYTHON).startswith(OURS_IN_PYTHON)
    return True


def machine() -> dict[str, bytes]:
    """This machine's paths and names that must not be in the image, by what they are."""
    out: dict[str, bytes] = {}
    home = os.path.expanduser("~")
    out["the user's home folder"] = (home.rstrip("/") + "/").encode()
    out["the user's folder under /Users"] = f"/Users/{getpass.getuser()}/".encode()
    # Folders without /private, so a path written either way is found.
    darwin = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True)
    own = os.path.dirname(darwin.stdout.strip().rstrip("/"))  # without its T/
    folders = {
        "the user's own folder under /var/folders": own,
        "the user's temporary folder": os.path.realpath(tempfile.gettempdir()),
        "the current folder": os.path.realpath(os.getcwd()),
    }
    for what, folder in folders.items():
        folder = folder.removeprefix("/private").rstrip("/")
        if folder.count("/") >= 2 and folder != "/tmp":  # not /, /tmp or /Users
            out[what] = (folder + "/").encode()
    for what, key in (
        ("the machine's name", "ComputerName"),
        ("the machine's network name", "LocalHostName"),
    ):
        name = subprocess.run(["scutil", "--get", key], capture_output=True, text=True).stdout
        name = name.strip()
        if len(name) >= 4:
            out[what] = name.encode()
    io = subprocess.run(
        ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True
    ).stdout
    if m := re.search(r'"IOPlatformSerialNumber" = "([^"]+)"', io):
        out["the machine's serial number"] = m.group(1).encode()
    return out


def words(path: Path) -> re.Pattern[bytes] | None:
    """One pattern for the words in FILE (see the module's text)."""
    alts = []
    for line in path.read_text().splitlines():
        word = line.split("#", 1)[0].strip()
        if not word:
            continue
        stem = re.escape(word.rstrip("*").encode())
        alts.append(rb"\b" + stem + (rb"" if word.endswith("*") else rb"\b"))
    return re.compile(b"|".join(alts), re.IGNORECASE) if alts else None


def packaged(root: Path) -> set[str]:
    """The files the installed packages' RECORDs list: the packages' own, as published."""
    site = root / PYTHON / "lib/python3.12/site-packages"
    out = set()
    for record in site.glob("*.dist-info/RECORD"):
        for line in record.read_text(errors="replace").splitlines():
            if name := line.split(",", 1)[0]:
                out.add(str((site / name).relative_to(root)))
    return out


def version(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in text.split("."))


def deployment_target(path: Path) -> tuple[int, ...] | None:
    """The newest macOS a Mach-O's load commands ask for, over all its architectures: `minos` of
    LC_BUILD_VERSION, or `version` of the older LC_VERSION_MIN_MACOSX. None if it names none."""
    listing = subprocess.run(["otool", "-l", str(path)], capture_output=True, text=True).stdout
    found = []
    for command in listing.split("Load command")[1:]:
        if "cmd LC_BUILD_VERSION" in command:
            found += re.findall(r"^\s*minos (\d+(?:\.\d+)*)$", command, re.M)
        elif "cmd LC_VERSION_MIN_MACOSX" in command:
            found += re.findall(r"^\s*version (\d+(?:\.\d+)*)$", command, re.M)
    return max((version(v) for v in found), default=None)


# What a program or library may import weakly from libSystem: functions every macOS from the
# app's minimum up has, which a build marks weak all the same.
WEAK_OK = {
    "__availability_version_check",  # what `@available` and `__builtin_available` call
    "_dispatch_once_f",
    "_inet_aton",
    "_pthread_mutexattr_destroy",
    "_pthread_mutexattr_settype",
    "_mkfifoat",
    "_mknodat",  # macOS 13; CPython checks for them before calling
}


def weak_imports(path: Path) -> list[str]:
    """The functions a Mach-O imports weakly from libSystem, over all its architectures."""
    listing = subprocess.run(["nm", "-m", "-u", str(path)], capture_output=True, text=True).stdout
    return sorted(set(re.findall(r"weak external (\S+) \(from libSystem\)", listing)))


def check(root: Path, wordlist: re.Pattern[bytes] | None) -> int:  # noqa: C901 - every check on the image in one pass, each finding printed as it is met
    local = machine()
    published = packaged(root)
    me = getpass.getuser().encode()
    failures: list[str] = []
    notes: dict[str, set[str]] = defaultdict(set)
    others: dict[bytes, set[str]] = defaultdict(set)
    xattrs: dict[str, int] = defaultdict(int)
    targets: dict[str, tuple[int, ...] | None] = {}
    weak: dict[str, list[str]] = {}
    commands: list[str] = []
    files = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames) + [d for d in dirnames if wordlist]:
            path = Path(dirpath) / name
            rel = str(path.relative_to(root))
            if wordlist and (m := wordlist.search(rel.encode())):
                where = failures.append if ours(rel) else None
                text = f"{rel}: its name has {m.group().decode()!r}"
                if where:
                    where(text)
                else:
                    notes[m.group().decode().lower()].add(rel)
            if name == "wavescribe" and name in filenames:
                commands.append(rel)
            if name not in filenames or path.is_symlink():
                continue
            files += 1
            if (name in RUNTIME_NAMES or name.endswith(RUNTIME_ENDINGS)) and rel not in published:
                failures.append(f"{rel}: a file a running Wavescribe or the build machine writes")
            data = path.read_bytes()
            if data[:4] in MACHO:
                targets[rel] = deployment_target(path)
                weak[rel] = [f for f in weak_imports(path) if f not in WEAK_OK]
            if name.endswith(".pyc") and data[4:8] != b"\x01\x00\x00\x00":
                failures.append(f"{rel}: bytecode the build didn't write (not unchecked-hash)")
            for what, needle in local.items():
                if needle in data:
                    failures.append(f"{rel}: names {what}")
            for m in USERS.finditer(data):
                if m.group(1) != me:
                    others[m.group(0)].add(rel)
            for m in TEMP.finditer(data):
                others[m.group(0)[:40]].add(rel)
            if wordlist:
                found = {
                    m.group().decode(errors="replace").lower() for m in wordlist.finditer(data)
                }
                for word in sorted(found):
                    if ours(rel):
                        failures.append(f"{rel}: has {word!r}")
                    else:
                        notes[word].add(rel)
    print(f"image: {files} files read")
    if commands == [COMMAND]:
        print(f"image: one wavescribe command, {COMMAND}")
    else:
        failures.append(f"wavescribe commands: {', '.join(commands) or 'none'}; only {COMMAND}")
    info = plistlib.loads((root / "Wavescribe.app/Contents/Info.plist").read_bytes())
    floor = version(info["LSMinimumSystemVersion"])
    named = sorted({t for t in targets.values() if t})
    shown = ".".join(map(str, floor))
    for rel, target in sorted(targets.items()):
        if target is None:
            failures.append(f"{rel}: a program or library that names no macOS version")
        elif target > floor:
            failures.append(f"{rel}: needs macOS {'.'.join(map(str, target))}, newer than {shown}")
    print(
        f"image: {len(targets)} programs and libraries, for macOS "
        f"{'.'.join(map(str, named[0]))} to {'.'.join(map(str, named[-1]))}; "
        f"the app's minimum is {shown}"
    )
    for rel, functions in sorted(weak.items()):
        if functions:
            failures.append(
                f"{rel}: imports from libSystem what macOS {shown} may lack, weakly "
                f"(a call crashes there): {', '.join(functions)}"
            )
    print(
        f"image: none of them imports weakly from libSystem a function outside the known "
        f"{len(WEAK_OK)}"
        if not any(weak.values())
        else f"image: {sum(1 for f in weak.values() if f)} of them import weakly from libSystem "
        "what older macOS may lack"
    )
    listed = subprocess.run(["xattr", "-r", str(root)], capture_output=True, text=True).stdout
    for line in listed.splitlines():
        xattrs[line.rsplit(": ", 1)[-1]] += 1
    if others:
        print("image: other projects' build paths, as their published binaries carry them:")
        for path, rels in sorted(others.items(), key=lambda kv: -len(kv[1]))[:12]:
            print(f"  {path.decode(errors='replace')}  ({len(rels)} files)")
    for attr, n in sorted(xattrs.items()):
        print(f"image: {n} files and folders carry the extended attribute {attr}")
    for word, rels in sorted(notes.items()):
        some = ", ".join(sorted(rels)[:3]) + (f" and {len(rels) - 3} more" if len(rels) > 3 else "")
        print(f"image: note: {word!r} is in other projects' files only: {some}")
    for line in failures:
        print(f"image: {line}", file=sys.stderr)
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("image", type=Path)
    ap.add_argument("--words", type=Path, help="one word per line that must appear nowhere")
    args = ap.parse_args()
    wordlist = words(args.words) if args.words else None
    with tempfile.TemporaryDirectory() as mount:
        subprocess.run(
            [
                "hdiutil",
                "attach",
                "-quiet",
                "-readonly",
                "-nobrowse",
                "-noautoopen",
                "-mountpoint",
                mount,
                str(args.image),
            ],
            check=True,
        )
        try:
            return check(Path(mount), wordlist)
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", mount], check=False)


if __name__ == "__main__":
    sys.exit(main())
