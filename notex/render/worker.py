"""渲染行程（multiprocessing 子行程）。這個檔案不能 import Qt。

協定：主行程把 dict 放進 req_q，worker 把回覆 dict 放進 resp_q。每個請求都有 "id"。

請求：
    {"op": "open",    "id", "doc", "path"}                → 回 {"ok", "info": {...}}
    {"op": "close",   "id", "doc"}
    {"op": "render",  "id", "doc", "page", "scale", "clip": [x0,y0,x1,y1] | None, "priority": int}
                                                          → 回 {"ok", "shm", "w", "h", "stride", "ms"}
    {"op": "search",  "id", "doc", "page", "text"}        → 回 {"ok", "result": {"rects": [[x0,y0,x1,y1], …], "snippet"}}
    {"op": "links",   "id", "doc", "page"}                → 回 {"ok", "result": [{"rect", "page" 或 None, "y", "uri"}, …]}
    {"op": "words",   "id", "doc", "page"}                → 回 {"ok", "result": [[x0,y0,x1,y1, 字, block, line, word], …]}
                                                            （閱讀順序；座標轉成看到的頁面，旋轉過的頁也對）
    {"op": "cancel",  "ids": [...]}                       取消還沒開始的 render（不回覆）
    {"op": "release", "shm": name}                        主行程複製完畫素後歸還共享記憶體（不回覆）
    {"op": "quit"}

info 內容：page_count、sizes（每頁 [寬, 高]，單位 PDF point = 1/72 英吋）、labels（每頁印刷頁碼）、toc、
        metadata（title、author，可能是空字串）。EPUB 也能開（MuPDF 會先排版成頁面）。

排程：每次處理前把佇列裡的請求一次收進來，控制類請求立刻處理，
render 依 priority（小的先）再依新舊（新的先）挑一個做。所以翻頁時「目前這頁」給 priority 0，
預先渲染的前後頁給較大的數字，使用者快速翻頁時舊的預渲染會被新的請求插隊或取消。

共享記憶體：Windows 上最後一個 handle 關掉時記憶體就消失，所以 worker 會一直握著，
直到主行程送 "release"。主行程那邊每收到一張就複製並立刻 release。
"""

from __future__ import annotations

import queue
import time
import traceback
from multiprocessing import shared_memory

from ..i18n import tr


def _doc_info(doc) -> dict:
    sizes, labels = [], []
    for page in doc:
        r = page.rect
        sizes.append([r.width, r.height])
        labels.append(page.get_label() or str(page.number + 1))
    meta = doc.metadata or {}
    return {"page_count": doc.page_count, "sizes": sizes, "labels": labels, "toc": doc.get_toc(simple=True),
            "metadata": {"title": (meta.get("title") or "").strip(), "author": (meta.get("author") or "").strip()}}


def _snippet(page_text: str, query: str, before: int = 14, after: int = 40) -> str:
    """搜尋結果的前後文（第一個符合的地方）。找不到時（例如跨行斷字）給頁面開頭。"""
    text, query = " ".join(page_text.split()), " ".join(query.split())
    i = text.lower().find(query.lower())
    start = max(0, i - before)
    end = max(i, 0) + len(query) + after
    return ("…" if start > 0 else "") + text[start:end] + ("…" if end < len(text) else "")


def _links(doc, page) -> list[dict]:
    """頁面上的連結：書內的給目標頁序與高度，外部的給網址；其他種類（開檔案、執行程式）一律不要。"""
    out = []
    for link in page.get_links():
        rect, target = list(link["from"]), link.get("page", -1)
        if isinstance(target, int) and 0 <= target < doc.page_count and not link.get("file"):
            to = link.get("to")
            out.append({"rect": rect, "page": target, "y": float(getattr(to, "y", 0.0) or 0.0), "uri": ""})
        elif link.get("uri"):
            out.append({"rect": rect, "page": None, "y": 0.0, "uri": link["uri"]})
    return out


