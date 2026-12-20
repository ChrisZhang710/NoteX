"""手寫索引：每頁的鋼筆筆跡在背景認成文字（notex/inkocr.py），存在書庫，全書搜尋與「在這頁搜尋」用。

- 開書後等一下才開始（不拖慢開書）：筆跡指紋跟書庫存的不一樣的頁要重認；筆跡全擦掉的頁刪掉。
- 寫字、擦掉、搬動後那頁標成「待認」，停手 IDLE_MS 後才認（連續寫字不會一直跑）。搜尋時 flush() 立刻認。
- 一次最多認 BATCH 頁（一次 PowerShell 約 1 秒＋每頁約 0.5 秒）；認完存書庫、發 updated(頁)，搜尋結果跟著補上。
- 認的時候又改了那頁：它會再被標成待認，下一輪重認（存的指紋是送出去時的）。
- 這台電腦沒有手寫辨識（或不是 Windows）就整個不做：available 變 False。
- 是「前瞻功能」：設定 → 前瞻功能 打開才做（prefs handwriting_text，預設關）。關著時不在背景認、不搜手寫。
  打開時發 switch.changed，開著的書馬上開始在背景認（之前寫的也會認）。
  套索右鍵的「手寫轉成文字方塊」「複製手寫的文字」是按了才認，沒有背景負擔，不受這個開關影響。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal

from .. import inkocr, prefs
from ..core.annotations import AnnotationStore
from .tasks import run_in_background

ENABLED = True   # 測試裡關掉（不要在背景跑 PowerShell）；要測索引的測試自己打開並換掉辨識
PREF = "handwriting_text"


class _Switch(QObject):
    changed = Signal(bool)


switch = _Switch()


def enabled() -> bool:
    """使用者打開了「手寫轉文字」（設定 → 前瞻功能）。"""
    return ENABLED and bool(prefs.get(PREF, False))


def set_enabled(on: bool) -> None:
    prefs.set(PREF, bool(on))
    switch.changed.emit(bool(on))
OPEN_DELAY_MS = 4000
IDLE_MS = 2500
BATCH = 12


class InkIndex(QObject):
    updated = Signal(list)  # 內容變了的頁（page_key）

    def __init__(self, store: AnnotationStore, parent: QObject | None = None):
        super().__init__(parent)
        self.store = store
        self.library = store.library
        self.book_id = store.book_id
        self.cache: dict[str, tuple[str, list]] = self.library.ink_texts(self.book_id)
        self.dirty: set[str] = set()
        self.available: bool | None = None   # None：還不知道；False：這台電腦不能認手寫
        self.has_ink = bool(self.cache)
        self.task = None
        self._running: set[str] = set()
        self._scanned = False
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.run)

    # ---- 排程 -----------------------------------------------------------
    def start(self, delay: int = OPEN_DELAY_MS) -> None:
        self.timer.start(delay)

    def stop(self) -> None:
        self.timer.stop()
        if self.task is not None:
            self.task.cancel()
            self.task, self._running = None, set()

    def off(self) -> bool:
        return not enabled() or self.available is False

    def page_changed(self, page_key: str) -> None:
        if self.off():
            return
        self.dirty.add(page_key)
        if self.task is None:
            self.timer.start(IDLE_MS)

    def page_pending(self, page_key: str) -> bool:
        """這頁的手寫還沒認好（認好會發 updated）。"""
        if self.off():
            return False
        if page_key in self.dirty or page_key in self._running:
            return True
        if not self._scanned:
            strokes = [s for s in self.store.strokes(page_key) if s.tool == "pen"]
            if strokes and self.cache.get(page_key, ("",))[0] != inkocr.signature(strokes):
                self.dirty.add(page_key)
                return True
        return False

    def busy(self) -> bool:
        """還有頁沒認完（搜尋結果之後可能還會補）。"""
        return not self.off() and (bool(self.dirty) or self.task is not None or not self._scanned)

    def flush(self) -> None:
        """要搜尋了：待認的頁現在就認。"""
        if not self.off() and self.task is None:
            self.timer.stop()
            self.run()

    # ---- 認 -------------------------------------------------------------
    def _scan(self) -> None:
        """開書後第一次：找出筆跡跟存的不一樣的頁。"""
        self._scanned = True
        pages = self.store.pen_pages()
        self.has_ink = bool(pages)
        for key, strokes in pages.items():
            if self.cache.get(key, ("",))[0] != inkocr.signature(strokes):
                self.dirty.add(key)
        gone = [k for k in self.cache if k not in pages]
        for key in gone:
            self._forget(key)
        if gone:
            self.updated.emit(gone)

    def _forget(self, key: str) -> None:
        self.cache.pop(key, None)
        self.library.delete_ink_text(self.book_id, key)

    def run(self) -> None:
        if self.off() or self.task is not None:
            return
        if not self._scanned:
            self._scan()
        jobs, sigs, gone = {}, {}, []
        for key in sorted(self.dirty):
            if len(jobs) >= BATCH:
                break
            self.dirty.discard(key)
            strokes = [s for s in self.store.strokes(key) if s.tool == "pen"]
            sig = inkocr.signature(strokes)
            if not strokes:
                if key in self.cache:
                    self._forget(key)
                    gone.append(key)
            elif self.cache.get(key, ("",))[0] != sig:
                jobs[key], sigs[key] = inkocr.pen_points(strokes), sig
        if gone:
            self.updated.emit(gone)
        if not jobs:
            if self.dirty:
                self.timer.start(0)
            return
        self.has_ink = True
        self._running = set(jobs)
        self.task = task = run_in_background(_recognize, jobs)
        task.finished.connect(lambda res, t=task: self._done(t, res, sigs))
        task.failed.connect(lambda msg, t=task: self._failed(t, msg))

    def _done(self, task, result, sigs: dict[str, str]) -> None:
        if task is not self.task:
            return
        self.task, self._running = None, set()
        if result is None:  # 沒有手寫辨識器
            self.available = False
            self.dirty.clear()
            self.updated.emit([])
            return
        self.available = True
        for key, words in result.items():
            self.cache[key] = (sigs[key], words)
            self.library.set_ink_text(self.book_id, key, sigs[key], words)
        self.updated.emit(list(result))
        if self.dirty:
            self.timer.start(200)

    def _failed(self, task, msg: str) -> None:
        if task is not self.task:
            return
        self.task, self._running = None, set()
        self.available = False  # PowerShell 叫不起來、逾時：這次開書就不再試
        self.dirty.clear()
        self.updated.emit([])

    # ---- 查 -------------------------------------------------------------
    def words(self, page_key: str) -> list:
        return self.cache.get(page_key, ("", []))[1]

    def find(self, page_key: str, query: str) -> list[tuple[list[float], str]]:
        return inkocr.find(self.words(page_key), query)

    def keys(self) -> list[str]:
        return [k for k, (_, words) in self.cache.items() if words]


def _recognize(jobs: dict) -> dict | None:
    """背景執行緒：沒有手寫辨識器時回 None。"""
    if not inkocr.recognizers():
        return None
    return inkocr.recognize(jobs)
