; Inno Setup 7 Script for Hyper Set Tools v7.0.0 (Prism Workspace OS) - Production Edition
; Cross-app Fluent UI 11-App Suite (HyperVideo Win, MP4Auto, Renamer, Text Writer, Mantra Jaap, HyperSheets, MC6, VL1, PDFViewer4, 500i, Loop100)

#define MyAppName "Hyper Set Tools"
#define MyAppVersion "7.0.0"
#define MyAppPublisher "Chotu TPP"
#define MyAppExeName "HyperVideoWin.exe"
#define MyAppUserModelId "HyperVideoWin.Production.Windows11.App"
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
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=build
OutputBaseFilename=HyperSetTools_InnoPayload
SetupIconFile=resources\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/fast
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
ChangesEnvironment=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startmenuicon"; Description: "Create a Start Menu shortcut"; GroupDescription: "{cm:AdditionalIcons}"
Name: "taskbaricon"; Description: "Create a Taskbar / Quick Launch shortcut"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "Add Hyper Set Tools & bundled FFmpeg to User PATH (Recommended)"; GroupDescription: "System Integration:"; Flags: checkedonce
Name: "installdev"; Description: "Also install standalone Python 3.13, PySide6, pytest, and psutil (Optional: for source development)"; GroupDescription: "System Integration:"; Flags: unchecked

[Files]
Source: "dist\HyperVideoWin\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "vendor\ffmpeg\ffmpeg.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "vendor\ffmpeg\ffprobe.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "resources\icon.ico"; DestDir: "{app}\resources"; Flags: ignoreversion
Source: "resources\icon.png"; DestDir: "{app}\resources"; Flags: ignoreversion
Source: "docs\USER_GUIDE.html"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "setup_environment.bat"; DestDir: "{app}"; Flags: ignoreversion

; Bundled Developer Source Code ({app}\source)
Source: "main.py"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "HyperVideoWin.spec"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "build_release.py"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "installer.iss"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "create_icon.py"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "run_app.bat"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "setup_environment.bat"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "DESIGN.md"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "requirements.txt"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "install_linux.sh"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "install_macos.command"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "Multi_Round_Video_Speed_Up_+_Join.ipynb"; DestDir: "{app}\source"; Flags: ignoreversion
Source: "core\*.py"; DestDir: "{app}\source\core"; Flags: ignoreversion
Source: "gui\*.py"; DestDir: "{app}\source\gui"; Flags: ignoreversion
Source: "installer_app\*.py"; DestDir: "{app}\source\installer_app"; Flags: ignoreversion
Source: "tests\*.py"; DestDir: "{app}\source\tests"; Flags: ignoreversion
Source: "linux\*"; DestDir: "{app}\source\linux"; Flags: ignoreversion
Source: "macos\*"; DestDir: "{app}\source\macos"; Flags: ignoreversion
Source: "docs\*"; DestDir: "{app}\source\docs"; Flags: ignoreversion
Source: "resources\*"; DestDir: "{app}\source\resources"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon; IconFilename: "{app}\resources\icon.ico"; AppUserModelID: "{#MyAppUserModelId}"
Name: "{autoprograms}\{#MyAppName} User Guide"; Filename: "{app}\docs\USER_GUIDE.html"; Tasks: startmenuicon
Name: "{autoprograms}\{#MyAppName} Source Code"; Filename: "{app}\source"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; IconFilename: "{app}\resources\icon.ico"; AppUserModelID: "{#MyAppUserModelId}"
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: taskbaricon; IconFilename: "{app}\resources\icon.ico"; AppUserModelID: "{#MyAppUserModelId}"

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
    'User Data & Database Configuration (All 11 Apps)',
    'Choose whether to keep or reset saved user data across all 11 apps.',
    'Hyper Set Tools stores all user data across all 11 integrated apps in hyper_video.db.' + #13#10#13#10 +
    'Note: Python, PySide6, Qt6, WebEngine, FFmpeg, FFprobe, and source code are bundled offline.' + #13#10#13#10 +
    'Please choose your preferred installation mode:',
    True, False
  );

  DataChoicePage.Add('Keep existing user data & database across all apps (Recommended)' + #13#10 +
                     '   Preserves all HyperVideo Win history, MP4Auto settings, HyperBatch undo history, and preferences.');
  DataChoicePage.Add('Fresh start (Delete existing user database)' + #13#10 +
                     '   Cleans previous database files for a completely fresh start across all apps.');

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
    if DirExists(AppDir + '\source') then
      DelTree(AppDir + '\source', True, True, True);
    if DirExists(AppDir + '\_internal') then
      DelTree(AppDir + '\_internal', True, True, True);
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

// 4. Add App/FFmpeg Folder to User PATH safely and install optional Dev Tools
procedure AddAppDirToUserPath;
var
  Paths, AppDir: String;
begin
  AppDir := ExpandConstant('{app}');
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths) then
    Paths := '';
  if Pos(Lowercase(AppDir), Lowercase(Paths)) = 0 then
  begin
    if (Paths <> '') and (Paths[Length(Paths)] <> ';') then
      Paths := Paths + ';';
    Paths := Paths + AppDir;
    RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths);
  end;
end;

procedure InstallDevPrerequisites;
var
  ResultCode: Integer;
  PsCmd: String;
begin
  PsCmd := '-NoProfile -ExecutionPolicy Bypass -Command ' +
           '"$py = Get-Command python -ErrorAction SilentlyContinue; ' +
           'if (-not $py) { ' +
           '  & winget install Python.Python.3.13 --accept-package-agreements --accept-source-agreements --silent; ' +
           '  $env:Path = [System.Environment]::GetEnvironmentVariable(''Path'',''Machine'') + '';'' + [System.Environment]::GetEnvironmentVariable(''Path'',''User''); ' +
           '}; ' +
           '$pyExe = ''python''; ' +
           'if (-not (Get-Command python -ErrorAction SilentlyContinue)) { ' +
           '  $cand = Join-Path $env:LOCALAPPDATA ''Programs\Python\Python313\python.exe''; ' +
           '  if (Test-Path $cand) { $pyExe = $cand } ' +
           '}; ' +
           '& $pyExe -m pip install --upgrade pip; ' +
           '& $pyExe -m pip install PySide6 pytest psutil;"';

  Exec('powershell.exe', PsCmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// 5. Hook into installation lifecycle
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    // Clean old binary files from previous installation
    CleanPreviousAppFiles;

    // If user chose "Fresh start" or /freshdata=1 passed silently
    if (ExpandConstant('{param:freshdata|0}') = '1') or (DataChoicePage.SelectedValueIndex = 1) then
    begin
      DeleteUserDatabase;
    end;
  end
  else if CurStep = ssPostInstall then
  begin
    // Add bundled FFmpeg & App dir to User PATH
    if WizardIsTaskSelected('addtopath') then
    begin
      AddAppDirToUserPath;
    end;

    // Check and install standalone Dev tools (Python, PySide6, pytest, psutil) if requested
    if WizardIsTaskSelected('installdev') then
    begin
      InstallDevPrerequisites;
    end;
  end;
end;

// 6. Uninstaller prompt: ask whether to delete or retain database
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DbDir, DbFile: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    DbDir := ExpandConstant('{localappdata}\HyperVideoWin');
    DbFile := DbDir + '\hyper_video.db';
    if (not UninstallSilent()) and FileExists(DbFile) then
    begin
      if MsgBox('Do you also want to delete all saved user data across all 11 apps in hyper_video.db?' + #13#10 +
                'Select "Yes" to remove all user data across all apps, or "No" to keep it for future reinstalls.',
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
