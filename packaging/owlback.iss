; Inno Setup: the Owlback installer, from what build.ps1 prepared in build\.
; It installs for the current user only, so Windows does not ask for an administrator.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{A25538DD-936B-44EE-B8AC-16178B1FD3A6}
AppName=Owlback
AppVersion={#AppVersion}
AppVerName=Owlback {#AppVersion}
AppPublisherURL=https://github.com/Viinicius-Muller/Owlback-Intelbras-DVR-Viewer
AppSupportURL=https://github.com/Viinicius-Muller/Owlback-Intelbras-DVR-Viewer/issues
DefaultDirName={autopf}\Owlback
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=Owlback-Setup-{#AppVersion}
SetupIconFile=..\branding\kit\icons\owlback.ico
UninstallDisplayIcon={app}\Owlback.exe
UninstallDisplayName=Owlback
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; What an earlier version installed and this one may no longer have
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\build\dist\Owlback\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\ffmpeg\*"; DestDir: "{app}\ffmpeg"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Owlback"; Filename: "{app}\Owlback.exe"
Name: "{autodesktop}\Owlback"; Filename: "{app}\Owlback.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Owlback.exe"; Description: "{cm:LaunchProgram,Owlback}"; Flags: nowait postinstall skipifsilent
