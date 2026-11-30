#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Builds the receiver tools the server runs, rtl_sdr, rtl_power and rtl_test, from the pinned
# librtlsdr and libusb sources. They are separate programs, as on any system that has them:
# librtlsdr (GPL-2.0-or-later) and libusb (LGPL-2.1-or-later) are libraries beside them, which
# only these programs load.
#
#   macos/scripts/build-rtlsdr.sh      result in $BUILD_DIR/rtlsdr (default macos/build)
#
# Needs Xcode's command-line tools.

# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

fetch "${RTLSDR_URL}" "librtlsdr-${RTLSDR_VERSION}.tar.gz" "${RTLSDR_SHA256}"
fetch "${LIBUSB_URL}" "libusb-${LIBUSB_VERSION}.tar.bz2" "${LIBUSB_SHA256}"

SRC="${BUILD_DIR}/src"
DEPS="${BUILD_DIR}/rtlsdr-deps"
OUT="${BUILD_DIR}/rtlsdr"
R="${SRC}/librtlsdr-${RTLSDR_VERSION}"
JOBS="$(sysctl -n hw.ncpu)"
# A function macOS declares only for releases after the minimum would be a weak import there,
# missing on older systems: calling it unchecked crashes. Such a call fails the build instead.
FLAGS=(-O2 -mmacosx-version-min="${MACOS_MIN}" -Werror=unguarded-availability-new)
TOOLS=(rtl_sdr rtl_power rtl_test)
rm -rf "${R}" "${SRC}/libusb-${LIBUSB_VERSION}" "${DEPS}" "${OUT}"
mkdir -p "${SRC}" "${DEPS}" "${OUT}"
tar -xzf "${DOWNLOADS}/librtlsdr-${RTLSDR_VERSION}.tar.gz" -C "${SRC}"
tar -xjf "${DOWNLOADS}/libusb-${LIBUSB_VERSION}.tar.bz2" -C "${SRC}"

say "building libusb ${LIBUSB_VERSION}"
(
    cd "${SRC}/libusb-${LIBUSB_VERSION}"
    # pipe2 is declared from macOS 27 on, and libusb uses it, unchecked, wherever configure
    # finds it: told it isn't there, libusb uses pipe, which every macOS has.
    ./configure --quiet --prefix="${DEPS}" --enable-shared --disable-static \
        CFLAGS="${FLAGS[*]}" LDFLAGS="-mmacosx-version-min=${MACOS_MIN}" ac_cv_func_pipe2=no \
        > "${DEPS}/libusb-configure.log"
    make -s -j "${JOBS}" > "${DEPS}/libusb-make.log" 2>&1
    make -s install > /dev/null
)
cp "${DEPS}/lib/libusb-1.0.0.dylib" "${OUT}/"
install_name_tool -id @rpath/libusb-1.0.0.dylib "${OUT}/libusb-1.0.0.dylib"

# As librtlsdr's own CMake build does it on macOS: the library from librtlsdr.c and the tuner
# drivers, its API exported and the rest hidden, without kernel-driver detaching (Linux only);
# each tool from its source and the convenience functions, linked to the library.
say "building librtlsdr ${RTLSDR_VERSION}"
INCLUDES=(-I"${R}/include" -I"${DEPS}/include/libusb-1.0")
clang "${FLAGS[@]}" -dynamiclib -fvisibility=hidden -Drtlsdr_EXPORTS "${INCLUDES[@]}" \
    "${R}/src/librtlsdr.c" "${R}"/src/tuner_{e4k,fc0012,fc0013,fc2580,r82xx}.c \
    "${OUT}/libusb-1.0.0.dylib" -install_name @rpath/librtlsdr.0.dylib \
    -compatibility_version 1 -current_version "${RTLSDR_VERSION}" -o "${OUT}/librtlsdr.0.dylib" \
    2> "${DEPS}/librtlsdr-build.log" ||
    { cat "${DEPS}/librtlsdr-build.log" >&2; die "librtlsdr's build failed"; }
for tool in "${TOOLS[@]}"; do
    clang "${FLAGS[@]}" "${INCLUDES[@]}" -I"${R}/src" "${R}/src/${tool}.c" \
        "${R}/src/convenience/convenience.c" "${OUT}/librtlsdr.0.dylib" \
        -Wl,-rpath,@executable_path -o "${OUT}/${tool}" 2>> "${DEPS}/librtlsdr-build.log" ||
        { cat "${DEPS}/librtlsdr-build.log" >&2; die "${tool}'s build failed"; }
done
strip -x "${OUT}"/rtl_* && strip -x "${OUT}"/*.dylib

say "checking"
no_local_paths "${OUT}"
# Only macOS's own libraries and these two, found beside the programs.
for file in "${OUT}"/*; do
    if otool -L "${file}" | tail -n +2 |
        grep -vE '^\s+(/usr/lib/|/System/|@rpath/(librtlsdr\.0|libusb-1\.0\.0)\.dylib )'; then
        die "${file##*/} links a library outside macOS and this folder"
    fi
    if otool -l "${file}" | grep -A2 LC_RPATH | grep ' path ' | grep -v '@executable_path '; then
        die "${file##*/} searches for libraries outside this folder"
    fi
done
# Each program starts (its libraries load) and says what it needs: run without arguments, it
# opens no receiver. rtl_test lists the receivers on USB, as the server asks it to: that starts
# libusb, and opens none.
for tool in rtl_sdr rtl_power; do
    said="$("${OUT}/${tool}" 2>&1 || true)"
    [[ -n "${said}" && "${said}" != *dyld* && "${said}" != *"not loaded"* ]] ||
        die "${tool} does not start: ${said}"
done
said="$("${OUT}/rtl_test" -d no-such-dongle 2>&1 || true)"
[[ "${said}" == *"No supported devices found."* || "${said}" == *"device(s):"* ]] ||
    die "rtl_test does not list the receivers: ${said:-nothing}"
# Nothing from macOS's C library that only newer releases than the minimum have (a weak import).
for file in "${OUT}"/*; do
    if nm -m -u "${file}" | grep "weak external" | grep "(from libSystem)"; then
        die "${file##*/} imports from libSystem what macOS ${MACOS_MIN} may lack"
    fi
done

# The licence texts and the sources the programs were built from.
LICENSES="${BUILD_DIR}/licenses/rtlsdr"
rm -rf "${LICENSES}" "${BUILD_DIR}/sources/rtlsdr"
mkdir -p "${LICENSES}" "${BUILD_DIR}/sources/rtlsdr"
cp "${R}/COPYING" "${LICENSES}/COPYING.librtlsdr"
cp "${SRC}/libusb-${LIBUSB_VERSION}/COPYING" "${LICENSES}/COPYING.libusb"
cp "${DOWNLOADS}/librtlsdr-${RTLSDR_VERSION}.tar.gz" \
    "${DOWNLOADS}/libusb-${LIBUSB_VERSION}.tar.bz2" "${MACOS_DIR}/pins.sh" \
    "${MACOS_DIR}/scripts/common.sh" "${MACOS_DIR}/scripts/build-rtlsdr.sh" \
    "${BUILD_DIR}/sources/rtlsdr/"

say "done: ${OUT}, $(ls "${OUT}" | tr '\n' ' ')"
