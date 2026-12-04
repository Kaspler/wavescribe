# SPDX-License-Identifier: Apache-2.0
"""Leaves out of the app's Python what Wavescribe never runs, and says how much each rule saved.

usage: python3 -I -B slim-python.py PY_DIR

The one place the app's Python is trimmed. Run with the app's own Python, after the packages
are installed and before their bytecode is compiled. Licence files inside a folder that goes, of
a package that stays, are kept, unless nothing of what they cover ships. Exits non-zero when a
library still links one that was left out.
"""

from __future__ import annotations

import importlib.metadata as md
import pickle
import re
import shutil
import subprocess
import sys
from pathlib import Path

PY = Path(sys.argv[1]).resolve()
SP = PY / "lib/python3.12/site-packages"
LICENCE = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|AUTHORS|COPYRIGHT|THIRD.?PARTY.?NOTICES)", re.I)
saved: list[tuple[str, int]] = []


def size(p: Path) -> int:
    if p.is_symlink() or p.is_file():
        return p.lstat().st_size
    return sum(f.lstat().st_size for f in p.rglob("*") if f.is_file() or f.is_symlink())


def remove(paths: list[Path], rule: str, licences: bool = True) -> None:
    """Files and folders; with `licences` False, their licence files go too."""
    kept = LICENCE.match if licences else (lambda _name: None)
    total = 0
    for p in paths:
        if not (p.exists() or p.is_symlink()):
            continue
        if p.is_dir() and not p.is_symlink():
            for f in p.rglob("*"):
                if (f.is_file() or f.is_symlink()) and not kept(f.name):
                    total += size(f)
                    f.unlink()
            for d in sorted((d for d in p.rglob("*") if d.is_dir()), key=lambda x: -len(str(x))):
                if not any(d.iterdir()):
                    d.rmdir()
            if not any(p.iterdir()):
                p.rmdir()
        elif not kept(p.name):
            total += size(p)
            p.unlink()
    saved.append((rule, total))


def drop(names: list[str], rule: str) -> None:
    """Whole distributions, their licences with them: nothing of them ships."""
    total = 0
    for name in names:
        dist = md.distribution(name)  # one that isn't installed is an error: the list is stale
        files = [SP / f for f in dist.files or []]
        tops = {SP / f.relative_to(SP).parts[0] for f in files if len(f.relative_to(SP).parts) > 1}
        for f in files:
            if f.is_file() or f.is_symlink():
                total += size(f)
                f.unlink()
        for top in tops:
            if top.is_dir() and not any(p.is_file() for p in top.rglob("*")):
                shutil.rmtree(top)
    saved.append((rule, total))


sys.path[:] = [str(SP)] + [p for p in sys.path if "site-packages" not in p]

# What no Python program here runs: the installers, the Tk GUI toolkit, the C headers.
LIB = PY / "lib"
STDLIB = LIB / "python3.12"
remove(
    [
        SP / "pip",
        *SP.glob("pip-*.dist-info"),
        STDLIB / "ensurepip",
        STDLIB / "tkinter",
        STDLIB / "idlelib",
        STDLIB / "turtledemo",
        STDLIB / "turtle.py",
        *(STDLIB / "lib-dynload").glob("_tkinter.*"),
        *(
            p
            for name in ("tcl", "tk", "itcl", "thread", "libtcl", "libtk")
            for p in LIB.glob(name + "*")
        ),
        PY / "include",
        PY / "share",
    ],
    "pip, Tk and IDLE, the C headers",
    licences=False,
)
remove(
    [d for d in SP.rglob("tests") if d.is_dir()], "the packages' own test suites", licences=False
)
# LGPL or GPL native code that Wavescribe doesn't need: soundfile (libsndfile; transformers and
# librosa check whether it is installed), and scipy.odr with the GCC runtime libraries only it
# loads.
drop(["soundfile"], "soundfile with libsndfile (LGPL)")
dylibs = SP / "scipy/.dylibs"
remove(
    [
        SP / "scipy/odr",
        *(
            f
            for name in ("libgfortran", "libquadmath", "libgcc_s")
            for f in dylibs.glob(name + ".*")
        ),
    ],
    "scipy.odr with the GCC runtime libraries (GPL with the runtime exception, and LGPL)",
    licences=False,
)

# Whole distributions nothing imports while Wavescribe runs: installed only as other packages'
# requirements for parts of them Wavescribe doesn't use.
drop(
    ["scikit-learn", "narwhals", "threadpoolctl"],
    "scikit-learn, narwhals, threadpoolctl (librosa.segment and .decompose only)",
)
drop(
    [
        "typer",
        "rich",
        "pygments",
        "markdown-it-py",
        "mdurl",
        "shellingham",
        "click",
        "pydantic",
        "pydantic-core",
        "annotated-types",
        "annotated-doc",
        "typing-inspection",
    ],
    "typer, rich, click, pydantic and theirs (other packages' command lines)",
)
drop(
    ["requests", "urllib3", "charset-normalizer"],
    "requests, urllib3, charset-normalizer (pooch's downloader)",
)
drop(["sounddevice"], "sounddevice with PortAudio (playing audio from Python)")

