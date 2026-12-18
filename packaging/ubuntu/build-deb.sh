#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
bundle="$root/dist/ReferenceHub"
output="${1:-$root/release/reference-hub-ubuntu-amd64.deb}"
arch="$(dpkg --print-architecture)"
if [[ "$arch" != amd64 ]]; then
    echo "This package recipe currently targets Ubuntu amd64." >&2
    exit 1
fi
libc_version="$(getconf GNU_LIBC_VERSION | awk '{print $2}')"
if [[ ! "$libc_version" =~ ^[0-9]+\.[0-9]+$ ]]; then
    echo "Could not determine the build system's glibc version." >&2
    exit 1
fi
if [[ ! -x "$bundle/ReferenceHub" ]]; then
    echo "Build the native bundle with scripts/build_bundle.py first." >&2
    exit 1
fi
version="${REFERENCE_HUB_VERSION:-1.0.0}"
if [[ ! "$version" =~ ^[0-9][0-9A-Za-z.+~:-]*$ ]]; then
    echo "Invalid Debian package version." >&2
    exit 1
fi
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/DEBIAN" "$stage/opt/reference-hub" "$stage/usr/bin" \
    "$stage/usr/share/applications"
cp -a "$bundle/." "$stage/opt/reference-hub/"
ln -s ../../opt/reference-hub/ReferenceHub "$stage/usr/bin/reference-hub"
sed 's|@EXEC@|reference-hub|' \
    "$root/assets/launchers/org.referencehub.ReferenceHub.desktop.in" \
    > "$stage/usr/share/applications/org.referencehub.ReferenceHub.desktop"
for size in 16 24 32 48 64 128 256 512; do
    icon_dir="$stage/usr/share/icons/hicolor/${size}x${size}/apps"
    mkdir -p "$icon_dir"
    cp "$root/assets/icons/${size}x${size}/reference-hub.png" \
        "$icon_dir/org.referencehub.ReferenceHub.png"
done
cat > "$stage/DEBIAN/control" <<EOF
Package: reference-hub
Version: $version
Architecture: $arch
Maintainer: Reference Hub contributors <noreply@github.com>
Depends: libc6 (>= $libc_version), libgl1, libegl1, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0, libxcb-xinerama0, libxcb-xkb1
Section: education
Priority: optional
Description: Desktop application for engineering PDF references
 Organize and read local PDF references.
EOF
mkdir -p "$(dirname "$output")"
dpkg-deb --root-owner-group --build "$stage" "$output"
