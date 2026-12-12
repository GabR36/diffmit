#!/bin/sh
# Gera dist/diffmit_<versão>-1_all.deb   (requer dpkg-deb; rode em qualquer Linux)
#   MAINTAINER="Nome <email>" sh packaging/debian/build-deb.sh
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/diffmit.py")"
MAINTAINER="${MAINTAINER:-diffmit <diffmit@localhost>}"
STAGE="$ROOT/build/deb/diffmit_${VERSION}-1_all"
rm -rf "$STAGE"
DESTDIR="$STAGE" PREFIX=/usr sh "$ROOT/packaging/linux/install.sh"

DOC="$STAGE/usr/share/doc/diffmit"
install -d "$DOC" "$STAGE/DEBIAN"
install -m 644 "$ROOT/packaging/debian/copyright" "$DOC/copyright"
printf 'diffmit (%s-1) unstable; urgency=medium\n\n  * Versão %s.\n\n -- %s  %s\n' \
  "$VERSION" "$VERSION" "$MAINTAINER" "$(LC_ALL=C date -R)" | gzip -9n > "$DOC/changelog.Debian.gz"
chmod 644 "$DOC/changelog.Debian.gz"

SIZE="$(du -sk --exclude=DEBIAN "$STAGE" | cut -f1)"
cat > "$STAGE/DEBIAN/control" <<CTRL
Package: diffmit
Version: ${VERSION}-1
Section: vcs
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), python3-pyqt6, python3-pygments, git
Installed-Size: ${SIZE}
Maintainer: ${MAINTAINER}
Description: visualizador de histórico e diffs git (estilo Git Graph)
 Mostra o grafo de commits de todas as branches de um repositório git.
 Ao selecionar um commit, lista os arquivos alterados; cada arquivo abre
 numa aba com o arquivo inteiro lado a lado (versão antiga e nova).
CTRL
find "$STAGE" -type d -exec chmod 755 {} +

mkdir -p "$ROOT/dist"
dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$ROOT/dist/diffmit_${VERSION}-1_all.deb"
