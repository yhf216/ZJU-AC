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
Source: "{#AndroidSetupFile}"; DestDir: "{tmp}"; DestName: "ZJU-AC-Android-Setup.exe"; Flags: deleteafterinstall nocompression; Components: androidlocation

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
  { A new path is required because older core uninstall logs own the old path. }
  Result := ExpandConstant('{app}\addons\android-location');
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
  if WizardIsComponentSelected('androidlocation') then
    if FileExists(ExpandConstant('{app}\components\android-location\data\session.json')) or
       FileExists(AndroidDirectory + '\data\session.json') then
      Result := 'Please restore the phone location and close Android USB Location before updating.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Parameters: String;
  ExitCode: Integer;
begin
  if (CurStep <> ssPostInstall) or not WizardIsComponentSelected('androidlocation') then exit;
  if not FileExists(AndroidDirectory + '\data\.legacy-migrated') then
    CopyMissingData(
      ExpandConstant('{app}\components\android-location\data'),
      AndroidDirectory + '\data');
  Parameters := '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /DIR="' + AndroidDirectory + '"';
  if WizardIsTaskSelected('desktopicon') then
    Parameters := Parameters + ' /TASKS="desktopicon"'
  else
    Parameters := Parameters + ' /TASKS=""';
  if Pos('/NOICONS', Uppercase(GetCmdTail)) > 0 then
    Parameters := Parameters + ' /NOICONS';
  if not Exec(ExpandConstant('{tmp}\ZJU-AC-Android-Setup.exe'), Parameters, '',
      SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    RaiseException('Cannot start the Android component installer. Please run Setup again.');
  if (ExitCode <> 0) and (ExitCode <> 3010) then
    RaiseException('Android component installation did not finish. Please run Setup again.');
  if not SaveStringToFile(AndroidDirectory + '\data\.legacy-migrated', 'completed', False) then
    RaiseException('Cannot save the Android migration status. The original data is unchanged.');
#ifndef OwnershipTest
  { Retire the old shortcuts only after the separate installation succeeds. }
  DeleteFile(ExpandConstant('{group}\Android USB Location.lnk'));
  DeleteFile(ExpandConstant('{autodesktop}\Android USB Location.lnk'));
#endif
end;
