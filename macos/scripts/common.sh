# SPDX-License-Identifier: Apache-2.0
# Shared helpers for the Mac app build scripts. Sourced, not run.

set -euo pipefail

MACOS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_DIR="$(cd "${MACOS_DIR}/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-${MACOS_DIR}/build}"
mkdir -p "${BUILD_DIR}"
BUILD_DIR="$(cd "${BUILD_DIR}" && pwd -P)"
DOWNLOADS="${BUILD_DIR}/downloads"

# shellcheck source=../pins.sh
. "${MACOS_DIR}/pins.sh"

say() { printf '==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# fetch URL FILE SHA256: download URL into downloads/FILE unless a copy with that SHA-256 is
# already there, and refuse a file whose SHA-256 differs.
fetch() {
    local url="$1" file="$2" want="$3" path="${DOWNLOADS}/$2" got
    mkdir -p "${DOWNLOADS}"
    if [[ -f "${path}" ]] && [[ "$(shasum -a 256 "${path}" | cut -d' ' -f1)" == "${want}" ]]; then
        return 0
    fi
    say "downloading ${file}"
    curl -fsSL --retry 3 --proto '=https' --tlsv1.2 -o "${path}.part" "${url}"
    got="$(shasum -a 256 "${path}.part" | cut -d' ' -f1)"
    if [[ "${got}" != "${want}" ]]; then
        rm -f "${path}.part"
        die "${file}: SHA-256 is ${got}, expected ${want}"
    fi
    mv "${path}.part" "${path}"
}

# no_local_paths DIR...: fail if any file under DIR (binaries included) names the build folder,
# the repository or the home folder of whoever builds it, which would ship with the app.
no_local_paths() {
    local hits
    hits="$(LC_ALL=C grep -rlaF -e "${BUILD_DIR}" -e "${REPO_DIR}" -e "${HOME}/" "$@" || true)"
    [[ -z "${hits}" ]] || die "files name a folder of this machine:"$'\n'"${hits}"
}

# Size of a folder in MB.
size_mb() { du -sm "$1" | cut -f1; }
