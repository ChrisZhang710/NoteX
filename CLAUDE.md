# NoteX：給 Claude 的工作指引

開始任何工作前先讀 `docs/HANDOFF.md`（現況、下一步、指令），需要細節再讀 docs/ 其他檔案。

- 使用者用繁體中文溝通；回覆、註解、文件、介面文字都用繁體中文，程式碼識別字用英文。
- Python 一律用 `.venv\Scripts\python`（3.12）。Git Bash 裡加 `PYTHONIOENCODING=utf-8`。
- 改完程式跑 `.venv\Scripts\python -m pytest -q`；動到捲頁或打包時另外跑 spikes/curl_benchmark.py 或 `dist\NoteX\NoteX.exe --selftest`。
- 主行程不能直接用 PyMuPDF 渲染；PDF 操作經 `notex/render/`。理由與其他陷阱見 docs/DECISIONS.md。
- 完成一個里程碑時，更新 docs/ROADMAP.md 勾選與 docs/HANDOFF.md 的「現況／下一步」。
- 工前報告：https://claude.ai/artifact/RXSyT3G8eNZDv747KjqWAQ（規劃依據；repo 內 docs 為準）
