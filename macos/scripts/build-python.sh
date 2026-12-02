#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Builds the app's Python: the pinned relocatable CPython 3.12 with Wavescribe and the versions
# uv.lock pins installed straight into it (no virtual environment, so no absolute paths).
#
#   macos/scripts/build-python.sh          result in $BUILD_DIR/python (default macos/build)
#
# Needs uv. Set UV_OFFLINE=1 to install only from uv's cache.

# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

# Bytecode is written once, at the end, by compileall.
export PYTHONDONTWRITEBYTECODE=1

command -v uv >/dev/null || die "uv is needed: https://docs.astral.sh/uv/"
command -v zstd >/dev/null || die "zstd is needed to read the full Python archive (brew install zstd)"

fetch "${PBS_URL}/${PBS_STRIPPED//+/%2B}" "${PBS_STRIPPED}" "${PBS_STRIPPED_SHA256}"
fetch "${PBS_URL}/${PBS_FULL//+/%2B}" "${PBS_FULL}" "${PBS_FULL_SHA256}"

PY_DIR="${BUILD_DIR}/python"
WORK="${BUILD_DIR}/python-work"
rm -rf "${PY_DIR}" "${WORK}"
mkdir -p "${WORK}"

say "unpacking CPython ${PBS_PYTHON} (${PBS_RELEASE})"
tar -xzf "${DOWNLOADS}/${PBS_STRIPPED}" -C "${WORK}"
mv "${WORK}/python" "${PY_DIR}"
PY="${PY_DIR}/bin/python3"
"${PY}" -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version'

