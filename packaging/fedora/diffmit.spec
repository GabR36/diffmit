Name:           diffmit
Version:        1.0.0
Release:        1%{?dist}
Summary:        Visualizador de histórico e diffs git (estilo Git Graph)
License:        GPL-3.0-or-later
BuildArch:      noarch
Source0:        %{name}-%{version}.tar.gz

BuildRequires:  desktop-file-utils
Requires:       python3 >= 3.8
Requires:       python3-pyqt6
Requires:       python3-pygments
Requires:       git-core
Requires:       hicolor-icon-theme

%description
Mostra o grafo de commits de todas as branches de um repositório git.
Ao selecionar um commit, lista os arquivos alterados; cada arquivo abre
numa aba com o arquivo inteiro lado a lado (versão antiga e nova).

%prep
%autosetup

%build
# nada a compilar

%install
DESTDIR=%{buildroot} PREFIX=%{_prefix} sh packaging/linux/install.sh

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/%{name}.desktop

%files
%{_bindir}/%{name}
%{_datadir}/%{name}/
%{_datadir}/applications/%{name}.desktop
%{_datadir}/icons/hicolor/*/apps/%{name}.*
%{_mandir}/man1/%{name}.1*

%license LICENSE

%changelog
* Tue Dec 08 2026 diffmit <gabrielbchuede@gmail.com> - 1.0.0-1
- Primeira versão empacotada.
