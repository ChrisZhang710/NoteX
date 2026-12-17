"""PDF 渲染：獨立行程 worker.py 負責打開 PDF 與畫頁面，client.py 在主行程排程與收結果。

為什麼要獨立行程：PyMuPDF 不保證多執行緒安全，而且渲染時會佔住 GIL；
放在主行程會讓翻頁動畫與筆跡卡頓。M0 實測數字見 docs/M0_REPORT.md。
"""
