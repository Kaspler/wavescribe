#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Assembles Wavescribe.app from the shell, the Python built by build-python.sh, the ffmpeg built
# by build-ffmpeg.sh and the receiver tools built by build-rtlsdr.sh, and signs it ad hoc.
#
#   macos/scripts/build-app.sh         result in $BUILD_DIR/Wavescribe.app (default macos/build)
#
# Needs Xcode (Swift 6) and the three other builds.

# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

[[ -x "${BUILD_DIR}/python/bin/python3" ]] || die "build the Python first: build-python.sh"
[[ -x "${BUILD_DIR}/ffmpeg/bin/ffmpeg" ]] || die "build ffmpeg first: build-ffmpeg.sh"
[[ -x "${BUILD_DIR}/rtlsdr/rtl_sdr" ]] || die "build the receiver tools first: build-rtlsdr.sh"

# The version is this checkout's (build_version in common.sh: pyproject's for a release, with the
# commit for a test build), as the bundled Wavescribe reports it (`/api/hello`). The build
# number (CFBundleVersion, which macOS compares) is the number of commits up to the one built:
# it grows with every commit, and two builds of one commit share it.
VERSION="$(build_version)"
BUNDLED="$("${BUILD_DIR}/python/bin/python3" -I -B -c \
    'import wavescribe; print(wavescribe.__version__)')"
[[ "${BUNDLED}" == "${VERSION}" ]] ||
    die "the bundled Wavescribe is ${BUNDLED}, this checkout ${VERSION}: build the Python again"
[[ "$(git -C "${REPO_DIR}" rev-parse --is-shallow-repository)" == false ]] ||
    die "a shallow clone counts too few commits for the build number: clone the whole history"
BUILD_NUMBER="$(git -C "${REPO_DIR}" rev-list --count HEAD)"

say "building the shell"
SWIFT=(swift build -c release --arch arm64 --package-path "${MACOS_DIR}/Shell"
    --scratch-path "${BUILD_DIR}/shell")
"${SWIFT[@]}" --quiet
SHELL_BIN="$("${SWIFT[@]}" --show-bin-path)/Wavescribe"

say "writing the third-party notices"
# The notices name the release the sources go with: the tag the checkout is at, if any.
"${BUILD_DIR}/python/bin/python3" -I -B "${MACOS_DIR}/scripts/notices.py" "${BUILD_DIR}" \
    "$(project_repository)" "$(head_tag)"

say "assembling Wavescribe.app"
APP="${BUILD_DIR}/Wavescribe.app"
C="${APP}/Contents"
rm -rf "${APP}"
mkdir -p "${C}/MacOS" "${C}/Helpers" "${C}/Resources/Licenses"
cp "${SHELL_BIN}" "${C}/MacOS/Wavescribe"
strip -x "${C}/MacOS/Wavescribe"
cp "${MACOS_DIR}/Shell/Info.plist" "${C}/Info.plist"
[[ "$(plutil -extract LSMinimumSystemVersion raw "${C}/Info.plist")" == "${MACOS_MIN}" ]] &&
    grep -q "platforms: \[.macOS(\"${MACOS_MIN}\")\]" "${MACOS_DIR}/Shell/Package.swift" ||
    die "Shell/Info.plist and Shell/Package.swift must name macOS ${MACOS_MIN}, as pins.sh does"
plutil -replace CFBundleShortVersionString -string "${VERSION}" "${C}/Info.plist"
plutil -replace CFBundleVersion -string "${BUILD_NUMBER}" "${C}/Info.plist"
printf 'APPL????' > "${C}/PkgInfo"
ditto "${BUILD_DIR}/python" "${C}/Resources/python"
# The Python folder's own command runs it without the app's environment: the app carries one
# command, Resources/bin/wavescribe (below), which check-image.py checks.
rm "${C}/Resources/python/bin/wavescribe"
# The alert sounds the server names in its notifications, where macOS finds a notification's
# sound: the app's resources. A Wavescribe without them builds an app without them.
for caf in "${C}"/Resources/python/lib/python3.12/site-packages/wavescribe/alerts/sounds/*.caf; do
    [[ -f "${caf}" ]] && cp "${caf}" "${C}/Resources/"
done
cp "${BUILD_DIR}/ffmpeg/bin/ffmpeg" "${BUILD_DIR}/ffmpeg/bin/ffprobe" "${C}/Helpers/"
cp "${BUILD_DIR}"/rtlsdr/* "${C}/Helpers/"
mkdir -p "${C}/Resources/bin"
cp "${MACOS_DIR}/Shell/wavescribe" "${C}/Resources/bin/wavescribe"
cp "${BUILD_DIR}/licenses/THIRD-PARTY-NOTICES.txt" "${C}/Resources/Licenses/"
cp "${REPO_DIR}/LICENSE" "${C}/Resources/Licenses/LICENSE.txt"

# The app icon, rendered from macos/icon at each pixel size: 16 px from AppIcon-16.svg, 32 px from
# AppIcon-32.svg (the small cuts, two heavier rings), the rest from AppIcon.svg.
ICONSET="${BUILD_DIR}/AppIcon.iconset"
rm -rf "${ICONSET}"
mkdir -p "${ICONSET}"
for base in 16 32 128 256 512; do
    for mult in 1 2; do
        px=$((base * mult))
        if ((px <= 16)); then
            source="AppIcon-16.svg"
        elif ((px <= 32)); then
            source="AppIcon-32.svg"
        else
            source="AppIcon.svg"
        fi
        name="icon_${base}x${base}.png"
        if ((mult == 2)); then name="icon_${base}x${base}@2x.png"; fi
        sips -s format png -z "${px}" "${px}" "${MACOS_DIR}/icon/${source}" \
            --out "${ICONSET}/${name}" >/dev/null
    done
done
iconutil -c icns "${ICONSET}" -o "${C}/Resources/AppIcon.icns"
cp "${MACOS_DIR}"/icon/MenuBarTemplate*.svg "${C}/Resources/"
"${BUILD_DIR}/python/bin/python3" -I -B "${MACOS_DIR}/scripts/check-icons.py" "${APP}" ||
    die "the app's icons are missing or wrong"

no_local_paths "${APP}"

say "signing ad hoc"
# Inside out: every library and executable first, then the app, which seals the rest.
machos=()
while IFS= read -r -d '' f; do
    [[ "$(file -b "${f}")" == Mach-O* ]] && machos+=("${f}")
done < <(find "${C}/Resources/python" "${C}/Helpers" -type f \
    \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0)
printf '%s\0' "${machos[@]}" | xargs -0 codesign --force --sign - --timestamp=none 2>&1 |
    { grep -v ': replacing existing signature$' || true; }
codesign --force --sign - --timestamp=none "${APP}"
codesign --verify --strict --deep "${APP}" || die "the signature does not verify"
say "signed ${#machos[@]} programs and libraries, then the app"

say "done: ${APP}, $(size_mb "${APP}") MB"
