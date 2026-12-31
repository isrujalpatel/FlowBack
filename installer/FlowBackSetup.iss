; FlowBack Windows Installer Script (Inno Setup 6+)
; Compile on Windows after building PyInstaller + Tauri binaries.

[Setup]
AppName=FlowBack
AppVersion=1.0.3
AppPublisher=FlowBack
DefaultDirName={autopf}\FlowBack
DefaultGroupName=FlowBack
SetupIconFile=..\desktop\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\FlowBack.exe
OutputDir=output
OutputBaseFilename=FlowBackSetup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked
Name: "autostart"; Description: "Start FlowBack automatically when Windows starts (requires explicit consent)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\desktop\src-tauri\target\release\flowback-desktop.exe"; DestDir: "{app}"; DestName: "FlowBack.exe"; Flags: ignoreversion
Source: "dist\flowback-service.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\FlowBack"; Filename: "{app}\FlowBack.exe"
Name: "{autodesktop}\FlowBack"; Filename: "{app}\FlowBack.exe"; Tasks: desktopicon

[Registry]
; Explicit opt-in startup only when user checks the autostart task
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "FlowBack"; ValueData: """{app}\FlowBack.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\FlowBack.exe"; Description: "Launch FlowBack"; Flags: nowait postinstall skipifsilent
