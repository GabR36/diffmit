#!/bin/sh
# Instala o diffmit numa árvore de diretórios (usado pelos pacotes .deb, .rpm e Arch).
#   DESTDIR=/tmp/raiz PREFIX=/usr sh packaging/linux/install.sh
# Sem variáveis, instala direto em /usr/local (requer root).
set -eu
PREFIX="${PREFIX:-/usr/local}"
DESTDIR="${DESTDIR:-}"
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
APP="$DESTDIR$PREFIX/share/diffmit"

ICONS="$DESTDIR$PREFIX/share/icons/hicolor"
install -d "$APP/assets" "$DESTDIR$PREFIX/bin" "$DESTDIR$PREFIX/share/applications" \
           "$ICONS/scalable/apps" "$DESTDIR$PREFIX/share/man/man1"
install -m 644 "$SRC/diffmit.py" "$SRC/gitcore.py" "$SRC/highlight.py" "$APP/"
install -m 644 "$SRC/assets/diffmit.png" "$APP/assets/"
install -m 644 "$SRC/assets/diffmit.svg" "$ICONS/scalable/apps/diffmit.svg"
for f in "$SRC"/assets/sizes/diffmit-*.png; do
    n="$(basename "$f" .png)"; n="${n#diffmit-}"
    install -d "$ICONS/${n}x${n}/apps"
    install -m 644 "$f" "$ICONS/${n}x${n}/apps/diffmit.png"
done
# Ícone por caminho absoluto: o menu (ex.: Cinnamon/Mint) mostra o ícone mesmo que o
# cache de ícones do tema ainda não tenha sido atualizado no momento da instalação.
sed "s|@ICON@|$PREFIX/share/icons/hicolor/256x256/apps/diffmit.png|" \
    "$SRC/packaging/linux/diffmit.desktop" > "$DESTDIR$PREFIX/share/applications/diffmit.desktop"
chmod 644 "$DESTDIR$PREFIX/share/applications/diffmit.desktop"
gzip -9n < "$SRC/packaging/linux/diffmit.1" > "$DESTDIR$PREFIX/share/man/man1/diffmit.1.gz"
chmod 644 "$DESTDIR$PREFIX/share/man/man1/diffmit.1.gz"
sed "s|@APPDIR@|$PREFIX/share/diffmit|" "$SRC/packaging/linux/diffmit.sh" > "$DESTDIR$PREFIX/bin/diffmit"
chmod 755 "$DESTDIR$PREFIX/bin/diffmit"
