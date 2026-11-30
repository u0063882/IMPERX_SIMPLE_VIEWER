#ifndef AppSource
  #error AppSource must be supplied by build_installer.bat
#endif

[Setup]
AppId=ImperxSimpleViewer
AppName=Imperx Viewer
AppVersion=1.0.1
DefaultDirName={autopf}\ImperxViewer
DefaultGroupName=Imperx Viewer
OutputDir=installer
OutputBaseFilename=ImperxViewer_Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\ImperxViewer.exe
CloseApplications=yes

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

Source: "User_manual.html"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Icons]
Name: "{group}\Imperx Viewer"; Filename: "{app}\ImperxViewer.exe"
Name: "{group}\User manual"; Filename: "{app}\User_manual.html"
Name: "{autodesktop}\Imperx Viewer"; Filename: "{app}\ImperxViewer.exe"; Tasks: desktopicon

[Code]
const
  RuleName = 'Imperx Simple Viewer UDP';

function RemoveFirewallRule(): Boolean;
var
  ResultCode: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\netsh.exe'),
    'advfirewall firewall delete rule name="' + RuleName + '" program="' +
    ExpandConstant('{app}\ImperxViewer.exe') + '"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    RemoveFirewallRule();
    if not Exec(ExpandConstant('{sys}\netsh.exe'),
      'advfirewall firewall add rule name="' + RuleName +
      '" dir=in action=allow protocol=UDP profile=any remoteip=169.254.0.0/16 program="' +
      ExpandConstant('{app}\ImperxViewer.exe') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      MsgBox('Could not launch firewall configuration. Contact your administrator.', mbError, MB_OK)
    else if ResultCode <> 0 then
      MsgBox('Firewall rule creation failed. Camera streaming may be blocked. Contact your administrator.', mbError, MB_OK);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemoveFirewallRule();
end;
