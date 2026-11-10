; Inno Setup script: builds Dure-Setup.exe from dist\Dure.
; Program files go to Program Files (read-only for normal users); market data lives in
; %LOCALAPPDATA%\Dure, which only the signed-in Windows user can read.
#define AppVersion GetEnv("DURE_VERSION")

[Setup]
AppId={{6B1F0E5A-6C1D-4E2B-9B7A-D0E1C2A3B4F5}
AppName=Dure Market Operator
AppVersion={#AppVersion}
AppPublisher=Dure
DefaultDirName={autopf}\Dure
DefaultGroupName=Dure
OutputDir=..\dist
OutputBaseFilename=Dure-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UninstallDisplayIcon={app}\Dure.exe
SetupIconFile=dure.ico

[Files]
Source: "..\dist\Dure\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Dure Market Operator"; Filename: "{app}\Dure.exe"
Name: "{group}\Dure demo (simulated market)"; Filename: "{app}\Dure.exe"; Parameters: "--demo"
Name: "{autodesktop}\Dure Market Operator"; Filename: "{app}\Dure.exe"

[Run]
Filename: "{app}\Dure.exe"; Parameters: "--demo"; Description: "Open the demo now"; Flags: nowait postinstall skipifsilent
