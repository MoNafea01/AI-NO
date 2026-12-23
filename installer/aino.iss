; The Windows installer, made by build.py. It needs no administrator: AI-NO is only for this user.
; Projects are in %USERPROFILE%\.aino, which neither installing nor removing AI-NO touches.

#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6B1C7D0E-0E0B-4C0A-9E55-2F1B7A3C8D41}
AppName=AI-NO
AppVersion={#Version}
AppPublisher=AI-NO
DefaultDirName={localappdata}\Programs\AI-NO
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=build\AI-NO\LICENSE.txt
OutputDir=dist
OutputBaseFilename=AI-NO-Setup-{#Version}
SetupIconFile=aino.ico
UninstallDisplayIcon={app}\aino.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; AI-NO closes itself first, see StopRunning.
CloseApplications=no

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"; Flags: unchecked

[InstallDelete]
; What an older version had and this one has not. PyTorch in {app}\pytorch stays.
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "build\AI-NO\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\AI-NO"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m app.local --installed"; WorkingDir: "{app}"; IconFilename: "{app}\aino.ico"; AppUserModelID: "AI-NO"
Name: "{autodesktop}\AI-NO"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m app.local --installed"; WorkingDir: "{app}"; IconFilename: "{app}\aino.ico"; AppUserModelID: "AI-NO"; Tasks: desktop

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m app.local --installed"; WorkingDir: "{app}"; Description: "Open AI-NO"; Flags: postinstall nowait skipifsilent
; After an update from inside AI-NO.
Filename: "{app}\python\pythonw.exe"; Parameters: "-m app.local --installed"; WorkingDir: "{app}"; Flags: nowait; Check: OpenAgain

[UninstallDelete]
Type: filesandordirs; Name: "{app}\pytorch"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\python"

[Code]
var
  Torch: TInputOptionWizardPage;

procedure InitializeWizard;
begin
  Torch := CreateInputOptionPage(wpSelectDir, 'Neural networks',
    'Choose the PyTorch that neural networks use.',
    'AI-NO downloads it when it first opens. You can change this later in its settings.',
    True, False);
  Torch.Add('For any computer (CPU), about 115 MB');
  Torch.Add('For an NVIDIA graphics card, about 545 MB');
  Torch.Add('Not now. Everything except neural networks works without it');
  Torch.SelectedValueIndex := 0;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // An update keeps what is there.
  Result := (PageID = Torch.ID) and DirExists(ExpandConstant('{app}\pytorch'));
end;

function OpenAgain: Boolean;
begin
  Result := ExpandConstant('{param:OPEN|}') = '1';
end;

procedure StopRunning;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\python\pythonw.exe')) then
    Exec(ExpandConstant('{app}\python\pythonw.exe'), '-m app.local --stop',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunning;
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Choice: String;
begin
  if (CurStep <> ssPostInstall) or DirExists(ExpandConstant('{app}\pytorch')) then
    Exit;
  // For a silent install: /TORCH=cpu, gpu or none.
  Choice := ExpandConstant('{param:TORCH|}');
  if Choice = '' then
    case Torch.SelectedValueIndex of
      0: Choice := 'cpu';
      1: Choice := 'gpu';
    end;
  ForceDirectories(ExpandConstant('{app}\pytorch'));
  if (Choice = 'cpu') or (Choice = 'gpu') then
    SaveStringToFile(ExpandConstant('{app}\pytorch\wanted.txt'), Choice, False);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    StopRunning;
end;
