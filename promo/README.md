# NoteX 推廣：清單與素材

這個資料夾放推廣用的東西。不會打包進 NoteX，網站也不會用到。

| 檔案 | 用途 |
|---|---|
| `posts.md` | 各平台發文草稿（Dcard、PTT、FB 社團、Threads、Reddit、Show HN、Product Hunt、AlternativeTo），直接複製改一改就能發 |
| `media/demo_hw_<語言>.gif／.webp` | 示範：手寫 x²−5x+6=0 → 按「解」→ x = 2, 3（直式，適合手機與 Threads） |
| `media/demo_translate_<語言>.gif／.webp` | 示範：拖過一段英文 → 跳出中文翻譯 |
| `store.md` | 上架 Microsoft Store 的步驟、商店文案（中英）、受限功能的理由 |
| `winget/` | winget 套件設定檔（換成 GitHub Releases 網址後才能送） |
| `../site/notex-og.png` | 連結預覽圖（貼網址到 FB、LINE、Discord、Threads 時出現的那張卡片） |

GIF 給 Dcard、PTT（先傳到圖床，例如 imgur）、Discord；WebP 比較小，給 X、網頁。
重錄：`.venv\Scripts\python tools\demo_clips.py`（約 3 分鐘，翻譯那段會真的連 Google 翻譯）。

---

## 發文前：要用你的帳號才能做的事

依重要程度排：

### 1. 上傳連結預覽圖（5 分鐘，最重要）
- [ ] 把 `site/notex-og.png` 和新的 `site/notex.html` 一起上傳到 chriszhang.net 的 GitHub Pages repo 根目錄，跟現在的 notex.html 放一起。
- [ ] 上傳後打開 https://chriszhang.net/notex-og.png ，確認看得到圖。
- [ ] 到 Facebook 分享偵錯工具 https://developers.facebook.com/tools/debug/ 貼上 https://chriszhang.net/notex ，按「再次抓取」。FB 會快取舊的預覽，要按這個才會更新。LINE 和 Discord 也會快取，通常幾小時到一天才會更新。

### 2. 下載換到 GitHub Releases（30 分鐘，強烈建議）
Google 雲端硬碟的檔案一天被下載太多次，會被暫時鎖住，顯示「目前無法檢視或下載這個檔案」。偏偏就會發生在貼文紅起來那天。
- [ ] 在 GitHub 開一個 public repo，例如 `IAmPiHi/NoteX-releases`。只放安裝檔就好，不用放程式碼。
- [ ] Releases → Draft a new release → Tag 填 `v0.1.0` → 把 `dist\NoteX-Setup-0.1.0.exe` 拖進去 → Publish。
- [ ] 複製檔案的下載網址，格式是 `https://github.com/<帳號>/<repo>/releases/download/v0.1.0/NoteX-Setup-0.1.0.exe`。
- [ ] 改 `tools/build_site.py` 開頭的 `DOWNLOAD`，跑 `.venv\Scripts\python tools\build_site.py`，再重新上傳 notex.html。
- [ ] 以後想做「永遠指向最新版」：網址改成 `https://github.com/<帳號>/<repo>/releases/latest/download/NoteX-Setup.exe`，每次上傳的檔名都取 `NoteX-Setup.exe`。

### 3. 網站統計（10 分鐘）
- [ ] 到 https://www.goatcounter.com 註冊，免費、不用 cookie 同意視窗。代號取 `notex` 或 `chriszhang`。
- [ ] 把代號填進 `tools/build_site.py` 開頭的 `GOATCOUNTER = ""`，重新產生、上傳。
- [ ] 之後下載按鈕的點擊會記成事件「download」，看得到「多少人來、多少人按下載」。
- [ ] 每個地方發文都用不同的網址尾巴，GoatCounter 就分得出哪裡帶來的人最多：
  - Dcard：`https://chriszhang.net/notex?ref=dcard`
  - PTT：`?ref=ptt`、FB：`?ref=fb`、Threads：`?ref=threads`、Reddit：`?ref=reddit`、HN：`?ref=hn`

### 4. 回饋管道（10 分鐘）
- [ ] 開一個 Google 表單（問題回報／功能建議），或開一個 Discord 伺服器或 LINE 社群。
- [ ] 連結給我，我幫你放進網頁和 NoteX 的設定頁。

### 5. 拿掉「Windows 已保護您的電腦」（之後做）
沒有簽章的安裝檔一定會跳這個警告，很多人會在這裡放棄。兩條路：
- **Microsoft Store**：商店會替你簽章，個人開發者帳號免費。MSIX 已經做好（`dist\NoteX-0.1.0.msix`），上架步驟見 `store.md`。
- **程式碼簽章**：例如 Azure Trusted Signing（月費制）。價格和申請資格會變，申請前到官網確認。

### 6. winget（Releases 弄好之後）
- [ ] 見 `winget/README.md`。

---

## 時機
- **現在到 1 月上旬**：各校期末考前，正在 K 課本、算題目，是最好的時機。
- **2 月開學**：第二波，主打「新學期新課本」。
- **4 月期中**：第三波。
- 發文時間：Dcard／PTT 晚上 9–12 點人最多；Reddit 美東早上（台灣晚上 9–11 點）；Show HN 美東週二到週四早上。

## 發文原則
- **說清楚你是作者。** 大部分看板規定要寫，而且大家對「學生自己做的」比較友善。
- **一次一個重點，GIF 放最前面。** 看三秒沒懂就滑走了。
- **前幾小時盡量回每一則留言。** 互動多，平台就會推給更多人看。
- **先看板規。** PTT 很多板禁止廣告，要用心得分享的形式、標題加 [分享]；被刪文就換板，不要一直重發。
- **不要自己開分身按讚、留好評。** 被抓到會整個品牌被罵，也違反平台規定。
- **手寫辨識模型不能商用。** 模型是用 Google MathWriting 資料集訓練的，不允許商業使用。所以現在免費發佈沒問題，以後要收費或加付費功能前，要換回可以商用的模型。
