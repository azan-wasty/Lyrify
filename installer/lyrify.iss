; Inno Setup script for Lyrify (per-user install, no admin rights needed).
; Build: install Inno Setup 6 (free, jrsoftware.org), then run build.ps1 - it compiles this automatically.

#define AppName "Lyrify"
#ifndef AppVersion
  #define AppVersion "1.0.2"
#endif

[Setup]
AppId={{6E1E5B7A-3C2F-4B8E-9A41-5F2C8D7E0A13}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Lyrify
VersionInfoVersion={#AppVersion}.0
VersionInfoCompany=Lyrify
VersionInfoDescription=Lyrify installer
VersionInfoProductName=Lyrify
VersionInfoProductVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Lyrify-Setup-{#AppVersion}
SetupIconFile=..\assets\lyrify.ico
UninstallDisplayIcon={app}\Lyrify.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
InfoBeforeFile=..\PRIVACY.md

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start Lyrify when I sign in to Windows"; Flags: unchecked
Name: "onlineLookups"; Description: "Enable online lyrics and artist lookups (sends song title and artist to external services)"; Flags: unchecked
Name: "screensaver"; Description: "Use Lyrify as my screensaver"; Flags: unchecked

[Files]
Source: "..\dist\Lyrify.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\Lyrify.scr"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Lyrify.exe"
Name: "{group}\{#AppName} Settings"; Filename: "{app}\Lyrify.exe"; Parameters: "--settings"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Lyrify.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Lyrify"; ValueData: """{app}\Lyrify.exe"""; Tasks: autostart; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Lyrify\Privacy"; ValueType: dword; ValueName: "OnlineLookups"; ValueData: "1"; Tasks: onlineLookups; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Lyrify\Privacy"; ValueType: dword; ValueName: "OnlineLookups"; ValueData: "0"; Tasks: not onlineLookups; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Control Panel\Desktop"; ValueType: string; ValueName: "SCRNSAVE.EXE"; ValueData: "{app}\Lyrify.scr"; Tasks: screensaver

[Code]
var
  OnlineLookupTaskInitialized: Boolean;

procedure CurPageChanged(CurPageID: Integer);
var
  I: Integer;
  ExistingChoice: Cardinal;
begin
  if (CurPageID <> wpSelectTasks) or OnlineLookupTaskInitialized then
    Exit;
  OnlineLookupTaskInitialized := True;

  if RegQueryDWordValue(HKCU, 'Software\Lyrify\Privacy', 'OnlineLookups', ExistingChoice) then
    for I := 0 to WizardForm.TasksList.Items.Count - 1 do
      if WizardForm.TasksList.Items[I] =
        'Enable online lyrics and artist lookups (sends song title and artist to external services)' then
      begin
        WizardForm.TasksList.Checked[I] := ExistingChoice <> 0;
        Exit;
      end;
end;

[Run]
Filename: "{app}\Lyrify.exe"; Description: "Start Lyrify now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill.exe"; Parameters: "/IM Lyrify.exe /F"; Flags: runhidden; RunOnceId: "StopApp"

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\Lyrify\logs"
