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
; makes Windows redraw icons after an install or update, so an older icon of the same shortcut does not stay on the desktop
ChangesAssociations=yes

[Files]
Source: "..\dist\Dure\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "dure.ico"; DestDir: "{app}"; DestName: "Dure-icon.ico"; Flags: ignoreversion
Source: "..\NOTICE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "..\licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion

[Icons]
Name: "{group}\Dure Market Operator"; Filename: "{app}\Dure.exe"; IconFilename: "{app}\Dure-icon.ico"; AppUserModelID: "Dure.MarketOperator.3"
Name: "{group}\Dure demo (simulated market)"; Filename: "{app}\Dure.exe"; Parameters: "--demo"; IconFilename: "{app}\Dure-icon.ico"; AppUserModelID: "Dure.MarketOperator.3"
Name: "{autodesktop}\Dure Market Operator"; Filename: "{app}\Dure.exe"; IconFilename: "{app}\Dure-icon.ico"; AppUserModelID: "Dure.MarketOperator.3"

[Run]
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; Flags: runhidden skipifdoesntexist
Filename: "{app}\Dure.exe"; Parameters: "--demo"; Description: "Open the demo now"; Flags: nowait postinstall skipifsilent