# The licence texts of CPython and of the libraries built into it ship only in the full archive.
LICENSES="${BUILD_DIR}/licenses/python"
rm -rf "${LICENSES}"
mkdir -p "${LICENSES}"
zstd -dc "${DOWNLOADS}/${PBS_FULL}" | tar -xf - -C "${WORK}" python/licenses python/PYTHON.json
cp "${WORK}"/python/licenses/* "${LICENSES}/"
cp "${WORK}/python/PYTHON.json" "${LICENSES}/PYTHON.json"

say "exporting the locked dependencies"
(cd "${REPO_DIR}" && uv export --frozen --no-dev --no-emit-project --format requirements-txt \
    --output-file "${WORK}/requirements.txt" >/dev/null)

say "installing the locked dependencies"
# The wheels built for the app's minimum macOS, not those for the macOS the build runs on: uv
# picks among the locked wheels as for an Apple-silicon Mac running MACOS_MIN.
MACOSX_DEPLOYMENT_TARGET="${MACOS_MIN}" uv pip install --quiet --python "${PY}" \
    --python-platform aarch64-apple-darwin --no-deps --require-hashes \
    --requirement "${WORK}/requirements.txt"

say "building and installing Wavescribe"
uv build --quiet --wheel --out-dir "${WORK}/dist" "${REPO_DIR}"
uv pip install --quiet --python "${PY}" --no-deps "${WORK}"/dist/wavescribe-*.whl
# A test build carries its own version, the commit's (build_version in common.sh), which the
# package reads from _test_build.py; a release carries pyproject's and has no such file.
PACKAGE="${PY_DIR}/lib/python3.12/site-packages/wavescribe"
BUILD_VERSION="$(build_version)"
if [[ "${BUILD_VERSION}" != "$(project_version)" ]]; then
    say "a test build, version ${BUILD_VERSION}"
    printf '"""A test build of the Mac app: its own version."""\n\nVERSION = "%s"\n' \
        "${BUILD_VERSION}" > "${PACKAGE}/_test_build.py"
fi
SAYS="$("${PY}" -I -B -c 'import wavescribe; print(wavescribe.__version__)')"
[[ "${SAYS}" == "${BUILD_VERSION}" ]] ||
    die "the installed Wavescribe says version ${SAYS}, and this checkout builds ${BUILD_VERSION}"
# The app's own guide, beside the guides the wheel puts in the package's docs/ (the page lists
# it first): its links to them lose the ../docs/ they need in the repository.
GUIDES="${PY_DIR}/lib/python3.12/site-packages/wavescribe/docs"
mkdir -p "${GUIDES}"
sed 's|](\.\./docs/|](|g' "${MACOS_DIR}/MAC_APP.md" > "${GUIDES}/MAC_APP.md"
# Each of its links must name a guide the package carries, and a section that guide has, as the
# page reads them: a section renamed in another guide would otherwise leave a dead link.
"${PY}" -I -B - "${GUIDES}" <<'PYEOF' || die "the app's guide has a link to nothing"
import re, sys
from pathlib import Path
from wavescribe.guides import outline
folder = Path(sys.argv[1])
own = (folder / "MAC_APP.md").read_text()
title, _ = outline(own)
bad = [] if title else ["MAC_APP.md has no title"]
for target, anchor in re.findall(r"\]\(([^)#:\s]*\.md)?(?:#([^)\s]+))?\)", own):
    file = folder / (target or "MAC_APP.md")
    if not file.is_file():
        bad.append(f"{target}: not in the package")
    elif anchor and anchor not in {s["anchor"] for s in outline(file.read_text())[1]}:
        bad.append(f"{target or 'MAC_APP.md'}#{anchor}: no such section")
for line in dict.fromkeys(bad):
    print(f"MAC_APP.md: {line}", file=sys.stderr)
sys.exit(1 if bad else 0)
PYEOF

# No installed wheel may need a newer macOS than the app's minimum.
"${PY}" - "${MACOS_MIN}" <<'EOF'
import re, sys, importlib.metadata as md
floor = tuple(int(x) for x in sys.argv[1].split("."))
bad = []
for dist in md.distributions():
    wheel = dist.read_text("WHEEL") or ""
    for tag in re.findall(r"^Tag: .*?macosx_(\d+)_(\d+)_", wheel, re.M):
        if tuple(map(int, tag)) > floor:
            bad.append(f"{dist.metadata['Name']} needs macOS {tag[0]}.{tag[1]}")
if bad:
    sys.exit("wheels newer than the minimum macOS: " + "; ".join(sorted(set(bad))))
EOF

say "trimming"
# Installers, the Tk GUI toolkit and the C headers: Wavescribe uses none of them at runtime.
SP="${PY_DIR}/lib/python3.12"
rm -rf "${SP}/site-packages/pip" "${SP}"/site-packages/pip-*.dist-info "${SP}/ensurepip" \
    "${SP}/tkinter" "${SP}/idlelib" "${SP}/turtledemo" "${SP}/turtle.py" \
    "${SP}"/lib-dynload/_tkinter.* "${PY_DIR}"/lib/tcl* "${PY_DIR}"/lib/tk* \
    "${PY_DIR}"/lib/itcl* "${PY_DIR}"/lib/thread* "${PY_DIR}"/lib/libtcl* "${PY_DIR}"/lib/libtk* \
    "${PY_DIR}/include" "${PY_DIR}/share"
# The packages' own test suites.
find "${SP}/site-packages" -type d -name tests -prune -exec rm -rf {} +
# LGPL or GPL native code that Wavescribe doesn't need: soundfile (libsndfile; transformers and
# librosa check whether it is installed), and scipy.odr with the GCC runtime libraries only it
# loads.
"${PY}" - "${SP}/site-packages" soundfile <<'EOF'
import importlib.metadata as md, shutil, sys
from pathlib import Path
site = Path(sys.argv[1])
for name in sys.argv[2:]:
    files = md.distribution(name).files or []
    for f in files:
        path = site / f
        if path.is_file() or path.is_symlink():
            path.unlink()
    # The folders those files were in, once no file is left in them.
    for top in {site / f.parts[0] for f in files if len(f.parts) > 1}:
        if top.is_dir() and not any(p.is_file() for p in top.rglob("*")):
            shutil.rmtree(top)
EOF
rm -rf "${SP}/site-packages/scipy/odr" "${SP}"/site-packages/scipy/.dylibs/libgfortran.* \
    "${SP}"/site-packages/scipy/.dylibs/libquadmath.* "${SP}"/site-packages/scipy/.dylibs/libgcc_s.*
if find "${SP}/site-packages" \( -name '*.so' -o -name '*.dylib' \) -print0 | xargs -0 otool -L |
    grep -qE 'libgfortran|libquadmath|libgcc_s|libsndfile'; then
    die "a library still links code that was left out"
fi

# What Wavescribe never runs: whole packages other packages require only for their own command
# lines or for parts Wavescribe doesn't use, tools, headers, other models' code (each rule and
# what it saved in the log).
"${PY}" -I -B "${MACOS_DIR}/scripts/slim-python.py" "${PY_DIR}" || die "trimming failed"

# LGPL code that runs inside Wavescribe's process ships with its exact source: python-soxr with
# libsoxr (transformers imports it). Its sdist, as uv.lock pins it, is kept with the release.
SOURCES="${BUILD_DIR}/sources/python"
rm -rf "${SOURCES}"
mkdir -p "${SOURCES}"
# shellcheck disable=SC2043 # one package today; the loop takes the next one as it comes
for pkg in soxr; do
    read -r url sha < <("${PY}" - "${REPO_DIR}/uv.lock" "${pkg}" <<'EOF'
import sys, tomllib
lock = tomllib.load(open(sys.argv[1], "rb"))
sdist = next(p for p in lock["package"] if p["name"] == sys.argv[2])["sdist"]
print(sdist["url"], sdist["hash"].removeprefix("sha256:"))
EOF
    )
    fetch "${url}" "${url##*/}" "${sha}"
    cp "${DOWNLOADS}/${url##*/}" "${SOURCES}/"
