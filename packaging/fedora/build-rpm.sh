#!/bin/sh
# Gera dist/diffmit-<versão>-1.<dist>.noarch.rpm   (rode no Fedora: sudo dnf install rpm-build desktop-file-utils)
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/diffmit.py")"
TOP="$ROOT/build/rpmbuild"
rm -rf "$TOP"
mkdir -p "$TOP/SOURCES" "$TOP/SPECS" "$ROOT/dist"
tar -C "$ROOT" --transform "s|^|diffmit-$VERSION/|" -czf "$TOP/SOURCES/diffmit-$VERSION.tar.gz" \
    diffmit.py gitcore.py highlight.py assets packaging/linux
sed "s/^Version:.*/Version:        $VERSION/" "$ROOT/packaging/fedora/diffmit.spec" > "$TOP/SPECS/diffmit.spec"
rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/diffmit.spec"
find "$TOP/RPMS" -name '*.rpm' -exec cp {} "$ROOT/dist/" \;
ls -1 "$ROOT"/dist/*.rpm
