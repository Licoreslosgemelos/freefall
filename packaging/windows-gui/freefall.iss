; Instalador de Freefall para Windows (Inno Setup 6).
; Lo genera build.ps1 a partir de dist\Freefall (PyInstaller):
;   iscc /DAppVersion=0.3.0 /DSourceDir=..\..\dist\Freefall packaging\windows-gui\freefall.iss
;
; Instala para el usuario actual (sin permisos de administrador) en
; %LOCALAPPDATA%\Programs\Freefall, con acceso en el menú Inicio, acceso
; directo opcional en el escritorio, inicio opcional con Windows y
; desinstalador en "Aplicaciones instaladas".

#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\Freefall"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist"
#endif

[Setup]
AppId={{8C6F2A61-7B5E-4F7B-9B0E-F2E1A9C4D7A3}
AppName=Freefall
AppVersion={#AppVersion}
AppVerName=Freefall {#AppVersion}
AppPublisher=Freefall contributors
AppPublisherURL=https://github.com/walidboulanouar/freefall
AppSupportURL=https://github.com/walidboulanouar/freefall/issues
DefaultDirName={localappdata}\Programs\Freefall
DefaultGroupName=Freefall
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename=Freefall-Setup-{#AppVersion}-x64
SetupIconFile=..\..\src\freefall\gui\assets\icon.ico
UninstallDisplayIcon={app}\Freefall.exe
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
es.DesktopIcon=Crear un acceso directo en el escritorio
es.StartupIcon=Abrir Freefall al iniciar Windows
es.LaunchNow=Abrir Freefall ahora
en.DesktopIcon=Create a desktop shortcut
en.StartupIcon=Open Freefall when Windows starts
en.LaunchNow=Open Freefall now

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"
Name: "startup"; Description: "{cm:StartupIcon}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Freefall"; Filename: "{app}\Freefall.exe"; IconFilename: "{app}\Freefall.exe"
Name: "{group}\Desinstalar Freefall"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Freefall"; Filename: "{app}\Freefall.exe"; Tasks: desktopicon
Name: "{userstartup}\Freefall"; Filename: "{app}\Freefall.exe"; Tasks: startup

[Run]
Filename: "{app}\Freefall.exe"; Description: "{cm:LaunchNow}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM freefall-cli.exe /F"; Flags: runhidden; RunOnceId: "KillWorker"
