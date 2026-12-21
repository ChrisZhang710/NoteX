# winget 套件設定檔

送上去之後，大家就能用一行指令安裝：`winget install NoteX`。

## 送之前
1. 安裝檔先放到 GitHub Releases（見 ../README.md 第 2 點）。Google 雲端硬碟的網址不是直接下載，winget 的自動檢查不會過。
2. 把 `ChrisZhang.NoteX.installer.yaml` 裡的 `InstallerUrl` 換成那個網址。
3. 安裝檔重新編譯過的話，要重算 SHA256，在 PowerShell 跑：
   `(Get-FileHash dist\NoteX-Setup-0.1.0.exe).Hash`
4. 在自己電腦先驗證：
   `winget validate promo\winget\manifests\c\ChrisZhang\NoteX\0.1.0`
   `winget install --manifest promo\winget\manifests\c\ChrisZhang\NoteX\0.1.0`（要先 `winget settings --enable LocalManifestFiles`，需要系統管理員）

## 送出
1. 在 GitHub fork https://github.com/microsoft/winget-pkgs
2. 把 `manifests/c/ChrisZhang/NoteX/0.1.0/` 整個資料夾放到 fork 裡相同的路徑。
3. 開 Pull Request。機器人會自動跑檢查（會真的下載、安裝一次），通常幾天內由志工審核合併。

或者用微軟的小工具 wingetcreate 自動送：`wingetcreate submit promo\winget\manifests\c\ChrisZhang\NoteX\0.1.0`（要 GitHub token）。

## 注意
- 沒有程式碼簽章也可以上 winget，但自動檢查偶爾會因為防毒誤判卡住，要等人工確認。
- 每出一個新版本，就新增一個版本資料夾（例如 0.2.0）再送一次。
