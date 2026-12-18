; NoteX 安裝檔（Inno Setup 6）。
; 先打包：.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm
; 再編譯：ISCC.exe packaging\notex.iss   → dist\NoteX-Setup-<版本>.exe
;
; 只裝給目前使用者（不需要系統管理員）。解除安裝不會動到書庫（文件\NoteX 書櫃）。

#define AppName "NoteX"
#define AppVersion GetEnv("NOTEX_VERSION")
#if AppVersion == ""
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6E0B4B0B-6B55-4B52-9C8B-9D4B5B8C1E72}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=NoteX-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 程式圖示：tools\build_icon.py 產生
SetupIconFile=..\notex\resources\notex.ico
UninstallDisplayIcon={app}\NoteX.exe
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "在桌面建立捷徑"

[InstallDelete]
; 升級時先清掉舊版的程式檔，免得殘留的舊模組被載入
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\NoteX\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\NoteX.exe"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\NoteX.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\NoteX.exe"; Description: "開啟 NoteX"; Flags: nowait postinstall skipifsilent
