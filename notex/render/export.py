"""匯出「原書＋劃記」成一個 PDF。這個檔案不能 import Qt，也不碰書庫。

在自己的子行程跑（ui/export.py 開的），不借用渲染行程：大書存檔要好幾秒，會擋住翻頁。

輸入 job（全部是可以 pickle 的基本型別；座標是 PDF point，頁面左上為原點）：
    {"src": 原檔路徑, "dest": 輸出路徑, "pages": [page, …]}   pages 是閱讀順序
    page = {"source": 原檔第幾頁 或 None（方格紙）, "size": (寬, 高), "label": 印刷頁碼或 "", "extend": (右, 下) 頁邊延伸,
            "strokes": [{"tool", "color", "width", "points"}], "notes": [{"x", "y", "body", "color"}],
            "images": [{"rect": (x0,y0,x1,y1), "png": bytes}]}          images = 排好版的文字方塊
    {"grid": {"step", "paper", "minor", "major"}}                        方格紙的樣式（和畫面上一致）

筆跡、螢光筆、便利貼寫成標準 PDF 註解（別的閱讀器可以選取、刪除）；文字方塊含 LaTeX，直接印成圖。
"""

from __future__ import annotations

import os
import traceback
from contextlib import contextmanager

from ..i18n import tr


def _rgb(color: str) -> tuple[float, float, float]:
    return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def _draw_grid(page, grid: dict) -> None:
    """與 ui/ink.paint_grid_paper 同樣的方格紙，用向量線畫。"""
    w, h = page.rect.width, page.rect.height
    page.draw_rect(page.rect, color=None, fill=_rgb(grid["paper"]))
    for every, color, width in ((False, grid["minor"], 0.25), (True, grid["major"], 0.5)):
        shape = page.new_shape()
        for length, across, vertical in ((w, h, True), (h, w, False)):
            for i in range(int(length / grid["step"]) + 1):
                if (i % 5 == 0) == every:
                    t = i * grid["step"]
                    shape.draw_line((t, 0) if vertical else (0, t), (t, across) if vertical else (across, t))
        shape.finish(color=_rgb(color), width=width)
        shape.commit()


@contextmanager
def _upright(page):
    """畫進頁面內容時暫時轉正，給出「看到的座標 → 頁面座標」的矩陣。

    PyMuPDF 的 insert_image 與 draw_* 在「旋轉過、而且裁切過」的頁面會落在錯的位置；轉正時才正確。註解沒有這個問題。
    """
    back, rotation = page.derotation_matrix, page.rotation
    page.set_rotation(0)
    try:
        yield back
    finally:
        page.set_rotation(rotation)


def _extend(doc, page, right: float, bottom: float, grid: dict):
    """把頁面往「看到的」右側、下方加大，空出來的地方畫方格紙。回傳重新載入的頁面。"""
    import pymupdf

    w, h = page.rect.width, page.rect.height
    media, crop = page.mediabox, page.cropbox
    # PyMuPDF 的 cropbox 是由上往下量，換回 PDF 原本由下往上的座標
    x0, x1, y0, y1 = crop.x0, crop.x1, media.y1 - crop.y1, media.y1 - crop.y0
    # 頁面有旋轉時，看到的右邊其實是另一邊
    if page.rotation == 0:
        x1, y0 = x1 + right, y0 - bottom
    elif page.rotation == 90:
        y1, x1 = y1 + right, x1 + bottom
    elif page.rotation == 180:
        x0, y1 = x0 - right, y1 + bottom
    else:
        y0, x0 = y0 - right, x0 - bottom
    page.set_mediabox(pymupdf.Rect(x0, y0, x1, y1))
    page = doc.reload_page(page)
    full_w, full_h = page.rect.width, page.rect.height
    areas = [a for a in (pymupdf.Rect(w, 0, full_w, full_h), pymupdf.Rect(0, h, w, full_h)) if a.width > 0 and a.height > 0]
    with _upright(page) as back:
        for a in areas:
            page.draw_rect(a * back, color=None, fill=_rgb(grid["paper"]))
        for major, color, width in ((False, grid["minor"], 0.25), (True, grid["major"], 0.5)):
            shape = page.new_shape()
            for a in areas:
                for i in range(int(max(full_w, full_h) / grid["step"]) + 1):
                    t = i * grid["step"]
                    if (i % 5 == 0) != major:
                        continue
                    if a.x0 <= t <= a.x1:
                        shape.draw_line(pymupdf.Point(t, a.y0) * back, pymupdf.Point(t, a.y1) * back)
                    if a.y0 <= t <= a.y1:
                        shape.draw_line(pymupdf.Point(a.x0, t) * back, pymupdf.Point(a.x1, t) * back)
            shape.finish(color=_rgb(color), width=width)
            shape.commit()
    return page


