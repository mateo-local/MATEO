; MATEO — script de Inno Setup
;
; La versión debe coincidir con el archivo VERSION de la raíz del proyecto.
; tests/test_version.py lo comprueba, así que una release no puede publicarse
; con los números desalineados (en RC11 el instalador decía rc9, el título de
; la ventana rc9 y VERSION rc11).

#define MyAppName "MATEO"
#define MyAppVersion "1.7.66"
#define MyAppPublisher "MATEO"
#define MyAppExeName "MATEO.exe"

[Setup]
AppId={{B387D49F-310F-4BD6-B03E-2397E60CB536}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\MATEO
DefaultGroupName=MATEO
OutputBaseFilename=MATEO-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; PySide6 6.7 requiere Windows 10 1809 o superior.
MinVersion=10.0.17763
WizardStyle=modern
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
PrivilegesRequiredOverridesAllowed=dialog
; Icono propio: la marca de la app (cuadrado verde con «M»), el mismo que
; la interfaz muestra en la barra lateral. Lo genera /tmp/make_icon.py
; a partir de assets/fonts/DejaVuSans-Bold.ttf.
SetupIconFile=MATEO.ico
; Sin firma de código: no hay presupuesto para un certificado, así que
; SmartScreen seguirá preguntando si confías en la app al instalarla.
; Eso no cambia con esta versión y no se puede arreglar gratis.

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "..\dist\MATEO\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Avisos de licencias de terceros (Lucide ISC, iconos derivados de Feather
; MIT): ya venían en el ZIP; el instalador también los lleva junto a la app.
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Los datos del usuario viven en %LOCALAPPDATA%\MATEO y NO se borran al
; desinstalar: el instalador solo retira la aplicación. Si quieres eliminarlos,
; hazlo a mano desde esa carpeta.
Type: filesandordirs; Name: "{app}\_internal\models"
Type: filesandordirs; Name: "{app}\_internal\runtime"
