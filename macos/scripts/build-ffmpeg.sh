#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Builds the app's ffmpeg and ffprobe from the pinned FFmpeg and libopus sources: LGPL (no
# --enable-gpl, no --enable-nonfree), with only the parts Wavescribe uses.
#
#   macos/scripts/build-ffmpeg.sh      result in $BUILD_DIR/ffmpeg (default macos/build)
#
# Needs Xcode's command-line tools and pkg-config.

# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

command -v pkg-config >/dev/null || die "pkg-config is needed (brew install pkgconf)"

fetch "${FFMPEG_URL}" "ffmpeg-${FFMPEG_VERSION}.tar.xz" "${FFMPEG_SHA256}"
fetch "${OPUS_URL}" "opus-${OPUS_VERSION}.tar.gz" "${OPUS_SHA256}"

SRC="${BUILD_DIR}/src"
DEPS="${BUILD_DIR}/ffmpeg-deps"
OUT="${BUILD_DIR}/ffmpeg"
JOBS="$(sysctl -n hw.ncpu)"
FLAGS="-O2 -mmacosx-version-min=${MACOS_MIN}"
rm -rf "${SRC}/ffmpeg-${FFMPEG_VERSION}" "${SRC}/opus-${OPUS_VERSION}" "${DEPS}" "${OUT}"
mkdir -p "${SRC}" "${DEPS}" "${OUT}/bin"
tar -xJf "${DOWNLOADS}/ffmpeg-${FFMPEG_VERSION}.tar.xz" -C "${SRC}"
tar -xzf "${DOWNLOADS}/opus-${OPUS_VERSION}.tar.gz" -C "${SRC}"

say "building libopus ${OPUS_VERSION}"
(
    cd "${SRC}/opus-${OPUS_VERSION}"
    ./configure --quiet --prefix="${DEPS}" --disable-shared --enable-static --disable-doc \
        --disable-extra-programs CFLAGS="${FLAGS}" > "${DEPS}/opus-configure.log"
    make -s -j "${JOBS}" > "${DEPS}/opus-make.log" 2>&1
    make -s install > /dev/null
)

# What Wavescribe asks of ffmpeg: internet streams (HTTP and HTTPS with ICY, HLS with AES-128;
# MP3, MP2, AAC, Vorbis, Opus and FLAC) decoded to 16 kHz mono PCM on a pipe; the speech archive
# written as Ogg Opus and read back; ffprobe on a stream address.
# shellcheck disable=SC2054 # the commas belong to configure's lists, not to the array
CONFIGURE=(
    --disable-everything --disable-autodetect
    --disable-doc --disable-debug --disable-ffplay --disable-avdevice --disable-swscale
    --enable-ffmpeg --enable-ffprobe
    --disable-shared --enable-static
    --enable-network --enable-securetransport --enable-zlib
    --enable-libopus
    --enable-protocol=file,pipe,http,https,httpproxy,tcp,tls,crypto
    --enable-demuxer=mp3,aac,ogg,flac,wav,hls,mpegts,mov,matroska,pcm_s16le
    --enable-decoder=mp3,mp3float,mp2,mp2float,aac,aac_fixed,aac_latm,vorbis,opus,flac,pcm_s16le
    --enable-parser=mpegaudio,aac,aac_latm,vorbis,opus,flac
    --enable-encoder=pcm_s16le,libopus
    --enable-muxer=pcm_s16le,ogg,opus
    --enable-filter=aresample,aformat,anull,atrim
    --extra-cflags="${FLAGS}" --extra-ldflags="-mmacosx-version-min=${MACOS_MIN}"
    --pkg-config-flags=--static
)

say "configuring FFmpeg ${FFMPEG_VERSION}"
(
    cd "${SRC}/ffmpeg-${FFMPEG_VERSION}"
    PKG_CONFIG_PATH="${DEPS}/lib/pkgconfig" ./configure "${CONFIGURE[@]}" > "${DEPS}/ffmpeg-configure.log" ||
        { tail -20 ffbuild/config.log >&2; die "FFmpeg's configure failed"; }
    say "building FFmpeg ${FFMPEG_VERSION}"
    make -j "${JOBS}" ffmpeg ffprobe > "${DEPS}/ffmpeg-make.log" 2>&1 ||
        { tail -30 "${DEPS}/ffmpeg-make.log" >&2; die "FFmpeg's build failed"; }
    cp ffmpeg ffprobe "${OUT}/bin/"
)
strip -x "${OUT}/bin/ffmpeg" "${OUT}/bin/ffprobe"

say "checking"
licence="$("${OUT}/bin/ffmpeg" -hide_banner -L | head -4 | tr -s '\n ' '  ')"
grep -q 'GNU Lesser General Public License' <<< "${licence}" || die "not an LGPL build: ${licence}"
if "${OUT}/bin/ffmpeg" -hide_banner -buildconf | grep -qE -- '--enable-(gpl|nonfree)'; then
    die "the configuration enables GPL or non-free parts"
fi
no_local_paths "${OUT}"
# Only macOS's own libraries and frameworks may be linked.
for exe in ffmpeg ffprobe; do
    if otool -L "${OUT}/bin/${exe}" | tail -n +2 | grep -vE '^\s+(/usr/lib/|/System/Library/)'; then
        die "${exe} links a library outside macOS"
    fi
done

# The licence texts, the exact configuration and the sources the binaries were built from.
LICENSES="${BUILD_DIR}/licenses/ffmpeg"
rm -rf "${LICENSES}" "${BUILD_DIR}/sources/ffmpeg"
mkdir -p "${LICENSES}" "${BUILD_DIR}/sources/ffmpeg"
cp "${SRC}/ffmpeg-${FFMPEG_VERSION}/COPYING.LGPLv2.1" "${SRC}/ffmpeg-${FFMPEG_VERSION}/LICENSE.md" \
    "${LICENSES}/"
cp "${SRC}/opus-${OPUS_VERSION}/COPYING" "${LICENSES}/COPYING.opus"
"${OUT}/bin/ffmpeg" -hide_banner -buildconf > "${LICENSES}/CONFIGURATION.txt"
cp "${DOWNLOADS}/ffmpeg-${FFMPEG_VERSION}.tar.xz" "${DOWNLOADS}/opus-${OPUS_VERSION}.tar.gz" \
    "${MACOS_DIR}/pins.sh" "${MACOS_DIR}/scripts/common.sh" "${MACOS_DIR}/scripts/build-ffmpeg.sh" \
    "${BUILD_DIR}/sources/ffmpeg/"

say "done: ${OUT}/bin, ffmpeg $(du -k "${OUT}/bin/ffmpeg" | cut -f1) KB, ffprobe $(du -k "${OUT}/bin/ffprobe" | cut -f1) KB"
