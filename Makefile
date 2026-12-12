# Atalhos de build. No Windows, use packaging\windows\build.bat
.PHONY: deb rpm arch icons install clean

deb:            ## pacote Debian/Ubuntu/Mint -> dist/*.deb
	sh packaging/debian/build-deb.sh

rpm:            ## pacote Fedora -> dist/*.rpm (rodar no Fedora)
	sh packaging/fedora/build-rpm.sh

arch:           ## pacote Arch -> packaging/arch/*.pkg.tar.zst (rodar no Arch)
	cd packaging/arch && makepkg -f

icons:          ## regenera assets/diffmit.png e .ico (requer Pillow)
	python3 packaging/make_icons.py

install:        ## instala direto em /usr/local (sem pacote; requer root)
	sh packaging/linux/install.sh

clean:
	rm -rf build dist packaging/arch/pkg packaging/arch/src packaging/arch/*.pkg.tar.*
