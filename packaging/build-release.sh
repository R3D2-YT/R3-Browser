#!/usr/bin/env bash
# packaging/build-release.sh — build every release file into dist/:
#   <id>-<ver>.tar.gz           universal: unpack and run ./install.sh
#   <id>-<ver>-1-any.pkg.tar.zst  Arch Linux and derivatives
#   <id>_<ver>_all.deb          Debian, Ubuntu and derivatives
#   SHA256SUMS
# It also writes the tarball's checksum into packaging/arch/PKGBUILD.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
ID="$(python3 -c "import json;print(json.load(open('src/app.json'))['id'])")"
VER="$(cat src/VERSION)"
DIST="$ROOT/dist"
# Date the files by the last commit that changed what goes into the tarball, so
# committing the updated PKGBUILD checksum does not change the tarball again.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct -- src data install.sh uninstall.sh README.md LICENSE 2>/dev/null || date +%s)}"

rm -rf "$DIST"
mkdir -p "$DIST"
STAGE="$(mktemp -d)"
trap 'rm -rf -- "$STAGE"' EXIT

# 1. universal tarball
mkdir "$STAGE/$ID-$VER"
cp -R src data install.sh uninstall.sh README.md LICENSE "$STAGE/$ID-$VER/"
find "$STAGE" -name __pycache__ -type d -prune -exec rm -rf {} +
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" \
  -C "$STAGE" -cf - "$ID-$VER" | gzip -n -9 >"$DIST/$ID-$VER.tar.gz"
SUM="$(sha256sum "$DIST/$ID-$VER.tar.gz" | cut -d' ' -f1)"

# 2. Arch package from the same tarball
sed -i "s/^pkgver=.*/pkgver=$VER/; s/^sha256sums=.*/sha256sums=('$SUM')/" packaging/arch/PKGBUILD
if command -v makepkg >/dev/null; then
  mkdir "$STAGE/arch"
  cp packaging/arch/PKGBUILD "$DIST/$ID-$VER.tar.gz" "$STAGE/arch/"
  (cd "$STAGE/arch" && PKGDEST="$DIST" SRCDEST="$STAGE/arch" BUILDDIR="$STAGE/arch/build" \
    makepkg -f -d -c --noconfirm >/dev/null)
else
  echo "makepkg not found: skipping the Arch package" >&2
fi

# 3. Debian package
DESTDIR="$STAGE/deb" PREFIX=/usr sh install.sh >/dev/null
python3 packaging/build_deb.py "$STAGE/deb" "$DIST" >/dev/null

# 4. checksums
(cd "$DIST" && sha256sum -- * >SHA256SUMS)
ls -l "$DIST"
