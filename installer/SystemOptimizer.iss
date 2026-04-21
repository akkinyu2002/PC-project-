#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "System Optimizer"
#define MyAppPublisher "System Optimizer"
#define MyAppExeName "SystemOptimizer.exe"

[Setup]
AppId={{F4D03B6E-8D12-4B29-9E53-3A0AA4F0F171}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\System Optimizer
DefaultGroupName=System Optimizer
DisableProgramGroupPage=yes
OutputDir=..\release
OutputBaseFilename=SystemOptimizerSetup_{#MyAppVersion}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "startupicon"; Description: "Run at user logon (suggest mode)"; GroupDescription: "Startup options:"

[Dirs]
Name: "{localappdata}\SystemOptimizer"

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\config.yaml"; DestDir: "{localappdata}\SystemOptimizer"; DestName: "config.yaml"; Flags: onlyifdoesntexist
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\System Optimizer"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--config ""{localappdata}\SystemOptimizer\config.yaml"" --mode suggest"; WorkingDir: "{localappdata}\SystemOptimizer"
Name: "{autodesktop}\System Optimizer"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--config ""{localappdata}\SystemOptimizer\config.yaml"" --mode suggest"; WorkingDir: "{localappdata}\SystemOptimizer"; Tasks: desktopicon
Name: "{userstartup}\System Optimizer"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--config ""{localappdata}\SystemOptimizer\config.yaml"" --mode suggest"; WorkingDir: "{localappdata}\SystemOptimizer"; Tasks: startupicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--config ""{localappdata}\SystemOptimizer\config.yaml"" --mode suggest"; WorkingDir: "{localappdata}\SystemOptimizer"; Description: "Launch System Optimizer now"; Flags: nowait postinstall skipifsilent