# Inside packages that stay.
tm = SP / "transformers/models"
remove(
    [
        f
        for f in tm.rglob("*.py")
        if f.name.startswith(("modeling_", "modular_")) and f.parent.name != "auto"
    ],
    "transformers: each model's PyTorch code (needs torch, which isn't installed)",
)
ort = SP / "onnxruntime"
remove(
    [ort / "transformers", ort / "quantization", ort / "tools", ort / "datasets", ort / "backend"],
    "onnxruntime: optimisation and quantisation tools, sample data",
)
remove(
    list((ort / "capi").glob("libonnxruntime.*.dylib")),
    "onnxruntime: the C API library (the Python binding doesn't link it)",
)
lt = SP / "ai_edge_litert"
remove(
    [lt / "libLiteRt.dylib", lt / "libLiteRtMetalAccelerator.dylib", lt / "aot", lt / "tools"],
    "ai_edge_litert: the CompiledModel runtime, Metal accelerator, AOT compiler and tools "
    "(the Interpreter loads none of them)",
)
remove(
    [SP / "mlx/include", SP / "mlx/share", SP / "mlx/lib/libjaccl.dylib"],
    "mlx: C++ headers, CMake files, the distributed backend",
)
ma = SP / "mlx_audio"
# mlx_audio.stt.models.wav2vec (and mms through it) imports mlx_audio.tts.utils, which stays.
remove(
    [
        ma / "tts/models",
        ma / "tts/audio_player.py",
        ma / "tts/generate.py",
        ma / "tts/continuous.py",
        ma / "sts",
        ma / "codec",
        ma / "music",
    ],
    "mlx_audio: speech synthesis models, speech-to-speech, codecs, music",
)
remove(
    [PY / "lib/libpython3.12.dylib", PY / "lib/pkgconfig"],
    "libpython3.12.dylib (the python3.12 program has Python built in; nothing links it)",
)
# librosa's lazy_loader reads its __init__.pyi files when imported: those stay.
remove(
    [
        f
        for f in SP.rglob("*")
        if f.is_file()
        and f.suffix
        in (".pyi", ".h", ".hpp", ".pxd", ".pyx", ".pxi", ".tp", ".c", ".cpp", ".cu", ".cuh", ".a")
        and not (f.suffix == ".pyi" and f.relative_to(SP).parts[0] == "librosa")
    ],
    "type stubs, C and C++ headers and sources, Cython sources, static libraries",
)
remove(
    [
        d
        for d in SP.rglob("*")
        if d.is_dir()
        and d.name in ("test", "testing_data")
        and "numpy" not in d.relative_to(SP).parts
    ],
    "the remaining test folders",
)
remove(
    [PY / "lib/python3.12/lib2to3", PY / "lib/python3.12/pydoc_data"],
    "the standard library's lib2to3 and pydoc's help topics",
)

# Babel's CLDR files keep only the display names Wavescribe reads (``language_name``).
babel = SP / "babel/locale-data"
before = size(babel)
KEEP = {
    "languages",
    "territories",
    "scripts",
    "variants",
    "locale_display_names",
    "locale_display_pattern",
    "locale_separator",
    "parent_exceptions",
    "_version",
}
for f in sorted(babel.glob("*.dat")):
    data = pickle.loads(f.read_bytes())
    f.write_bytes(pickle.dumps({k: v for k, v in data.items() if k in KEEP}, protocol=4))
saved.append(
    ("babel: only the display names of languages, territories and scripts", before - size(babel))
)

# Nothing left may link a library that was left out.
machos = sorted(
    f
    for f in PY.rglob("*")
    if f.is_file()
    and not f.is_symlink()
    and (f.suffix in (".so", ".dylib") or f == PY / "bin/python3.12")
)
gone = (
    "libonnxruntime.",
    "libLiteRt.dylib",
    "libLiteRtMetalAccelerator",
    "libjaccl",
    "libpython3.12.dylib",
    "libportaudio",
    "libsndfile",
    "libgfortran",
    "libquadmath",
    "libgcc_s",
)
links = subprocess.run(["otool", "-L", *map(str, machos)], capture_output=True, text=True).stdout
bad = sorted(
    {
        line.split()[0]
        for line in links.splitlines()
        if line.startswith("\t") and any(g in line for g in gone)
    }
)
if bad:
    sys.exit("a library still links one that was left out: " + ", ".join(bad))

for rule, total in sorted(saved, key=lambda r: -r[1]):
    print(f"  {total / 1e6:6.1f} MB  {rule}")
print(f"  {sum(t for _, t in saved) / 1e6:6.1f} MB left out")
