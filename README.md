# NoteX

擬物化電子教科書閱讀器（Windows）：木書櫃、仿真捲頁翻書、劃記與打字、可收合 LaTeX 便利貼、
一鍵截圖問 AI，以及旁邊的 Python（SymPy）／LaTeX 計算紙。給讀工程的人一邊讀課本一邊算數學。

目前進度：**M3 劃記大部分完成**（書櫃、捲頁閱讀、縮放、目錄、書籤、跳頁、鋼筆、螢光筆、LaTeX 便利貼、文字方塊、一鍵截圖），下一步是插入方格紙頁與 M4 計算紙。

## 執行（開發模式）
```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.lock.txt
.venv\Scripts\python tools\make_sample_pdf.py
.venv\Scripts\python -m notex samples\engineering_math.pdf
```
命令列給的 PDF 會匯入書櫃。把 PDF／EPUB 拖到書櫃也能匯入；點書打開，→ / ← 翻頁、拖曳右下角捲頁、Esc 回書櫃。

## 測試與打包
```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\pyinstaller packaging\notex.spec --noconfirm
dist\NoteX\NoteX.exe --selftest
```

## 文件
| 檔案 | 內容 |
| --- | --- |
| docs/HANDOFF.md | 現況、下一步、指令、慣例（接手先讀） |
| docs/ROADMAP.md | 里程碑 M0–M6、39 項功能、MVP 驗收情境 |
| docs/ARCHITECTURE.md | 行程架構、模組地圖、資料表、座標慣例 |
| docs/UI_SPEC.md | 擬物化視覺、便利貼行為、快捷鍵 |
| docs/DECISIONS.md | 技術決策與踩過的坑 |
| docs/M0_REPORT.md | M0 實測數字 |