def worker_main(req_q, resp_q) -> None:
    import pymupdf

    docs: dict[int, object] = {}
    live: dict[str, shared_memory.SharedMemory] = {}
    pending: list[dict] = []
    cancelled: set[int] = set()
    seq = 0

    def handle_control(req: dict) -> bool:
        """處理非 render 請求；回傳 False 代表要結束。"""
        nonlocal seq
        op = req["op"]
        if op == "quit":
            return False
        if op == "release":
            shm = live.pop(req["shm"], None)
            if shm is not None:
                shm.close()
        elif op == "cancel":
            cancelled.update(req["ids"])
        elif op == "render":
            seq += 1
            req["_seq"] = seq
            pending.append(req)
        else:
            try:
                if op == "open":
                    doc = pymupdf.open(req["path"])
                    docs[req["doc"]] = doc
                    resp_q.put({"id": req["id"], "ok": True, "info": _doc_info(doc)})
                elif op == "close":
                    doc = docs.pop(req["doc"], None)
                    if doc is not None:
                        doc.close()
                    resp_q.put({"id": req["id"], "ok": True})
                elif op == "search":
                    page = docs[req["doc"]][req["page"]]  # 要留著參考：textpage 只握弱參考
                    tp = page.get_textpage()
                    rects = [list(r) for r in page.search_for(req["text"], textpage=tp)]
                    snippet = _snippet(tp.extractText(), req["text"]) if rects else ""
                    resp_q.put({"id": req["id"], "ok": True, "result": {"rects": rects, "snippet": snippet}})
                elif op == "words":
                    page = docs[req["doc"]][req["page"]]
                    m = page.rotation_matrix
                    out = []
                    for w in page.get_text("words", sort=True):
                        r = pymupdf.Rect(w[:4]) * m
                        out.append([r.x0, r.y0, r.x1, r.y1, w[4], int(w[5]), int(w[6]), int(w[7])])
                    resp_q.put({"id": req["id"], "ok": True, "result": out})
                elif op == "links":
                    doc = docs[req["doc"]]
                    resp_q.put({"id": req["id"], "ok": True, "result": _links(doc, doc[req["page"]])})
                else:
                    resp_q.put({"id": req["id"], "ok": False, "error": tr("未知的操作 {op}", op=op)})
            except Exception as exc:
                resp_q.put({"id": req.get("id"), "ok": False, "error": f"{exc}\n{traceback.format_exc()}"})
        return True

    def do_render(req: dict) -> None:
        t0 = time.perf_counter()
        page = docs[req["doc"]][req["page"]]
        scale = float(req["scale"])
        clip = pymupdf.Rect(req["clip"]) if req.get("clip") else None
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
        data = pix.samples_mv
        shm = shared_memory.SharedMemory(create=True, size=max(1, len(data)))
        shm.buf[: len(data)] = data
        live[shm.name] = shm
        resp_q.put({"id": req["id"], "ok": True, "shm": shm.name, "w": pix.width, "h": pix.height,
                    "stride": pix.stride, "ms": (time.perf_counter() - t0) * 1000})

    running = True
    while running:
        # 沒有待辦的 render 時才阻塞等待
        try:
            first = req_q.get() if not pending else req_q.get_nowait()
        except queue.Empty:
            first = None
        batch = [first] if first is not None else []
        while True:
            try:
                batch.append(req_q.get_nowait())
            except queue.Empty:
                break
        for req in batch:
            if not handle_control(req):
                running = False
                break
        if not running:
            break
        pending[:] = [r for r in pending if r["id"] not in cancelled]
        cancelled.clear()
        if not pending:
            continue
        pending.sort(key=lambda r: (r.get("priority", 0), -r["_seq"]))
        req = pending.pop(0)
        try:
            do_render(req)
        except Exception as exc:
            resp_q.put({"id": req["id"], "ok": False, "error": f"{exc}\n{traceback.format_exc()}"})

    for shm in live.values():
        shm.close()
    for doc in docs.values():
        doc.close()
