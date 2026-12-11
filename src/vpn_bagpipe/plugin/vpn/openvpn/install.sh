#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
#
# install.sh - Install OpenVPN 2.6 or later, which the vettabase.openvpn plugin runs.
#
# Run by vpn_bagpipe, as root, before it brings up a VPN of the vettabase.openvpn type.
# Idempotent: when an openvpn of a suitable version is present, nothing is
# done, and the package index is refreshed only when something has to be
# installed.

set -euo pipefail

info()  { echo "[INFO]  $*"; }
error() { echo "[ERROR] $*" >&2; exit 1; }

MIN_MAJOR=2
MIN_MINOR=6

# The version of the openvpn on PATH, e.g. 2.6.9; empty when there is none.
# 'openvpn --version' exits non-zero even when it works.
openvpn_version() {
    command -v openvpn &>/dev/null || return 0
    { openvpn --version 2>/dev/null || true; } | awk 'NR == 1 { print $2 }'
}

version_ok() {
    local major minor
    IFS=. read -r major minor _ <<<"$1"
    minor="${minor%%[!0-9]*}"
    [[ "${major}" =~ ^[0-9]+$ && "${minor}" =~ ^[0-9]+$ ]] || return 1
    (( major > MIN_MAJOR || (major == MIN_MAJOR && minor >= MIN_MINOR) ))
}

version="$(openvpn_version)"
if [[ -n "${version}" ]] && version_ok "${version}"; then
    exit 0
fi

[[ "$(id -u)" -eq 0 ]] || error "Run this as root: installing packages needs it."
command -v apt-get &>/dev/null || error \
    "This script installs with apt-get, which this system does not have. Install OpenVPN ${MIN_MAJOR}.${MIN_MINOR} or later by hand."

info "Installing OpenVPN"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openvpn >/dev/null \
    || error "Installation failed. Install OpenVPN ${MIN_MAJOR}.${MIN_MINOR} or later by hand."

version="$(openvpn_version)"
[[ -n "${version}" ]] || error "Installed, but openvpn is still not on PATH."
version_ok "${version}" || error \
    "The distribution provides OpenVPN ${version}; ${MIN_MAJOR}.${MIN_MINOR} or later is needed."
info "OpenVPN ${version} installed"
