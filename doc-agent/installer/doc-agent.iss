#ifndef Payload
  #error Pass the staged Payload path to ISCC.
#endif
#ifndef BuildVersion
  #error Pass the application version to ISCC.
#endif
#ifndef DistDir
  #error Pass the installer output folder to ISCC.
#endif

[Setup]
AppId={{E7888F0E-698E-461E-9438-B6368FB7BEAD}
AppName=Project RICH
AppVersion={#BuildVersion}
DefaultDirName={localappdata}\Programs\Project RICH\doc-agent
DefaultGroupName=Project RICH
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
WizardStyle=modern
OutputDir={#DistDir}
OutputBaseFilename=Project-RICH-Setup-x64
Compression=lzma2/fast
SolidCompression=yes
RestartApplications=no
SetupIconFile={#Payload}\app\rich.ico
UninstallDisplayIcon={app}\app\rich.ico

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts"

[Dirs]
Name: "{code:GetDataDirectory}"; Flags: uninsneveruninstall

[Files]
Source: "{#Payload}\vc_redist.x64.exe"; Flags: dontcopy
Source: "{#Payload}\runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Project RICH"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\launch.py"" --desktop"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\rich.ico"
Name: "{group}\Stop Project RICH"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\launch.py"" --stop"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\rich.ico"
Name: "{group}\Data Folder"; Filename: "{code:GetDataDirectory}"
Name: "{group}\Installation Guide"; Filename: "{app}\app\INSTALL.txt"
Name: "{userdesktop}\Project RICH Desktop"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\launch.py"" --desktop"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\rich.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\launch.py"" --desktop"; WorkingDir: "{app}\app"; Description: "Launch Project RICH"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\data-location.txt"

[Code]
var
  DataPage: TInputDirWizardPage;
  PreviousFolder: String;

procedure InitializeWizard;
begin
  DataPage := CreateInputDirPage(wpSelectDir, 'Choose the data folder',
    'Choose where Project RICH will keep its settings and documents.',
    'This folder holds uploads, results, lookup.xlsx and the document index. Setup keeps this folder when you uninstall.',
    False, '');
  DataPage.Add('');
  PreviousFolder := GetPreviousData('DataDirectory', '');
  DataPage.Values[0] := ExpandConstant('{param:DATADIR|}');
  if DataPage.Values[0] = '' then
    DataPage.Values[0] := GetPreviousData('DataDirectory', ExpandConstant('{localappdata}\Project RICH\doc-agent-data'));
end;

function GetDataDirectory(Param: String): String;
begin
  Result := DataPage.Values[0];
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'DataDirectory', GetDataDirectory(''));
end;

function DataDirectoryError: String;
var
  AppPath, DataPath: String;
begin
  Result := '';
  if not ((Length(DataPage.Values[0]) >= 3) and (Copy(DataPage.Values[0], 2, 2) = ':\')) then begin
    Result := 'Choose an absolute data folder on a local drive.';
    Exit;
  end;
  DataPage.Values[0] := ExpandFileName(DataPage.Values[0]);
  AppPath := AddBackslash(Lowercase(ExpandFileName(WizardDirValue)));
  DataPath := AddBackslash(Lowercase(DataPage.Values[0]));
  if (Pos(AppPath, DataPath) = 1) or (Pos(DataPath, AppPath) = 1) then
    Result := 'Choose separate folders for the program and app data.';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Problem: String;
begin
  Result := True;
  if (CurPageID = DataPage.ID) and not WizardSilent then begin
    Problem := DataDirectoryError;
    if Problem <> '' then begin
      MsgBox(Problem, mbError, MB_OK);
      Result := False;
    end else if (PreviousFolder <> '') and
        (CompareText(AddBackslash(ExpandFileName(PreviousFolder)), AddBackslash(DataPage.Values[0])) <> 0) then begin
      Result := MsgBox('Your previous workspace is in ' + PreviousFolder + '.' + #13#10 +
        'Choosing another folder will not move your documents, scan progress or saved rules.' + #13#10 +
        'Use the different folder anyway?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    end else if (PreviousFolder <> '') and not DirExists(PreviousFolder) then begin
      Result := MsgBox('The previous data folder is unavailable. Check the drive before continuing.' + #13#10 +
        'Create an empty workspace here?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    end;
  end;
end;

function RuntimeInstalled: Boolean;
var
  Key: String;
  Installed, Major, Minor, Build: Cardinal;
begin
  Key := 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  Result := RegQueryDWordValue(HKLM64, Key, 'Installed', Installed) and (Installed = 1)
    and RegQueryDWordValue(HKLM64, Key, 'Major', Major) and (Major = 14)
    and RegQueryDWordValue(HKLM64, Key, 'Minor', Minor)
    and RegQueryDWordValue(HKLM64, Key, 'Bld', Build)
    and ((Minor > 44) or ((Minor = 44) and (Build >= 35211)));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := DataDirectoryError;
  if Result <> '' then Exit;
  if not ForceDirectories(GetDataDirectory('')) then begin
    Result := 'Setup could not create the data folder. Choose a folder your Windows account can write to.';
    Exit;
  end;
  if RuntimeInstalled then Exit;

  ExtractTemporaryFile('vc_redist.x64.exe');
  if not ShellExec('runas', ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart', '',
      SW_HIDE, ewWaitUntilTerminated, ResultCode) then begin
    Result := 'Windows administrator approval is required to install the bundled Microsoft Visual C++ runtime.';
  end else if (ResultCode = 3010) or (ResultCode = 1641) then begin
    NeedsRestart := True;
    Result := 'Restart Windows to finish installing the Microsoft Visual C++ runtime, then run doc-agent Setup again.';
  end else if not RuntimeInstalled then begin
    Result := 'Microsoft Visual C++ runtime installation failed (code ' + IntToStr(ResultCode) + ').';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Lines: TArrayOfString;
begin
  if CurStep = ssPostInstall then begin
    SetArrayLength(Lines, 1);
    Lines[0] := GetDataDirectory('');
    if not SaveStringsToUTF8File(ExpandConstant('{app}\data-location.txt'), Lines, False) then
      RaiseException('Setup could not save the selected data folder.');
  end;
end;
