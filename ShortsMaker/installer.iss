[Setup]
AppName=AI Shorts Maker
AppVersion=0.1
DefaultDirName={localappdata}\Programs\AIShortsMaker
DefaultGroupName=AI Shorts Maker
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=output
OutputBaseFilename=AIShortsMakerSetup
DiskSpanning=no
[Files]
Source: "dist\ShortsMaker\*"; DestDir: "{app}"; Flags: recursesubdirs
[Icons]
Name: "{group}\AI Shorts Maker"; Filename: "{app}\ShortsMaker.exe"
Name: "{userdesktop}\AI Shorts Maker"; Filename: "{app}\ShortsMaker.exe"
