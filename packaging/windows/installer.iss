; Inno Setup 6 script for DM32-CPS (Windows x64)
; Build with: iscc /DMyAppVersion=0.1.0 packaging\windows\installer.iss
; The script is located in packaging\windows\, so all relative paths are
; resolved relative to that directory.

#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif

#define MyAppName "DM32-CPS"
#define MyAppPublisher "DM32-CPS"
#define MyAppExeName "DM32-CPS.exe"
#define MyAppCliName "dm32cps-cli.exe"
#define MyAppDataExt ".data"
#define MyAppDataProgId "DM32CPS.DataFile"

[Setup]
AppId={{6D4E7C3A-2B5F-4A8E-9C1D-7F3B8E2A4C61}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=dm32-cps-{#MyAppVersion}-windows-x64-setup
SetupIconFile=..\..\build\icons\dm32-cps.ico
LicenseFile=..\..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
ChangesEnvironment=yes
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "associate_data"; Description: "Associate .data codeplug files with {#MyAppName}"; GroupDescription: "File associations:"; Flags: unchecked
Name: "addpath"; Description: "Add {#MyAppName} CLI to the user PATH"; GroupDescription: "Command line:"; Flags: unchecked
Name: "clishortcut"; Description: "Create a Start Menu shortcut for {#MyAppName} CLI"; GroupDescription: "Command line:"; Flags: unchecked

[Files]
Source: "..\..\dist\dm32-cps\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{autoprograms}\{#MyAppName} CLI"; Filename: "{app}\{#MyAppCliName}"; Tasks: clishortcut

[Registry]
Root: HKA; Subkey: "Software\Classes\{#MyAppDataProgId}"; ValueType: string; ValueName: ""; ValueData: "DM32-CPS Codeplug"; Flags: uninsdeletekey; Tasks: associate_data
Root: HKA; Subkey: "Software\Classes\{#MyAppDataProgId}"; ValueType: string; ValueName: "FriendlyTypeName"; ValueData: "DM32-CPS Codeplug"; Tasks: associate_data
Root: HKA; Subkey: "Software\Classes\{#MyAppDataProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associate_data
Root: HKA; Subkey: "Software\Classes\{#MyAppDataProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate_data
Root: HKA; Subkey: "Software\Classes\{#MyAppDataExt}"; ValueType: string; ValueName: ""; ValueData: "{#MyAppDataProgId}"; Flags: uninsdeletevalue; Tasks: associate_data
Root: HKA; Subkey: "Software\Classes\{#MyAppDataExt}"; ValueType: string; ValueName: "Content Type"; ValueData: "application/x-dm32cps-data"; Tasks: associate_data
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: "{#MyAppDataExt}"; ValueData: ""; Tasks: associate_data

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  EnvironmentKey = 'Environment';

procedure AddToUserPath(const Dir: string);
var
  Current, Updated, Prefix: string;
begin
  if not RegQueryStringValue(HKCU, EnvironmentKey, 'Path', Current) then
    Current := '';
  Prefix := Lowercase(Current) + ';';
  if Pos(Lowercase(Dir) + ';', Prefix) > 0 then
    Exit;
  if Current = '' then
    Updated := Dir
  else
    Updated := Current + ';' + Dir;
  RegWriteExpandStringValue(HKCU, EnvironmentKey, 'Path', Updated);
end;

procedure RemoveFromUserPath(const Dir: string);
var
  Current, Entry, Updated: string;
  I: Integer;
begin
  if not RegQueryStringValue(HKCU, EnvironmentKey, 'Path', Current) then
    Exit;
  Updated := '';
  I := 1;
  while I <= Length(Current) do
  begin
    while (I <= Length(Current)) and (Current[I] = ';') do
      Inc(I);
    Entry := '';
    while (I <= Length(Current)) and (Current[I] <> ';') do
    begin
      Entry := Entry + Current[I];
      Inc(I);
    end;
    if (Entry <> '') and (CompareText(Entry, Dir) <> 0) then
    begin
      if Updated <> '' then
        Updated := Updated + ';';
      Updated := Updated + Entry;
    end;
  end;
  if CompareText(Updated, Current) <> 0 then
    RegWriteExpandStringValue(HKCU, EnvironmentKey, 'Path', Updated);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addpath') then
    AddToUserPath(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveFromUserPath(ExpandConstant('{app}'));
end;
