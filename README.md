# diffmit

Visualizador desktop de histórico e diffs git, no estilo da extensão
[Git Graph](https://github.com/mhutchie/vscode-git-graph) do VS Code.

![screenshot](/assets/screenshot.png)

- Grafo com a árvore inteira de commits (todas as branches, ou uma escolhida), com busca.
- Selecione um commit para ver os detalhes e a árvore de arquivos alterados.
- Clique num arquivo para abrir uma aba com o **arquivo inteiro** lado a lado: antigo à esquerda, novo à direita.
- No diff, `Ctrl+F` abre a busca no arquivo (destaca todas as ocorrências nos dois lados; `Enter`/`F3` próxima,
  `Shift+Enter`/`Shift+F3` anterior, `Esc` fecha; opções de maiúsculas, palavra inteira, regex e lado).

## Rodar sem instalar

Requer git, Python 3.8+, PyQt6 e (opcional, para o realce de sintaxe)
Pygments: `sudo apt install python3-pyqt6 python3-pygments` / `sudo
dnf install python3-pyqt6 python3-pygments` / `sudo pacman -S
python-pyqt6 python-pygments` / `pip install PyQt6 Pygments`.

    python3 diffmit.py [caminho/do/repositorio]

## Instaladores

Os arquivos gerados vão para `dist/`.

| Sistema | Onde compilar | Comando | Instalar |
| --- | --- |--- | --- |
| Debian, Ubuntu (24.04+), Mint 22+ | qualquer Linux com `dpkg-deb` | `make deb` | `sudo apt install ./dist/diffmit_1.1.0-1_all.deb` |
| Fedora | Fedora (`sudo dnf install rpm-build desktop-file-utils`) | `make rpm` | `sudo dnf install ./dist/diffmit-1.1.0-1.*.noarch.rpm` |
| Arch / Manjaro | Arch (`base-devel`) | `cd packaging/arch && makepkg -si` | (o `-i` já instala) |
| Windows 10/11 | Windows com Python 3.9+ e Inno Setup 6 | `packaging\windows\build.bat` | `dist\diffmit-1.1.0-setup.exe` |

Observações:

- **Debian/Ubuntu:** depende do pacote `python3-pyqt6` (Debian 12+, Ubuntu 23.04+). Para definir o mantenedor:
  `MAINTAINER="Seu Nome <voce@exemplo.com>" make deb`.
- **Windows:** o instalador precisa do [Git para Windows](https://git-scm.com/download/win) no PATH (ele avisa se não
  encontrar). Oferece atalho na área de trabalho e "Abrir com diffmit" no clique direito das pastas. O build também
  gera um `.zip` portátil. O PyInstaller gera um executável para a arquitetura do Python usado no build (use Python 64 bits).

## Nova versão

Altere `__version__` em `diffmit.py` (os scripts leem a versão dali), a linha `.TH` em `packaging/linux/diffmit.1`
e adicione uma entrada no `%changelog` do `diffmit.spec`.
