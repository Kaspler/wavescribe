#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Builds the Mac app's release from a clean checkout in one go: the Python, ffmpeg, the receiver
# tools, the app and the disk image, which check-image.py then checks. Gathers in
# $BUILD_DIR/release what the release carries:
#   - Wavescribe-<version>.dmg, the disk image;
#   - the exact source archives of the LGPL and GPL parts: FFmpeg's and libopus's, librtlsdr's
#     and libusb's, as pinned, and python-soxr's sdist (libsoxr is inside it), as uv.lock pins it;
#   - wavescribe-<version>-macos.tar.gz, the scripts that built the app (macos/ at this commit);
#   - Wavescribe-<version>-app-files.txt, the SHA-256 of every file in the app;
#   - SHA256SUMS of all of these.
#
#   macos/scripts/build-release.sh [--words FILE]    (--words goes to check-image.py)

# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

[[ -z "$(git -C "${REPO_DIR}" status --porcelain)" ]] ||
    die "the checkout has changes: a release is built from a clean checkout"
# The release's tag is the version's: 0.1.0a2 is v0.1.0-alpha.2, 1.2.0rc1 is v1.2.0-rc.1.
RELEASE_VERSION="$(project_version)"
WANT="$(release_tag "${RELEASE_VERSION}")"
TAG="$(git -C "${REPO_DIR}" describe --tags --exact-match HEAD 2>/dev/null || true)"
[[ -z "${TAG}" || "${TAG}" == "${WANT}" ]] ||
    die "the checkout is at ${TAG}, and version ${RELEASE_VERSION} is released as ${WANT}"
# At the tag, the version itself; elsewhere a test build's, with the commit (common.sh), which
# the files' names carry too.
VERSION="$(build_version)"

"${MACOS_DIR}/scripts/build-python.sh"
"${MACOS_DIR}/scripts/build-ffmpeg.sh"
"${MACOS_DIR}/scripts/build-rtlsdr.sh"
"${MACOS_DIR}/scripts/build-app.sh"
"${MACOS_DIR}/scripts/build-dmg.sh" "$@"

APP="${BUILD_DIR}/Wavescribe.app"
RELEASE="${BUILD_DIR}/release"
rm -rf "${RELEASE}"
mkdir -p "${RELEASE}"
cp "${BUILD_DIR}/Wavescribe-${VERSION}.dmg" "${RELEASE}/"
cp "${BUILD_DIR}"/sources/ffmpeg/*.tar.* "${BUILD_DIR}"/sources/rtlsdr/*.tar.* \
    "${BUILD_DIR}"/sources/python/*.tar.gz "${RELEASE}/"
git -C "${REPO_DIR}" archive --format=tar.gz --prefix="wavescribe-${VERSION}-macos/" \
    -o "${RELEASE}/wavescribe-${VERSION}-macos.tar.gz" HEAD macos
(
    cd "${APP}"
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256
    find . -type l -print0 | LC_ALL=C sort -z | while IFS= read -r -d '' link; do
        printf 'link  %s -> %s\n' "${link}" "$(readlink "${link}")"
    done
) > "${RELEASE}/Wavescribe-${VERSION}-app-files.txt"
(cd "${RELEASE}" && shasum -a 256 -- * > SHA256SUMS)

REPOSITORY="$(sed -n 's/^Repository = "\(.*\)"$/\1/p' "${REPO_DIR}/pyproject.toml" | head -1)"
DMG="Wavescribe-${VERSION}.dmg"
say "done"
echo
echo "The release's files are in ${RELEASE}:"
(cd "${RELEASE}" && ls -1 | sed 's/^/    /')
echo
echo "The image's SHA-256: $(cut -d' ' -f1 "${BUILD_DIR}/${DMG}.sha256")"
echo
if [[ -n "${TAG}" ]]; then
    PRE=""
    [[ "${VERSION}" =~ [a-z] ]] && PRE=", marked as a pre-release"
    echo "Next:"
    echo "  1. Open ${RELEASE}/${DMG}, drag Wavescribe into Applications and open it, as"
    echo "     macos/README.md says under \"Opening the app the first time\"."
    echo "  2. Push the tag: git push origin ${TAG}"
    echo "  3. Create the release of ${TAG}${PRE}, with every file in ${RELEASE}"
    echo "     attached: ${REPOSITORY}/releases/new?tag=${TAG}"
else
    echo "This checkout isn't at a tag, so the notices point at the build folder rather than a"
    echo "release: these files are for testing, and carry a test build's own version,"
    echo "${VERSION}. A release is built from a checkout at its tag (${WANT} for"
    echo "${RELEASE_VERSION})."
fi
