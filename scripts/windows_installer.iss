; UTF-8. Build-time paths are supplied by scripts/build_windows.py.
[Setup]
AppId={{455C23B2-9D6D-45B5-B8CD-F1DD281F7465}
AppName=ZJU-AC
AppVersion={#AppVersion}
DefaultDirName={src}\ZJU-AC
DefaultGroupName=ZJU-AC
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern dark
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\ZJU-AC.exe
OutputDir={#OutputDir}
OutputBaseFilename=ZJU-AC-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "standard"; Description: "ZJU-AC"
Name: "full"; Description: "ZJU-AC with Android USB Location"
Name: "custom"; Description: "Custom installation"; Flags: iscustom

[Components]
Name: "core"; Description: "ZJU-AC"; Types: standard full custom; Flags: fixed
Name: "androidlocation"; Description: "Android USB Location (optional, standalone)"; Types: full

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "appledrivers"; Description: "Install Apple USB components (Internet and administrator approval required)"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: core
Source: "{#AndroidPayloadDir}\*"; DestDir: "{app}\components\android-location"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: androidlocation

[Dirs]
Name: "{app}\data"; Flags: uninsneveruninstall
Name: "{app}\components\android-location\data"; Flags: uninsneveruninstall; Components: androidlocation

[Icons]
Name: "{group}\ZJU-AC"; Filename: "{app}\ZJU-AC.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\ZJU-AC"; Filename: "{app}\ZJU-AC.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{group}\Android USB Location"; Filename: "{app}\components\android-location\ZJU-AC-Android.exe"; WorkingDir: "{app}\components\android-location"; Components: androidlocation
Name: "{autodesktop}\Android USB Location"; Filename: "{app}\components\android-location\ZJU-AC-Android.exe"; WorkingDir: "{app}\components\android-location"; Tasks: desktopicon; Components: androidlocation

[Run]
Filename: "{app}\ZJU-AC.exe"; Parameters: "--install-apple-drivers"; Verb: "runas"; Flags: shellexec waituntilterminated; Tasks: appledrivers
Filename: "{app}\ZJU-AC.exe"; Description: "Launch ZJU-AC"; Flags: nowait postinstall skipifsilent