def _annotate(page, data: dict) -> None:
    import pymupdf

    back = page.derotation_matrix  # 註解的座標是「旋轉前」的頁面，我們存的是看到的樣子
    for s in sorted(data["strokes"], key=lambda s: s["tool"] != "highlighter"):  # 螢光筆在底下
        pts = [pymupdf.Point(p) * back for p in s["points"]]
        if len(pts) == 1:  # 點一下：註解至少要兩個點
            pts.append(pts[0] + (0.1, 0.1))
        annot = page.add_ink_annot([[tuple(p) for p in pts]])
        annot.set_border(width=s["width"])
        annot.set_colors(stroke=_rgb(s["color"]))
        if s["tool"] == "highlighter":
            annot.update(blend_mode="Multiply")
        else:
            annot.update()
    rotation = page.rotation
    with _upright(page) as back:
        for im in data["images"]:
            page.insert_image(pymupdf.Rect(im["rect"]) * back, stream=im["png"], rotate=rotation, keep_proportion=False)
    for n in data["notes"]:
        annot = page.add_text_annot(pymupdf.Point(n["x"], n["y"]) * back, n["body"], icon="Note")
        annot.set_colors(stroke=_rgb(n["color"]))
        annot.update()


def export_pdf(job: dict, progress=lambda done, total: None) -> None:
    import pymupdf

    doc = pymupdf.open(job["src"])
    if not doc.is_pdf:  # EPUB：先排版成 PDF，目錄另外補回去
        toc = doc.get_toc()
        doc = pymupdf.open("pdf", doc.convert_to_pdf())
        doc.set_toc(toc)
    if doc.needs_pass:
        raise ValueError(tr("這個 PDF 有密碼保護，無法匯出"))
    pages = job["pages"]
    for i, data in enumerate(pages):
        if data["source"] is None:
            w, h = data["size"]
            page = doc.new_page(pno=i if i < doc.page_count else -1, width=w, height=h)
            _draw_grid(page, job["grid"])
        else:
            page = doc[i]  # 前面的方格紙都插好了，所以原書頁剛好在第 i 頁
            if any(data["extend"]):
                page = _extend(doc, page, *data["extend"], job["grid"])
        if data["strokes"] or data["notes"] or data["images"]:
            _annotate(page, data)
        if i % 20 == 0:
            progress(i, len(pages))
    if any(d["source"] is None for d in pages) and any(d["label"] for d in pages):
        # 插了頁，原本的印刷頁碼規則會整個往後錯位：改成每頁各寫一條
        doc.set_page_labels([{"startpage": i, "prefix": d["label"], "style": "", "firstpagenum": 1}
                             for i, d in enumerate(pages)])
    tmp = job["dest"] + ".part"
    try:
        doc.save(tmp, garbage=1, deflate=True)
        doc.close()
        os.replace(tmp, job["dest"])  # 寫完才換上去，失敗不會留下半個檔案或毀掉舊檔
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def export_main(job: dict, out_q) -> None:
    """子行程進入點。out_q 收到 ("progress", i, n)，最後是 ("done", "") 或 ("error", 訊息)。"""
    try:
        export_pdf(job, lambda i, n: out_q.put(("progress", i, n)))
        out_q.put(("done", ""))
    except PermissionError:
        out_q.put(("error", tr("目的檔案正被其他程式開啟，或沒有寫入權限")))
    except Exception as exc:  # noqa: BLE001 - 訊息要送回主行程顯示
        traceback.print_exc()
        out_q.put(("error", str(exc).splitlines()[0] if str(exc) else type(exc).__name__))
