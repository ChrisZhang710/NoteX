; NoteX 安裝檔（Inno Setup 6.6 以上）。
; 先打包：.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm
; 再編譯：ISCC.exe packaging\notex.iss   → dist\NoteX-Setup-<版本>.exe
; 安裝檔的圖與使用說明：tools\build_guide.py（產生 packaging\art\ 與 notex\resources\guide\）
;
; 流程只有三步：歡迎（介紹＋桌面捷徑勾選）→ 安裝中（輪播功能介紹）→ 完成（開啟 NoteX）。
; 只裝給目前使用者（不需要系統管理員）。解除安裝不會動到書庫（文件\NoteX 書櫃）。
; 語言跟著 Windows 介面：繁體中文（ChineseTraditional.isl），其他一律英文。
;
; 測試版（看安裝畫面用，不影響真正裝好的 NoteX）：ISCC.exe /DTEST /DTESTDIR=<資料夾> packaging\notex.iss
;   換一個 AppId、裝到 TESTDIR、不建捷徑、不寫解除安裝資訊、壓縮快一點。

#define AppName "NoteX"
#define AppVersion GetEnv("NOTEX_VERSION")
#if AppVersion == ""
  #define AppVersion "0.1.0"
#endif
#define Art "art\"

[Setup]
#ifdef TEST
AppId={{6E0B4B0B-0000-4B52-9C8B-7E57000000AA}
DefaultDirName={#TESTDIR}
OutputBaseFilename=NoteX-Setup-test
Compression=lzma2/fast
Uninstallable=no
CreateUninstallRegKey=no
#else
AppId={{6E0B4B0B-6B55-4B52-9C8B-9D4B5B8C1E72}
DefaultDirName={localappdata}\Programs\{#AppName}
OutputBaseFilename=NoteX-Setup-{#AppVersion}
Compression=lzma2/max
#endif
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Chris Zhang
AppContact=chris@chriszhang.net
AppSupportURL=mailto:chris@chriszhang.net
AppCopyright=Copyright (C) Chris Zhang
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} Setup
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
SolidCompression=yes
; 外觀：跟著 Windows 淺色／深色；左邊大圖、右上小圖都是 tools\build_guide.py 畫的（各種螢幕縮放都有剛好的尺寸）
#define Welcome Art + "welcome_202.png," + Art + "welcome_269.png," + Art + "welcome_336.png," + Art + "welcome_403.png," + Art + "welcome_430.png," + Art + "welcome_498.png," + Art + "welcome_534.png"
#define Small Art + "small_58.png," + Art + "small_77.png," + Art + "small_97.png," + Art + "small_116.png," + Art + "small_124.png," + Art + "small_143.png," + Art + "small_159.png"
#ifdef LIGHT
WizardStyle=modern light windows11 hidebevels
#else
WizardStyle=modern dynamic windows11 hidebevels
#endif
; 深色模式要另外指定，不然會換回 Inno 內建的深色圖（我們的圖本來就是深藍底，兩種模式共用）
WizardImageFile={#Welcome}
WizardImageFileDynamicDark={#Welcome}
WizardSmallImageFile={#Small}
WizardSmallImageFileDynamicDark={#Small}
; 只留歡迎、安裝中、完成三頁：不問資料夾、不問開始功能表、不要「準備安裝」確認頁
DisableWelcomePage=no
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ShowLanguageDialog=no
LanguageDetectionMethod=uilanguage
; 程式圖示：tools\build_icon.py 產生
SetupIconFile=..\notex\resources\notex.ico
UninstallDisplayIcon={app}\NoteX.exe
UninstallDisplayName={#AppName}
CloseApplications=yes

[Languages]
; 第一個是預設：介面語言對不上的（日文、法文…）用英文
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "zh"; MessagesFile: "compiler:Default.isl,ChineseTraditional.isl"

[Messages]
; 「按下一步繼續」「按完成結束」不需要：按鈕上就寫著「安裝」「完成」
ClickNext=
ClickFinish=
zh.WelcomeLabel1=歡迎使用 NoteX
; 離開確認不會代換 [name]，名字直接寫
zh.ExitSetupMessage=還沒裝好。現在離開的話，NoteX 不會被安裝。%n%n之後可以再執行安裝檔完成安裝。%n%n要離開嗎？
en.ExitSetupMessage=Setup is not finished. If you exit now, NoteX will not be installed.%n%nYou can run Setup again later to finish.%n%nExit Setup?
zh.WelcomeLabel2=給理工科學生的電子課本：%n%n•  直接在課本上寫筆記、畫重點%n•  手寫算式，馬上算出答案%n•  選字就翻譯，圖裡的字也行%n%n按「安裝」就好，大約半分鐘，不用系統管理員權限。
en.WelcomeLabel1=Welcome to NoteX
en.WelcomeLabel2=An e-textbook reader for STEM students:%n%n•  Write notes and highlight right on the page%n•  Handwrite math and get the answer%n•  Select text to translate, even inside pictures%n%nJust click Install. It takes about half a minute and needs no admin rights.
en.InstallingLabel=Installing [name], about half a minute. Here is what it can do:
en.FinishedHeadingLabel=[name] is ready
en.FinishedLabelNoIcons=[name] is installed.
en.FinishedLabel=[name] is installed. Open it any time from the Start menu.
en.ConfirmUninstall=Remove %1?%n%nYour books and notes (Documents\NoteX 書櫃) are kept.

[CustomMessages]
zh.DesktopIcon=在桌面建立捷徑
en.DesktopIcon=Create a desktop shortcut
zh.GuideHint=第一次打開時，書櫃上會有一本「使用說明」：它也是一本書，可以直接在上面練習寫筆記。
en.GuideHint=The first time you open it, a NoteX Guide is waiting on your shelf. It is a book too, so you can practice on it.
zh.SlideLang=zh_TW
en.SlideLang=en

[InstallDelete]
; 升級時先清掉舊版的程式檔，免得殘留的舊模組被載入
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; 安裝中輪播的圖：只解到暫存資料夾給安裝畫面用，不裝進去。放最前面：固實壓縮時才解得快
Source: "{#Art}slide_*.png"; Flags: dontcopy
Source: "..\dist\NoteX\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
#ifndef TEST
Name: "{userprograms}\{#AppName}"; Filename: "{app}\NoteX.exe"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\NoteX.exe"; Check: WantDesktopIcon
#endif

[Run]
#ifndef TEST
Filename: "{app}\NoteX.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
#else
Filename: "{app}\NoteX.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent unchecked
#endif

[Code]
const
  SlideCount = 5;
  SlideRatio = 440;   { 輪播圖的高（寬 1000 時）}

var
  DesktopCheck: TNewCheckBox;
  Slide: TBitmapImage;
  SlideWidth: Integer;
  SlideShown: Integer;

{ build_guide.py 的 SLIDE_WIDTHS：同一張圖的幾種寬度 }
function SlideWidthAt(I: Integer): Integer;
begin
  case I of
    0: Result := 420;
    1: Result := 480;
    2: Result := 540;
    3: Result := 600;
    4: Result := 680;
    5: Result := 760;
    6: Result := 860;
  else
    Result := 1000;
  end;
end;

function SlideFile(I: Integer): String;
begin
  Result := 'slide_' + CustomMessage('SlideLang') + '_' + IntToStr(I + 1) + '_' + IntToStr(SlideWidth) + '.png';
end;

function IsUpgrade: Boolean;
var
  Key: String;
begin
  Key := ExpandConstant('Software\Microsoft\Windows\CurrentVersion\Uninstall\{#SetupSetting("AppId")}_is1');
  Result := RegKeyExists(HKCU, Key) or RegKeyExists(HKLM, Key);
end;

function WantDesktopIcon: Boolean;
begin
  Result := DesktopCheck.Checked;
end;

procedure ShowSlide(I: Integer);
begin
  if (Slide = nil) or (I = SlideShown) or (I < 0) or (I >= SlideCount) then
    Exit;
  try
    Slide.PngImage.LoadFromFile(ExpandConstant('{tmp}\') + SlideFile(I));
    SlideShown := I;
  except
    { 圖片有問題就不換，安裝照常 }
  end;
end;

procedure InitializeWizard;
var
  Page: TNewNotebookPage;
  TopY, AvailW, AvailH, Fit, I: Integer;
begin
  { 歡迎頁：桌面捷徑的勾選框接在介紹文字下面，不另外多一頁「選擇工作」 }
  WizardForm.WelcomeLabel2.Caption := Trim(WizardForm.WelcomeLabel2.Caption);
  WizardForm.WelcomeLabel2.AdjustHeight;
  DesktopCheck := TNewCheckBox.Create(WizardForm);
  DesktopCheck.Parent := WizardForm.WelcomePage;
  DesktopCheck.Left := WizardForm.WelcomeLabel2.Left;
  DesktopCheck.Top := WizardForm.WelcomeLabel2.Top + WizardForm.WelcomeLabel2.Height + ScaleY(14);
  DesktopCheck.Width := WizardForm.WelcomeLabel2.Width;
  DesktopCheck.Height := ScaleY(22);
  DesktopCheck.Caption := CustomMessage('DesktopIcon');
  { 升級時照舊：原本有桌面捷徑才勾 }
  DesktopCheck.Checked := (not IsUpgrade) or FileExists(ExpandConstant('{userdesktop}\{#AppName}.lnk'));

  { 安裝中：進度條底下輪播功能介紹。挑放得下的最大一張原尺寸顯示（Inno 縮放圖片會糊） }
  Page := WizardForm.InstallingPage;
  WizardForm.FilenameLabel.Visible := False;
  TopY := WizardForm.ProgressGauge.Top + WizardForm.ProgressGauge.Height + ScaleY(16);
  AvailW := Page.ClientWidth;
  AvailH := Page.ClientHeight - TopY;
  Fit := AvailW;
  if AvailH * 1000 div SlideRatio < Fit then
    Fit := AvailH * 1000 div SlideRatio;
  SlideWidth := SlideWidthAt(0);
  for I := 0 to 7 do
    if SlideWidthAt(I) <= Fit then
      SlideWidth := SlideWidthAt(I);
  for I := 0 to SlideCount - 1 do
    ExtractTemporaryFile(SlideFile(I));
  Slide := TBitmapImage.Create(WizardForm);
  Slide.Parent := Page;
  Slide.Width := SlideWidth;
  Slide.Height := SlideWidth * SlideRatio div 1000;
  Slide.Left := (AvailW - Slide.Width) div 2;
  Slide.Top := TopY + (AvailH - Slide.Height) div 2;
  Slide.BackColor := clNone;
  Slide.Center := True;
  SlideShown := -1;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  { 沒有「準備安裝」確認頁：歡迎頁的按鈕直接叫「安裝」（文件說要自己改） }
  if (CurPageID = wpWelcome) or (CurPageID = wpPreparing) then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall)
  else if CurPageID = wpFinished then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonFinish)
  else
    WizardForm.NextButton.Caption := SetupMessage(msgButtonNext);
  if CurPageID = wpInstalling then
    ShowSlide(0);
  if CurPageID = wpFinished then
  begin
    { 完成頁：提醒書櫃上有使用說明。Inno 這時才填好完成頁的字並排好勾選框，所以在這裡加、再把勾選框往下移 }
    WizardForm.FinishedLabel.Caption := Trim(WizardForm.FinishedLabel.Caption) + #13#10#13#10 + CustomMessage('GuideHint');
    WizardForm.FinishedLabel.AdjustHeight;
    WizardForm.RunList.Top := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height + ScaleY(18);
  end;
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
begin
  if MaxProgress > 0 then
    ShowSlide(Integer(Int64(CurProgress) * SlideCount div (Int64(MaxProgress) + 1)));
end;
