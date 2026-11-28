; Inno Setup 7 Script for Hyper Video Win - Production Edition
; Windows 11 Fluent UI Video Speed-Up & Concat Suite

#define MyAppName "Hyper Video Win"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Hyper Video Win"
#define MyAppExeName "HyperVideoWin.exe"
#define MyAppAssocName MyAppName + " Video Project"
#define MyAppAssocExt ".hvproj"
#define MyAppAssocKey StringChange(MyAppAssocName, " ", "") + MyAppAssocExt

[Setup]
; Basic Application Info
AppId={{B58F8D69-823E-4B7C-901D-2879E3352A89}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=installer
OutputBaseFilename=HyperVideoWin_Setup_v{#MyAppVersion}
SetupIconFile=resources\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UsedUserAreasWarning=no
CloseApplications=yes
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible
DisableDirPage=no
DisableProgramGroupPage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startmenuicon"; Description: "Create a Start Menu shortcut"; GroupDescription: "{cm:AdditionalIcons}"
Name: "taskbaricon"; Description: "Create a Taskbar / Quick Launch shortcut"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "HyperVideoWin.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "resources\icon.ico"; DestDir: "{app}\resources"; Flags: ignoreversion
Source: "resources\icon.png"; DestDir: "{app}\resources"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon; IconFilename: "{app}\resources\icon.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; IconFilename: "{app}\resources\icon.ico"
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: taskbaricon; IconFilename: "{app}\resources\icon.ico"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  DataChoicePage: TInputOptionWizardPage;

// 1. Create a dedicated Database Retention / Fresh Start wizard page
procedure InitializeWizard;
begin
  DataChoicePage := CreateInputOptionPage(
    wpSelectDir,
    'Database & User Data Configuration',
    'Choose whether to keep or reset your video transcoding history database.',
    'Hyper Video Win stores job queues, round history, crash recovery checkpoints,' + #13#10 +
    'and hardware settings in your user profile database (hyper_video.db).' + #13#10#13#10 +
    'Please choose your preferred installation mode:',
    True, False
  );

  DataChoicePage.Add('Keep existing database & history (Recommended)' + #13#10 +
                     '   Preserves all past job history, round analytics, and saved settings.');
  DataChoicePage.Add('Fresh start (Delete existing database)' + #13#10 +
                     '   Cleans previous database files for a completely clean installation.');

  DataChoicePage.SelectedValueIndex := 0; // Default: retain database
end;

// 2. Clean previous installation files in target directory
procedure CleanPreviousAppFiles;
var
  AppDir: String;
  FindRec: TFindRec;
  ItemPath: String;
begin
  AppDir := ExpandConstant('{app}');
  if DirExists(AppDir) then
  begin
    if FindFirst(AppDir + '\*.*', FindRec) then
    begin
      try
        repeat
          if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
          begin
            ItemPath := AppDir + '\' + FindRec.Name;
            // Only clean old files, never delete any .db files located in app directory
            if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0 then
            begin
              if Pos('.db', Lowercase(FindRec.Name)) = 0 then
                DeleteFile(ItemPath);
            end;
          end;
        until not FindNext(FindRec);
      finally
        FindClose(FindRec);
      end;
    end;
  end;
end;

// 3. Delete database files when user opted for Fresh Start
procedure DeleteUserDatabase;
var
  DbDir, DbFile: String;
begin
  DbDir := ExpandConstant('{localappdata}\HyperVideoWin');
  DbFile := DbDir + '\hyper_video.db';
  if FileExists(DbFile) then DeleteFile(DbFile);
  if FileExists(DbFile + '-wal') then DeleteFile(DbFile + '-wal');
  if FileExists(DbFile + '-shm') then DeleteFile(DbFile + '-shm');
end;

// 4. Hook into installation lifecycle
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    // Clean old binary files from previous installation
    CleanPreviousAppFiles;

    // If user chose "Fresh start", delete the database before installing
    if DataChoicePage.SelectedValueIndex = 1 then
    begin
      DeleteUserDatabase;
    end;
  end;
end;

// 5. Uninstaller prompt: ask whether to delete or retain database
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DbDir, DbFile: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    DbDir := ExpandConstant('{localappdata}\HyperVideoWin');
    DbFile := DbDir + '\hyper_video.db';
    if FileExists(DbFile) then
    begin
      if MsgBox('Do you also want to delete your job history database (hyper_video.db)?' + #13#10 +
                'Select "Yes" to remove all history, or "No" to keep it for future reinstalls.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DeleteFile(DbFile);
        if FileExists(DbFile + '-wal') then DeleteFile(DbFile + '-wal');
        if FileExists(DbFile + '-shm') then DeleteFile(DbFile + '-shm');
        RemoveDir(DbDir);
      end;
    end;
  end;
end;
