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

# The version in pyproject.toml.
project_version() { sed -n 's/^version = "\(.*\)"$/\1/p' "${REPO_DIR}/pyproject.toml" | head -1; }

# The project's repository, as pyproject.toml names it.
project_repository() {
    sed -n 's/^Repository = "\(.*\)"$/\1/p' "${REPO_DIR}/pyproject.toml" | head -1
}

# The tag this checkout is at, or nothing.
head_tag() { git -C "${REPO_DIR}" describe --tags --exact-match HEAD 2>/dev/null || true; }

# foreign_links FILE [ALSO]: the libraries FILE links outside macOS's own (/usr/lib, /System),
# leaving out those matching the extended regex ALSO; prints them and fails when there are any.
foreign_links() {
    ! otool -L "$1" | tail -n +2 | grep -vE "^\s+(/usr/lib/|/System/${2:+|$2})"
}

# release_tag VERSION: the tag a version is released under: 0.1.0a2 is v0.1.0-alpha.2, 1.2.0rc1
# is v1.2.0-rc.1.
release_tag() {
    local pre='s/a([0-9]+)$/-alpha.\1/; s/b([0-9]+)$/-beta.\1/; s/rc([0-9]+)$/-rc.\1/'
    printf 'v%s\n' "$(sed -E "${pre}" <<< "$1")"
}

# The version this checkout builds. A release, built at its version's tag with nothing changed,
# carries pyproject's version exactly. Any other build is a test build: pyproject's version with
# the commit as its local part (PEP 440), 0.1.0a2+g1a2b3c4d, and .dirty after it when the
# checkout has changes. A test build so never passes for the release: not in its About, its
# /healthz, or the data it writes, which names the version that last opened it.
build_version() {
    local version tag head tagged changes
    version="$(project_version)"
    tag="$(release_tag "${version}")"
    head="$(git -C "${REPO_DIR}" rev-parse HEAD)"
    tagged="$(git -C "${REPO_DIR}" rev-parse -q --verify "refs/tags/${tag}^{commit}" || true)"
    changes="$(git -C "${REPO_DIR}" status --porcelain)"
    if [[ "${tagged}" == "${head}" && -z "${changes}" ]]; then
        printf '%s\n' "${version}"
    elif [[ -z "${changes}" ]]; then
        printf '%s+g%s\n' "${version}" "${head:0:8}"
    else
        printf '%s+g%s.dirty\n' "${version}" "${head:0:8}"
    fi
}
