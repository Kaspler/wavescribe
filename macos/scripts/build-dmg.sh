#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Packs the signed Wavescribe.app from build-app.sh into a disk image with a link to
# Applications, to drag it into, and Read Me First.txt, the steps of the first open of an app
# not signed by a registered developer; then checks the image with check-image.py (`--words FILE`
# is passed on to it).
#
#   macos/scripts/build-dmg.sh [--words FILE]
#       result: $BUILD_DIR/Wavescribe-<version>.dmg and its .sha256

# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

APP="${BUILD_DIR}/Wavescribe.app"
[[ -d "${APP}" ]] || die "build the app first: build-app.sh"
codesign --verify --strict --deep "${APP}" || die "the app's signature does not verify"
VERSION="$(plutil -extract CFBundleShortVersionString raw "${APP}/Contents/Info.plist")"

STAGE="${BUILD_DIR}/dmg"
MOUNT="${BUILD_DIR}/dmg-mount"
RW="${BUILD_DIR}/dmg-rw.dmg"
DMG="${BUILD_DIR}/Wavescribe-${VERSION}.dmg"
rm -rf "${STAGE}" "${RW}" "${DMG}" "${DMG}.sha256"
mkdir -p "${STAGE}"
ditto "${APP}" "${STAGE}/Wavescribe.app"
ln -s /Applications "${STAGE}/Applications"
cp "${MACOS_DIR}/image/read-me-first.txt" "${STAGE}/Read Me First.txt"

say "writing ${DMG##*/} (LZMA, a few minutes)"
hdiutil create -quiet -volname "Wavescribe ${VERSION}" -srcfolder "${STAGE}" -fs APFS \
    -format UDRW "${RW}"
# The volume's icon is the app's: .VolumeIcon.icns, and the custom-icon flag (0x0400 in the
# Finder flags) on the volume's root.
mkdir -p "${MOUNT}"
# A step that fails while the image is attached still detaches it, so the next run can attach.
trap 'hdiutil detach -quiet "${MOUNT}" 2>/dev/null || true' EXIT
hdiutil attach -quiet -nobrowse -noautoopen -mountpoint "${MOUNT}" "${RW}"
cp "${APP}/Contents/Resources/AppIcon.icns" "${MOUNT}/.VolumeIcon.icns"
xattr -wx com.apple.FinderInfo \
    "0000000000000000040000000000000000000000000000000000000000000000" "${MOUNT}"
hdiutil detach -quiet "${MOUNT}"
trap - EXIT
hdiutil convert -quiet "${RW}" -format ULMO -o "${DMG}"
hdiutil verify -quiet "${DMG}" || die "the disk image does not verify"
rm -rf "${STAGE}" "${RW}" "${MOUNT}"
(cd "${BUILD_DIR}" && shasum -a 256 "${DMG##*/}" > "${DMG##*/}.sha256")

say "checking the image for traces of this machine"
"${BUILD_DIR}/python/bin/python3" -I -B "${MACOS_DIR}/scripts/check-image.py" "${DMG}" "$@" ||
    die "the image carries something of this machine (above)"

say "done: ${DMG}, $(size_mb "${DMG}") MB"
