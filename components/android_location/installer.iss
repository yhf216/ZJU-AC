; UTF-8. This installer exclusively owns the Android runtime and its shortcuts.
[Setup]
#ifdef OwnershipTest
AppId=ZJUAC-Android-Ownership-Test
CreateUninstallRegKey=no
UsePreviousAppDir=no
UsePreviousGroup=no
#else
AppId={{57358B7B-B491-4E39-A0F6-E0FC38133C26}
#endif
AppName=ZJU-AC Android USB Location
AppVersion={#ComponentVersion}
DefaultDirName={src}\Android-USB-Location
DefaultGroupName=ZJU-AC Android USB Location
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern dark
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\ZJU-AC-Android.exe
UninstallDisplayName=ZJU-AC Android USB Location
OutputDir={#OutputDir}
OutputBaseFilename=Android-USB-Location-Setup-{#ComponentVersion}
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{app}\data"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\Android USB Location"; Filename: "{app}\ZJU-AC-Android.exe"; WorkingDir: "{app}"
Name: "{group}\Uninstall Android USB Location"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ZJU-AC Android USB Location"; Filename: "{app}\ZJU-AC-Android.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Target: String;
begin
  Result := '';
  Target := RemoveBackslashUnlessRoot(ExpandFileName(ExpandConstant('{app}')));
  if (CompareText(ExtractFileName(Target), 'android-location') = 0) and
     (CompareText(ExtractFileName(ExtractFileDir(Target)), 'components') = 0) then
  begin
    Result := 'This legacy directory belongs to the main uninstaller. Please use the main ZJU-AC Setup to migrate, or choose a separate directory.';
    exit;
  end;
  if FileExists(ExpandConstant('{app}\data\session.json')) then
    Result := 'Please restore the phone location and close Android USB Location before updating.';
end;

function InitializeUninstall: Boolean;
begin
  Result := not FileExists(ExpandConstant('{app}\data\session.json'));
  if not Result then
    SuppressibleMsgBox(
      'Please reconnect the phone, restore its location and close Android USB Location before uninstalling. Recovery data has been kept.',
      mbError, MB_OK, IDOK);
end;
