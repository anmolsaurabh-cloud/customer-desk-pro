; Inno Setup Script for Customer Desk Pro (Windows System Installer)
#ifndef AppVersion
  #define AppVersion "4.2.1"
#endif

[Setup]
AppId={{8D6D4D2E-9F53-4E2A-9B7A-7C91D8A5F410}
AppName=Customer Desk Pro
AppVersion={#AppVersion}
AppVerName=Customer Desk Pro v{#AppVersion}
AppPublisher=Customer Desk Pro
AppPublisherURL=https://customer-desk-pro.onrender.com
AppSupportURL=https://github.com/anmolsaurabh-cloud/customer-desk-pro
DefaultDirName={autopf}\Customer Desk Pro
DefaultGroupName=Customer Desk Pro
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=CustomerDeskPro-Windows-Setup
SetupIconFile=app_icon.ico
UninstallDisplayIcon={app}\CustomerDeskPro.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\CustomerDeskPro.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Customer Desk Pro"; Filename: "{app}\CustomerDeskPro.exe"
Name: "{group}\Uninstall Customer Desk Pro"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Customer Desk Pro"; Filename: "{app}\CustomerDeskPro.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CustomerDeskPro.exe"; Description: "{cm:LaunchProgram,Customer Desk Pro}"; Flags: nowait postinstall skipifsilent
