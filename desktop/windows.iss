; Copyright (C) 2026 Tobias Rosenbaum
; SPDX-License-Identifier: AGPL-3.0-or-later
;
; The installer for Windows: iscc /DVersion=0.50.0-beta desktop\windows.iss
; For one user, so it needs no administrator. The data is elsewhere (%LOCALAPPDATA%\applire) and
; neither an update nor removing the app touches it.
; A certificate would go into SignTool here, and Applire.exe would be signed before this runs.

[Setup]
AppId={{7D0A2C53-6E0B-4B7B-9C61-3A4C2B0E50AF}
AppName=Applire
AppVersion={#Version}
AppPublisher=Tobias Rosenbaum
AppPublisherURL=https://applire.de
DefaultDirName={autopf}\Applire
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
CloseApplications=no
WizardStyle=modern
SetupIconFile=..\build\applire.ico
UninstallDisplayIcon={app}\Applire.exe
OutputDir=..\dist
OutputBaseFilename=Applire-{#Version}-Windows

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[InstallDelete]
; What an older version brought along must not stay behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Applire\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Applire"; Filename: "{app}\Applire.exe"
Name: "{autodesktop}\Applire"; Filename: "{app}\Applire.exe"

[Run]
Filename: "{app}\Applire.exe"; Description: "{cm:LaunchProgram,Applire}"; Flags: nowait postinstall skipifsilent

[Code]
procedure QuitApplire;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\Applire.exe')) then begin
    Exec(ExpandConstant('{app}\Applire.exe'), 'quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im Applire.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  QuitApplire;
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    QuitApplire;
end;