done
# Console scripts carry the build machine's absolute path in their first line: keep only the
# interpreter, and add a launcher that finds it relative to itself.
find "${PY_DIR}/bin" -mindepth 1 ! -name python3.12 ! -name python3 ! -name python -delete
cat > "${PY_DIR}/bin/wavescribe" <<'EOF'
#!/bin/sh
# Runs Wavescribe with the Python beside this file.
exec "$(cd "$(dirname "$0")" && pwd -P)/python3" -I -B -m wavescribe "$@"
EOF
chmod 755 "${PY_DIR}/bin/wavescribe"
# Install records that name the build folder or the time of the build, so that two builds of one
# commit give the same files: direct_url.json, uv's cache stamp, and each RECORD's lines for the
# files removed above (a console script's hash covers its first line, the build folder).
find "${SP}/site-packages" \( -name direct_url.json -o -name uv_cache.json \) \
    -path '*.dist-info/*' -delete
"${PY}" -I -B - "${SP}/site-packages" <<'EOF'
import csv, sys
from pathlib import Path
site = Path(sys.argv[1])
for record in site.glob("*.dist-info/RECORD"):
    lines = record.read_text().splitlines(keepends=True)
    def kept(line):
        name = next(csv.reader([line]))[0]
        return not name.startswith("../../../bin/") and (site / name).exists()
    record.write_text("".join(line for line in lines if kept(line)))
EOF

say "precompiling bytecode"
# Compiled once here, so nothing writes inside the app at runtime (the app runs Python with
# PYTHONDONTWRITEBYTECODE=1). unchecked-hash: valid whatever the files' dates after copying.
# The build folder is stripped from the paths compiled in; Python records the real path on import.
# One process, in order: in parallel workers a file's bytecode can depend on which files the same
# worker compiled before it, so two builds would differ.
"${PY}" -m compileall -q -f --invalidation-mode unchecked-hash -s "${PY_DIR}" "${SP}" \
    > "${WORK}/compileall.log" 2>&1 || true
failed=$(grep -c '^\*\*\*' "${WORK}/compileall.log" || true)
[[ "${failed}" == 0 ]] || say "${failed} files did not compile: see ${WORK}/compileall.log"

# Every Mach-O file arm64 only, with its local symbols stripped, and signed again (ad hoc) so
# that it runs; then the Python must still start and load its native modules.
before=$(size_mb "${PY_DIR}")
find "${PY_DIR}" -type f \( -name '*.so' -o -name '*.dylib' -o -path "${PY_DIR}/bin/python3.12" \) \
    -print0 | while IFS= read -r -d '' f; do
    if [[ "$(lipo -archs "${f}")" == *" "* ]]; then lipo "${f}" -thin arm64 -output "${f}"; fi
    strip -x "${f}" 2>/dev/null || true
    codesign --force --sign - --timestamp=none "${f}" 2>/dev/null || die "couldn't sign ${f}"
done
"${PY}" -I -B -c "import ssl, sqlite3, ctypes, numpy, scipy.signal, onnxruntime, mlx.core" ||
    die "the Python doesn't run after stripping"
say "Mach-O files thinned and stripped: ${before} MB to $(size_mb "${PY_DIR}") MB"

no_local_paths "${PY_DIR}"

macho=$(find "${PY_DIR}" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0 |
    xargs -0 file | grep -c 'Mach-O' || true)
say "done: ${PY_DIR}, $(size_mb "${PY_DIR}") MB, ${macho} Mach-O files"
