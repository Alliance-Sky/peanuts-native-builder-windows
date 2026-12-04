[Setup]
; fixed: the name Inno Setup used as the id before, so an update finds installs made so far
AppId=Peanuts Native Builder
AppName=Peanuts Native Builder
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\PeanutsNativeBuilder
DefaultGroupName=Peanuts Native Builder
OutputDir=..\dist
OutputBaseFilename=PeanutsBuilder-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\launcher\PeanutsBuilder.ico
UninstallDisplayIcon={app}\PeanutsBuilder.exe
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[InstallDelete]
Type: filesandordirs; Name: "{app}\upstream"
Type: filesandordirs; Name: "{app}\gui"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\env"

[Files]
Source: "..\dist\PeanutsBuilder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Peanuts Native Builder"; Filename: "{app}\PeanutsBuilder.exe"
Name: "{autodesktop}\Peanuts Native Builder"; Filename: "{app}\PeanutsBuilder.exe"

[Run]
Filename: "{app}\PeanutsBuilder.exe"; Description: "Launch Peanuts Native Builder"; Flags: nowait postinstall skipifsilent
; an update from the builder installs silently and starts the builder again
Filename: "{app}\PeanutsBuilder.exe"; Flags: nowait; Check: WizardSilent
