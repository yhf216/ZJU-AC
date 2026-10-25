; UTF-8. Build-time paths are supplied by scripts/build_windows.py.
[Setup]
#ifdef OwnershipTest
AppId=ZJUAC-Core-Ownership-Test
CreateUninstallRegKey=no
UsePreviousAppDir=no
UsePreviousGroup=no
#else
AppId={{455C23B2-9D6D-45B5-B8CD-F1DD281F7465}
#endif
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
Name: "full"; Description: "ZJU-AC with Android USB support tools"
Name: "custom"; Description: "Custom installation"; Flags: iscustom

[Components]
Name: "core"; Description: "ZJU-AC"; Types: standard full custom; Flags: fixed
Name: "androidlocation"; Description: "Android USB support tools (ADB)"; Types: full

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "appledrivers"; Description: "Install Apple USB components (Internet and administrator approval required)"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: core
Source: "{#AndroidResourcesDir}\*"; DestDir: "{app}\drivers\android"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: androidlocation

[Dirs]
Name: "{app}\data"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\ZJU-AC"; Filename: "{app}\ZJU-AC.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\ZJU-AC"; Filename: "{app}\ZJU-AC.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
#ifndef OwnershipTest
Filename: "{app}\ZJU-AC.exe"; Parameters: "--install-apple-drivers"; Verb: "runas"; Flags: shellexec waituntilterminated; Tasks: appledrivers
Filename: "{app}\ZJU-AC.exe"; Description: "Launch ZJU-AC"; Flags: nowait postinstall skipifsilent
#endif

[Code]
function AndroidDirectory: String;
begin
  Result := ExpandConstant('{app}\data\android');
end;

function StandaloneDirectory: String;
begin
#ifdef OwnershipTest
  Result := ExpandConstant('{app}\addons\android-location');
#else
  if not RegQueryStringValue(HKCU,
      'Software\Microsoft\Windows\CurrentVersion\Uninstall\{57358B7B-B491-4E39-A0F6-E0FC38133C26}_is1',
      'InstallLocation', Result) then
    Result := ExpandConstant('{app}\addons\android-location');
#endif
end;

procedure CopyMissingData(const SourceDir, TargetDir: String);
var
  Entry: TFindRec;
  SourcePath, TargetPath: String;
begin
  if not DirExists(SourceDir) then exit;
  if not ForceDirectories(TargetDir) then
    RaiseException('Cannot create Android data directory.');
  if FindFirst(AddBackslash(SourceDir) + '*', Entry) then
  begin
    try
      repeat
        if (Entry.Name <> '.') and (Entry.Name <> '..') then
        begin
          { Do not follow user-created junctions or links outside the data tree. }
          if (Entry.Attributes and $400) <> 0 then
            RaiseException('Android data contains a link. Please migrate this item manually.');
          SourcePath := AddBackslash(SourceDir) + Entry.Name;
          TargetPath := AddBackslash(TargetDir) + Entry.Name;
          if (Entry.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
            CopyMissingData(SourcePath, TargetPath)
          else if not FileExists(TargetPath) then
            if not CopyFile(SourcePath, TargetPath, True) then
              RaiseException('Cannot copy Android data. The original data is unchanged.');
        end;
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if FileExists(AndroidDirectory + '\session.json') then
    Result := 'Please restore the phone location and close ZJU-AC before updating.';
  if FileExists(AddBackslash(StandaloneDirectory) + 'ZJU-AC.exe') then
    Result := 'The old Android installation shares a main program directory. Please resolve that installation before upgrading.';
  if FileExists(ExpandConstant('{app}\components\android-location\data\session.json')) or
       FileExists(StandaloneDirectory + '\data\session.json') then
      Result := 'Please restore the phone location and close Android USB Location before updating.';
end;

function InitializeUninstall: Boolean;
begin
  Result := not FileExists(AndroidDirectory + '\session.json');
  if not Result then
    SuppressibleMsgBox('Please restore the phone location before uninstalling ZJU-AC. Recovery data has been kept.',
      mbError, MB_OK, IDOK);
end;

procedure RegisterExtraCloseApplicationsResources;
begin
#if VER >= EncodeVer(7, 0, 0)
  RegisterExtraCloseApplicationsResource(ExpandConstant('{app}\components\android-location\ZJU-AC-Android.exe'));
  RegisterExtraCloseApplicationsResource(AddBackslash(StandaloneDirectory) + 'ZJU-AC-Android.exe');
#else
  RegisterExtraCloseApplicationsResource(False, ExpandConstant('{app}\components\android-location\ZJU-AC-Android.exe'));
  RegisterExtraCloseApplicationsResource(False, AddBackslash(StandaloneDirectory) + 'ZJU-AC-Android.exe');
#endif
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  OldDirectory, OldUninstaller, OldExecutable: String;
  ExitCode: Integer;
begin
  if CurStep <> ssPostInstall then exit;
  OldDirectory := StandaloneDirectory;
  if not FileExists(AndroidDirectory + '\.unified-usb-migrated') then
  begin
    CopyMissingData(OldDirectory + '\data', AndroidDirectory);
    CopyMissingData(
      ExpandConstant('{app}\components\android-location\data'),
      AndroidDirectory);
    if not ForceDirectories(AndroidDirectory) then
      RaiseException('Cannot create the Android data directory.');
    if not SaveStringToFile(AndroidDirectory + '\.unified-usb-migrated', 'completed', False) then
      RaiseException('Cannot save Android migration status. The original data is unchanged.');
  end;
  OldUninstaller := AddBackslash(OldDirectory) + 'unins000.exe';
  if FileExists(OldUninstaller) then
  begin
    if not Exec(OldUninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '',
        SW_HIDE, ewWaitUntilTerminated, ExitCode) then
      RaiseException('Cannot retire the old Android window. Please exit it and run Setup again.');
    if (ExitCode <> 0) and (ExitCode <> 3010) then
      RaiseException('Please finish uninstalling the old Android window and run Setup again.');
  end;
  OldExecutable := ExpandConstant('{app}\components\android-location\ZJU-AC-Android.exe');
  if FileExists(OldExecutable) then
    if not DeleteFile(OldExecutable) then
      RaiseException('Please close the old Android window and run Setup again. Its data has been kept.');
#ifndef OwnershipTest
  { The main USB page replaces the separate legacy window. }
  DeleteFile(ExpandConstant('{group}\Android USB Location.lnk'));
  DeleteFile(ExpandConstant('{autodesktop}\Android USB Location.lnk'));
#endif
end;
