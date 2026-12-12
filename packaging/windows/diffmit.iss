; Instalador do diffmit para Windows (Inno Setup 6).
; Normalmente chamado por build.ps1, que passa /DAppVersion=x.y.z
#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif

[Setup]
AppId={{8F3C2A51-6D2B-4E8B-9C7E-2B1D6A0F4C11}
AppName=diffmit
AppVersion={#AppVersion}
AppVerName=diffmit {#AppVersion}
AppPublisher=diffmit
DefaultDirName={autopf}\diffmit
DefaultGroupName=diffmit
DisableProgramGroupPage=yes
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=diffmit-{#AppVersion}-setup
SetupIconFile=..\..\assets\diffmit.ico
UninstallDisplayIcon={app}\diffmit.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "contextmenu"; Description: "Adicionar ""Abrir com diffmit"" ao clicar com o botão direito numa pasta"; GroupDescription: "Integração com o Explorer:"

[Files]
Source: "..\..\build\pyinstaller\dist\diffmit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\diffmit"; Filename: "{app}\diffmit.exe"
Name: "{autodesktop}\diffmit"; Filename: "{app}\diffmit.exe"; Tasks: desktopicon

[Registry]
; clique direito numa pasta
Root: HKA; Subkey: "Software\Classes\Directory\shell\diffmit"; ValueType: string; ValueName: ""; ValueData: "Abrir com diffmit"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\shell\diffmit"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\diffmit.exe"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\diffmit\command"; ValueType: string; ValueName: ""; ValueData: """{app}\diffmit.exe"" ""%1"""; Tasks: contextmenu
; clique direito no fundo de uma pasta aberta
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\diffmit"; ValueType: string; ValueName: ""; ValueData: "Abrir com diffmit"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\diffmit"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\diffmit.exe"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\diffmit\command"; ValueType: string; ValueName: ""; ValueData: """{app}\diffmit.exe"" ""%V"""; Tasks: contextmenu

[Run]
Filename: "{app}\diffmit.exe"; Description: "{cm:LaunchProgram,diffmit}"; Flags: nowait postinstall skipifsilent

[Code]
function GitInstalled: Boolean;
begin
  Result := RegKeyExists(HKLM, 'SOFTWARE\GitForWindows') or
            RegKeyExists(HKCU, 'SOFTWARE\GitForWindows') or
            (FileSearch('git.exe', GetEnv('PATH')) <> '');
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if not GitInstalled then
    Result := MsgBox('O Git para Windows não foi encontrado neste computador.' #13#10 +
                     'O diffmit precisa dele para funcionar (https://git-scm.com/download/win).' #13#10#13#10 +
                     'Deseja continuar a instalação mesmo assim?', mbConfirmation, MB_YESNO) = IDYES;
end;
