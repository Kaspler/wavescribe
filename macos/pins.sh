# SPDX-License-Identifier: Apache-2.0
# Every input the Mac app build downloads, pinned to one release and its published SHA-256.
# Sourced by the scripts in macos/scripts/.

# CPython 3.12, relocatable build (python-build-standalone, the interpreter uv installs).
# https://github.com/astral-sh/python-build-standalone/releases/tag/20261110
PBS_RELEASE=20261110
PBS_PYTHON=3.12.16
PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_RELEASE}"
# The interpreter that ships.
PBS_STRIPPED="cpython-${PBS_PYTHON}+${PBS_RELEASE}-aarch64-apple-darwin-install_only_stripped.tar.gz"
PBS_STRIPPED_SHA256=2f11b8aa3726bdbd87dd9eb76568412faddf4f47e26913fa45d6a2e424972acd
# The full build of the same interpreter: only its licence texts and build metadata are used.
PBS_FULL="cpython-${PBS_PYTHON}+${PBS_RELEASE}-aarch64-apple-darwin-pgo+lto-full.tar.zst"
PBS_FULL_SHA256=4da072af9dbbc2557d3aabf51db553a19694f6ac61b5b7169749e4acfa5a052d

# The oldest macOS the app runs on: ai-edge-litert's libraries ask for 15.2 (its wheel is tagged
# 12.0); after it, the oldest wheels uv.lock has of MLX and onnxruntime need 14.0. The build
# installs the wheels for this version and builds the shell, FFmpeg and the receiver tools for
# it; Shell/Package.swift and Shell/Info.plist say it too.
MACOS_MIN=15.2

# FFmpeg, built from source as LGPL (macos/scripts/build-ffmpeg.sh). This tarball's signature
# checks out against FFmpeg's release signing key, fingerprint
# FCF986EA15E6E293A5644F10B4322F04D67658D8 (https://ffmpeg.org/download.html#releases).
FFMPEG_VERSION=9.0.2
FFMPEG_URL="https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz"
FFMPEG_SHA256=8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e

# libopus, built into FFmpeg for the speech archive's Opus encoder. The SHA-256 is the one in
# https://downloads.xiph.org/releases/opus/SHA256SUMS.txt.
OPUS_VERSION=1.6.1
OPUS_URL="https://downloads.xiph.org/releases/opus/opus-${OPUS_VERSION}.tar.gz"
OPUS_SHA256=6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1

# The receiver tools (rtl_sdr, rtl_power, rtl_test): librtlsdr's release from its author's
# repository, which drives the RTL-SDR Blog V4, and libusb's release. The SHA-256s are the ones
# Homebrew's librtlsdr and libusb formulae pin for the same files.
RTLSDR_VERSION=2.0.3
RTLSDR_URL="https://github.com/steve-m/librtlsdr/archive/refs/tags/v${RTLSDR_VERSION}.tar.gz"
RTLSDR_SHA256=851b87a62e548470c287c26669b83abb665d83bccb8d8492d07a697c7b9c4e37
LIBUSB_VERSION=1.0.30
LIBUSB_URL="https://github.com/libusb/libusb/releases/download/v${LIBUSB_VERSION}/libusb-${LIBUSB_VERSION}.tar.bz2"
LIBUSB_SHA256=fea36f34f9156400209595e300840767ab1a385ede1dc7ee893015aea9c6dbaf
