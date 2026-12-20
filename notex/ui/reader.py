"""閱讀器畫面（M2 閱讀、M3 劃記、M4 計算紙）。

結構：
    ReaderWindow
      ├─ MetalBar：‹書櫃｜書名｜目錄、書籤、頁碼（點了跳頁）
      ├─ 中間：左側皮革抽屜（目錄／書籤／筆記／搜尋，見 ui/drawer.py）＋ 鉛筆盒（PencilCase）＋ 檢視區（QStackedWidget）
      │     ├─ PageCurlWidget：「適合頁面」大小，拖書角捲頁、點左右邊緣翻頁、滾輪翻頁
      │     │   （劃記先合成進頁面圖再交給它，見 Annotator.composite）
      │     └─ QScrollArea → PageCanvas：放大檢視與書寫，可平移；劃記即時畫在這裡
      │     （檢視區和停靠的參考小窗上下分割：self.vsplit；參考小窗見 ui/ref_window.py）
      │     右側：計算紙 MathPanel（QSplitter 拖寬度，Ctrl+M 開關；寬度與開關記在書庫設定）
      └─ BottomBar：頁面滑桿、縮放按鈕

兩種檢視的切換規則：縮放 ≤ 適合頁面且工具是手形 → 捲頁檢視；放大或選了其他工具 → PageCanvas。
顯示卡不支援捲頁（glFailed）時一律用 PageCanvas。劃記的互動邏輯在 ui/annotate.py（Annotator）。

渲染（全部經 RenderClient，主執行緒不碰 PyMuPDF）：
- 「適合頁面」解析度的整頁圖：目前頁前後各 PREFETCH 頁，快取 FIT_CACHE 頁。捲頁檢視與放大時的底圖都用它。
- 放大時另外渲染目前頁的高解析度圖（zoom × 螢幕倍率）；整頁超過 HIRES_MAX_PIXELS 時只渲染看得到的範圍（clip）。

頁面：self.pages 是閱讀順序（Library.pages()：原書頁＋插入的方格紙頁），self.page 是它的索引。
原書頁才經渲染行程；方格紙頁在主行程用 QPainter 畫（ink.paint_grid_paper）。劃記、書籤都用 page_key。

縮放的單位：self.zoom = 每個 PDF point 對應幾個邏輯像素。書庫裡存的是相對「適合寬度」的倍數（換視窗大小也合理）。
"""

from __future__ import annotations

import json
import math

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QGuiApplication, QIcon, QImage, QImageReader, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QScrollArea, QSlider,
                               QSplitter, QStackedWidget, QVBoxLayout, QWidget)
from shiboken6 import isValid

from .. import APP_NAME, inkocr
from ..i18n import tr
from ..core.annotations import AddItems, Note
from ..core.library import Book, Library, LibraryError, PageEntry
from ..core.pagenum import PageNumbers
from ..core.snips import SnipStore
from ..mathx.worker import KernelWorker
from ..render.client import RenderClient
from . import ink, ink_index, skin, style, tint
from .ai_panel import AiPanel, image_png
from .ai_settings import AiSettingsDialog
from .annotate import Annotator
from .lasso import MIME as LASSO_MIME
from .book_search import BookSearch
from .chrome import MetalBar, MetalButton, show_toast
from .drawer import NOTES, SNIPS, Drawer
from .find_bar import PageFinder
from .formula_dialog import FormulaDialog
from .hw_panel import HandwritingPanel
from .links import LinkLayer
from .math_panel import MathPanel
from .page_curl import PageCurlWidget
from .pencil_case import PencilCase
from .ref_window import RENDER_SCALE, RefWindow
from .settings import open_settings
from .tasks import run_in_background
from .text_select import TextSelection
from .translate_popup import TranslatePopup
from .snip import SnipOverlay, add_caption

PREFETCH = 2
FIT_CACHE = 9
PAGE_MARGIN = 24               # 頁面四周留白（與 PageCurlWidget 一致）
HIRES_MAX_PIXELS = 24_000_000  # 放大時整頁渲染的上限（約 4000×6000），超過改用 clip
ZOOM_MIN, ZOOM_MAX = 0.25, 8.0  # 相對「適合寬度」
ZOOM_STEP = 1.25
SNIP_MAX_PIXELS = 16_000_000
OCR_MAX_SCALE = 6.0      # 框選辨識：渲染倍率上限
OCR_MAX_SIDE = 4000      # 框選辨識：圖的長邊上限（像素；Windows 文字辨識本身上限 10000）
OCR_GROW = 2.0           # 框選辨識：框往外多渲染幾 point（框太緊會切掉字的下半）
OCR_MARGIN = 32          # 框選辨識：圖的四周補幾像素白邊
TURN_SPEEDS = {"慢": 0.8, "標準": 0.45, "快": 0.25, "不要動畫": 0.0}  # 秒
TOOL_CURSORS = {"hand": Qt.CursorShape.OpenHandCursor, "pen": Qt.CursorShape.CrossCursor,
                "highlighter": Qt.CursorShape.CrossCursor, "eraser": Qt.CursorShape.BlankCursor,
                "shape": Qt.CursorShape.CrossCursor, "lasso": Qt.CursorShape.CrossCursor,
                "text": Qt.CursorShape.IBeamCursor, "sticky": Qt.CursorShape.PointingHandCursor,
                "select": Qt.CursorShape.IBeamCursor}


LAYER_MARGIN = (0.15, 0.6)      # 快取圖層比看得到的範圍左右各多 15%、上下各多 60%（捲動多半是上下）
LAYER_MAX_PX = 8_000_000        # 快取圖層最多幾個實體像素（約 32 MB）
LAYER_MAX_PATCHES = 24          # 劃記變了：超過這麼多塊就合成一塊重畫


def _align(rect: QRectF, dpr: float) -> QRectF:
    """往外擴到實體像素的邊上：快取圖貼上去、舊圖挪過去才不會被重新取樣而變糊。"""
    x0, y0 = math.floor(rect.left() * dpr + 1e-6) / dpr, math.floor(rect.top() * dpr + 1e-6) / dpr
    x1, y1 = math.ceil(rect.right() * dpr - 1e-6) / dpr, math.ceil(rect.bottom() * dpr - 1e-6) / dpr
    return QRectF(x0, y0, x1 - x0, y1 - y0)


class _Layer:
    """PageCanvas 的快取圖層：region（畫布座標，對齊實體像素）那塊的圖，以及畫進去時的劃記狀態。"""

    def __init__(self, content: tuple, region: QRectF, dpr: float):
        self.content, self.dpr = content, dpr
        self.token: tuple | None = None
        self.boxes: dict[str, tuple[tuple, QRectF]] = {}
        self.resize(region)

    def resize(self, region: QRectF) -> None:
        self.region = region
        self.image = QImage(max(1, round(region.width() * self.dpr)), max(1, round(region.height() * self.dpr)),
                            QImage.Format.Format_ARGB32_Premultiplied)
        self.image.setDevicePixelRatio(self.dpr)
        self.image.fill(Qt.GlobalColor.transparent)

    def pos(self) -> QPointF:
        return self.region.topLeft()


class PageCanvas(QWidget):
    """放大檢視：畫一頁（先畫放大的底圖，高解析度圖到了再蓋上去）。大小 = 頁面 × 縮放 + 留白。"""

    def __init__(self, reader: "ReaderWindow"):
        super().__init__()
        self.reader = reader
        self.setMouseTracking(True)
        self._pan: tuple[QPointF, int, int] | None = None
        self.use_layer = True       # 關掉＝每次都直接畫（測試拿來比對兩種畫法一模一樣）
        self._layer_cache: _Layer | None = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def page_rect(self) -> QRectF:
        w, h = self.reader.page_size_pt()
        z = self.reader.zoom
        pw, ph = w * z, h * z
        x = max(PAGE_MARGIN, (self.width() - pw) / 2)
        y = max(PAGE_MARGIN, (self.height() - ph) / 2)
        return QRectF(x, y, pw, ph)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.page_rect()
        self._paint_desk(p, ev.rect(), r)
        reader = self.reader
        annot = reader.annot
        layer = self._layer_image(r) if self.use_layer else None
        if layer is not None:
            p.drawImage(layer[0], layer[1])
        else:
            self._paint_page(p, r, QRectF(ev.rect()))
            if annot is not None:
                annot.paint_layer_ink(p, r.topLeft(), reader.zoom)
        if annot is not None:
            annot.paint_live_ink(p, r.topLeft(), reader.zoom)
        tint.paint(p, r.intersected(QRectF(ev.rect())), reader.page_tint)
        if annot is not None:
            annot.paint_canvas_overlay(p, r.topLeft(), reader.zoom)
        if reader.is_bookmarked():
            paint_ribbon(p, QRectF(r.right() - 56, r.top() - 4, 24, 70))

    def _layer_image(self, r: QRectF) -> tuple[QPointF, QImage] | None:
        """看得到的那塊頁面（紙＋頁面圖＋已存的劃記）畫成一張圖留著（D34、D35）。

        以前每一格都把整頁筆跡重畫一遍，時間和筆數成正比（1500 筆約 200 ms）。現在每格只貼這張圖，再疊正在畫的那一筆；
        劃記變了（寫完一筆、擦掉、套索搬走、還原）只重畫變了的那幾小塊，而且只畫碰得到那塊的筆跡；
        圖比看得到的範圍多畫一段（LAYER_MARGIN），捲出去時把舊圖挪過來，只補新露出來的那條。
        content 要包含所有劃記以外會改變這張圖的東西，漏了就會看到舊的（test_layer_matches_direct_paint）。
        """
        reader = self.reader
        sa = reader.scroll
        dpr = self.devicePixelRatioF()
        vw, vh = sa.viewport().width(), sa.viewport().height()
        view = QRectF(sa.horizontalScrollBar().value(), sa.verticalScrollBar().value(), vw, vh).intersected(r)
        if view.isEmpty():
            return None
        base = reader.fit_images.get(reader.page)
        hi = reader.hires
        annot = reader.annot
        content = (reader.page_key() if reader.pages else None, reader.zoom, dpr, reader.page_tint == "night",
                   style.typing_generation[0],
                   r.getRect(), reader.is_grid(),
                   (base[0].cacheKey(), base[1]) if base is not None else None,
                   (hi["image"].cacheKey(), hi["clip"]) if hi and hi["page"] == reader.page and hi.get("image")
                   else None)
        token, strokes, notes = annot.layer_ink() if annot is not None else (None, [], [])
        L = self._layer_cache
        if L is not None and L.content == content:
            if not L.region.contains(view):
                self._shift_layer(L, self._layer_region(view, r, dpr, vw, vh), r)
            if L.token != token:
                boxes = annot.ink_boxes(strokes, notes, reader.zoom) if annot is not None else {}
                dirty = [box for key in L.boxes.keys() | boxes.keys()
                         if (L.boxes.get(key) or (None,))[0] != (boxes.get(key) or (None,))[0]
                         for box in (L.boxes.get(key, (None, None))[1], boxes.get(key, (None, None))[1])
                         if box is not None]
                L.token, L.boxes = token, boxes
                self._repaint_dirty(L, dirty, r)
            return L.pos(), L.image
        L = _Layer(content, self._layer_region(view, r, dpr, vw, vh), dpr)
        L.token = token
        L.boxes = annot.ink_boxes(strokes, notes, reader.zoom) if annot is not None else {}
        self._repaint(L, L.region, r)
        self._layer_cache = L
        return L.pos(), L.image

    @staticmethod
    def _layer_region(view: QRectF, r: QRectF, dpr: float, vw: int, vh: int) -> QRectF:
        """要畫進快取圖的範圍：看得到的再多一段，總像素不超過 LAYER_MAX_PX，邊對齊實體像素。"""
        mx, my = vw * LAYER_MARGIN[0], vh * LAYER_MARGIN[1]
        while mx + my > 0 and (vw + 2 * mx) * (vh + 2 * my) * dpr * dpr > LAYER_MAX_PX:
            mx, my = mx * 0.7, my * 0.7
        return _align(view.adjusted(-mx, -my, mx, my).intersected(r), dpr)

    def _shift_layer(self, L: "_Layer", region: QRectF, r: QRectF) -> None:
        """捲出快取範圍：舊圖裡還用得到的部分挪到新圖，只補新露出來的那幾條。"""
        old_image, old_region = L.image, L.region
        L.resize(region)
        keep = region.intersected(old_region)
        if keep.isEmpty():
            self._repaint(L, region, r)
            return
        lp = QPainter(L.image)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        lp.drawImage(old_region.topLeft() - region.topLeft(), old_image)   # 兩張圖都對齊實體像素：原樣搬過去
        lp.end()
        top, bottom = keep.top() - region.top(), region.bottom() - keep.bottom()
        strips = [QRectF(region.left(), region.top(), region.width(), top),
                  QRectF(region.left(), keep.bottom(), region.width(), bottom),
                  QRectF(region.left(), keep.top(), keep.left() - region.left(), keep.height()),
                  QRectF(keep.right(), keep.top(), region.right() - keep.right(), keep.height())]
        for s in strips:
            if s.width() > 0 and s.height() > 0:
                self._repaint(L, s, r)

    def _repaint_dirty(self, L: "_Layer", dirty: list[QRectF], r: QRectF) -> None:
        """劃記變了：dirty 是變了的那些東西前後的範圍（point），換成畫布座標後重畫。

        每一塊都要把碰得到它的筆跡重畫一次，所以塊數多（套索一次搬幾十筆）時改成重畫把它們全包起來的那一塊。
        """
        if not dirty:
            return
        z, o = self.reader.zoom, r.topLeft()
        areas = [QRectF(o.x() + b.left() * z, o.y() + b.top() * z, b.width() * z, b.height() * z).intersected(L.region)
                 for b in dirty]
        areas = [a for a in areas if not a.isEmpty()]
        if len(areas) > LAYER_MAX_PATCHES:
            union = QRectF(areas[0])
            for a in areas[1:]:
                union = union.united(a)
            areas = [union]
        for a in areas:
            self._repaint(L, a, r)

    def _repaint(self, L: "_Layer", area: QRectF, r: QRectF) -> None:
        """把快取圖裡 area（畫布座標）那塊整個重畫：紙、頁面圖、碰得到這塊的劃記。"""
        a = _align(area, L.dpr).intersected(L.region)
        if a.isEmpty():
            return
        reader = self.reader
        lp = QPainter(L.image)
        lp.translate(-L.region.left(), -L.region.top())
        lp.setClipRect(a)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        lp.fillRect(a, Qt.GlobalColor.transparent)        # 頁面外的那一點邊是透明的，桌面會透出來
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        lp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._paint_page(lp, r, a)
        if reader.annot is not None:
            z = reader.zoom
            only = QRectF((a.left() - r.left()) / z, (a.top() - r.top()) / z, a.width() / z, a.height() / z)
            reader.annot.paint_layer_ink(lp, r.topLeft(), z, only, L.boxes)
        lp.end()

    def drop_layer(self) -> None:
        """不再需要快取圖層時（關書）把記憶體放掉。"""
        self._layer_cache = None

    def _paint_page(self, p: QPainter, r: QRectF, clip: QRectF) -> None:
        """紙（白紙或方格紙）＋頁面圖（適合大小的底圖，放大時再蓋高解析度圖）。"""
        p.fillRect(r, QColor("white"))
        reader = self.reader
        if reader.is_grid():
            ink.paint_grid_paper(p, r.topLeft(), reader.page_size_pt(), reader.zoom, clip)
        base = reader.fit_images.get(reader.page) if not reader.is_grid() else None
        if base is not None:
            p.drawImage(r, base[0])
        hi = reader.hires
        if base is not None and hi is not None and hi["page"] == reader.page and hi.get("image") is not None:
            if hi["clip"] is None:
                p.drawImage(r, hi["image"])
            else:
                x0, y0, x1, y1 = hi["clip"]
                z = reader.zoom
                target = QRectF(r.left() + x0 * z, r.top() + y0 * z, (x1 - x0) * z, (y1 - y0) * z)
                p.drawImage(target, hi["image"])

    def _paint_desk(self, p: QPainter, dirty: QRect, page: QRectF) -> None:
        """桌面：暗角跟著視窗走，不跟著放大的頁面走（不然放大後四周全黑）。頁面蓋滿整個範圍時就不用畫。"""
        if page.contains(QRectF(dirty)):
            return
        sa = self.reader.scroll
        view = QRectF(sa.horizontalScrollBar().value(), sa.verticalScrollBar().value(),
                      sa.viewport().width(), sa.viewport().height())
        skin.paint_desk(p, view, page, self.reader.reading_progress(), spread=1.4,
                        night=self.reader.page_tint == "night")

    # 手形：拖曳平移、點便利貼標籤；其他工具交給 Annotator。
    # 不管哪個工具，按住中鍵或空白鍵拖曳都是平移。
    def _tool(self) -> str:
        return self.reader.pencil.tool

    def mousePressEvent(self, ev) -> None:
        reader = self.reader
        annot = reader.annot
        pan = ev.button() == Qt.MouseButton.MiddleButton or (
            ev.button() == Qt.MouseButton.LeftButton and (self._tool() == "hand" or reader.space_down))
        if ev.button() == Qt.MouseButton.LeftButton and annot is not None and not reader.space_down:
            tab = annot.tab_at(ev.position(), self.page_rect().topLeft(), reader.zoom)
            if tab is not None:
                annot.click_tab(tab)
                return
            if self._tool() == "select":
                reader.translator.dismiss()
                reader.textsel.press(ev.position(), self.page_rect().topLeft(), reader.zoom)
                return
            if self._tool() != "hand" and annot.press(self._tool(), ev.position(), self.page_rect().topLeft(),
                                                      reader.zoom):
                return
        if pan:
            sa = reader.scroll
            self._pan = (ev.globalPosition(), sa.horizontalScrollBar().value(), sa.verticalScrollBar().value())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ev) -> None:
        reader = self.reader
        if self._pan is not None:
            start, hx, vy = self._pan
            d = ev.globalPosition() - start
            sa = reader.scroll
            sa.horizontalScrollBar().setValue(int(hx - d.x()))
            sa.verticalScrollBar().setValue(int(vy - d.y()))
            return
        annot = reader.annot
        if annot is None:
            return
        origin = self.page_rect().topLeft()
        if self._tool() == "select":
            if ev.buttons() & Qt.MouseButton.LeftButton:
                reader.textsel.move(ev.position(), origin, reader.zoom)
            else:   # 停在字上：I 形游標（拖＝選字）；停在圖片、空白處：十字（拖＝拉框辨識）
                self.setCursor(reader.textsel.cursor_at(ev.position(), origin, reader.zoom))
            return
        annot.move(self._tool(), ev.position(), origin, reader.zoom,
                   straight=bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        tab = annot.tab_at(ev.position(), origin, reader.zoom) if not ev.buttons() else None
        annot.hover(tab)
        link = reader.links.at(ev.position(), origin, reader.zoom) if tab is None and not ev.buttons() else None
        reader.links.hover(link, ev.globalPosition().toPoint())
        if tab is not None or link is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(TOOL_CURSORS.get(self._tool(), Qt.CursorShape.ArrowCursor))

    def mouseReleaseEvent(self, ev) -> None:
        if self._pan is not None:
            moved = (ev.globalPosition() - self._pan[0]).manhattanLength()
            self._pan = None
            self.setCursor(TOOL_CURSORS.get(self._tool(), Qt.CursorShape.ArrowCursor))
            link = self.reader.links.at(ev.position(), self.page_rect().topLeft(), self.reader.zoom)
            if link is not None and moved <= 4 and ev.button() == Qt.MouseButton.LeftButton:
                self.reader.links.activate(link)  # 點一下＝跳過去；按住拖曳仍然是平移
            return
        if self._tool() == "select":
            if ev.button() == Qt.MouseButton.LeftButton and self.reader.textsel.active:
                kind = self.reader.textsel.release()
                if kind == "text":
                    self.reader.translate_selection()
                elif kind == "area":
                    self.reader.translate_area()
            return
        if self.reader.annot is not None:
            self.reader.annot.release(self._tool(), ev.position(), self.page_rect().topLeft(), self.reader.zoom)

    def leaveEvent(self, ev) -> None:
        self.reader.links.hover(None)
        if self.reader.annot is not None:
            self.reader.annot.leave()
            self.reader.annot.hover(None)

    def mouseDoubleClickEvent(self, ev) -> None:
        reader = self.reader
        annot = reader.annot
        if self._tool() == "select":
            if reader.textsel.select_word(ev.position(), self.page_rect().topLeft(), reader.zoom):
                reader.translate_selection()
            return
        if annot is not None:
            origin = self.page_rect().topLeft()
            tab = annot.tab_at(ev.position(), origin, reader.zoom)
            if tab is not None:
                annot.double_click_tab(tab)
                return
            box = annot.textbox_at(ev.position(), origin, reader.zoom)
            if box is not None:
                annot.edit_note(box)
                return
        if self._tool() == "hand":
            reader.zoom_fit_page()

    def contextMenuEvent(self, ev) -> None:
        self.reader.show_page_menu(ev.globalPos())


def paint_ribbon(p: QPainter, r: QRectF) -> None:
    """紅色書籤緞帶（下端 V 形缺口）。"""
    path = QPainterPath()
    notch = r.width() * 0.45
    path.moveTo(r.left(), r.top())
    path.lineTo(r.right(), r.top())
    path.lineTo(r.right(), r.bottom())
    path.lineTo(r.center().x(), r.bottom() - notch)
    path.lineTo(r.left(), r.bottom())
    path.closeSubpath()
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillPath(path.translated(0, 1.5), QColor(0, 0, 0, 40))   # 扁平書籤：一點點影子就好
    p.fillPath(path, QColor("#FF3B30"))
    p.restore()


class RibbonOverlay(QWidget):
    """捲頁檢視上的書籤緞帶（PageCurlWidget 是 OpenGL，用一個透明子元件疊上去）。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(30, 78)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        paint_ribbon(p, QRectF(2, 0, 24, 72))


class BottomBar(QWidget):
    """底部：上一頁／下一頁、頁面滑桿與縮放。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(6)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setTracking(False)  # 放開才跳頁；拖動時只顯示提示
        style.sheet(self.slider, """
            QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: @line2; }
            QSlider::sub-page:horizontal { background: @accent; border-radius: 2px; }
            QSlider::handle:horizontal { width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
                background: #FFFFFF; border: 1px solid @line2; }
        """)
        self.label = QLabel()
        style.sheet(self.label, "color: @text;")
        self.label.setFont(style.font(9.5, "medium"))
        self.label.setMinimumWidth(150)
        self.label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.btn_prev = MetalButton(tr("‹  上一頁"))
        self.btn_prev.setToolTip(tr("翻到上一頁（← 或 PageUp）"))
        self.btn_next = MetalButton(tr("下一頁  ›"))
        self.btn_next.setToolTip(tr("翻到下一頁（→、PageDown 或空白鍵）"))
        self.btn_grid = MetalButton(tr("＋ 方格紙"))
        self.btn_grid.setToolTip(tr("在這頁後面插入一張方格紙頁（Ctrl+Shift+G）"))
        self.btn_out = MetalButton("－")
        self.btn_fit = MetalButton(tr("適合頁面"))
        self.btn_in = MetalButton("＋")
        self.zoom_label = QLabel()
        style.sheet(self.zoom_label, "color: @text2;")
        self.zoom_label.setFont(style.font(9.5))
        self.zoom_label.setMinimumWidth(48)
        lay.addWidget(self.btn_prev)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.btn_next)
        lay.addWidget(self.label)
        lay.addSpacing(10)
        lay.addWidget(self.btn_grid)
        lay.addSpacing(10)
        for w in (self.btn_out, self.btn_fit, self.btn_in, self.zoom_label):
            lay.addWidget(w)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(r, style.c("bg"))
        p.fillRect(r, style.c("glass"))
        p.setPen(QPen(style.c("line"), 1))
        p.drawLine(QPointF(0, 0.5), QPointF(r.width(), 0.5))


class ReaderWindow(QWidget):
    closed = Signal()
    exportRequested = Signal(str)  # book_id；主視窗接去匯出

    def __init__(self, library: Library, client: RenderClient, parent: QWidget | None = None,
                 kernel: KernelWorker | None = None):
        super().__init__(parent)
        self.library = library
        self.client = client
        self.kernel = kernel or KernelWorker(self)  # 第一次執行計算時才真的啟動核心
        self.book: Book | None = None
        self.doc: dict | None = None
        self.nums: PageNumbers | None = None
        self.pages: list[PageEntry] = []
        self._index: dict[str, int] = {}
        self.page = 0
        self.zoom = 1.0                  # 放大檢視時：每 point 幾個邏輯像素
        self.mode = "curl"               # curl / canvas
        self.curl_ok = True
        self.fit_images: dict[int, tuple[QImage, float]] = {}  # 頁序 -> (圖, 渲染 scale)
        self.hires: dict | None = None
        # req_id -> ("fit", 頁, scale) 或 ("hires"／"snip", 頁, scale, clip)、("ref", 頁, scale)、("ocr", 頁, scale, clip, 第幾次)
        self.pending: dict[int, tuple] = {}
        self._ocr_job = 0
        self.bookmarked: set[str] = set()
        self._wheel_acc = 0
        self.annot: Annotator | None = None
        self.space_down = False
        self.last_snip: QImage | None = None
        self.page_tint = library.setting("page_tint", "white")  # 紙張顏色，見 tint.MODES
        self._snip_overlay: SnipOverlay | None = None

        # ---- 工具列 ----
        self.bar = MetalBar("", self)
        back = MetalButton(tr("書櫃"), kind="back")
        back.setToolTip(tr("回書櫃（Esc）"))
        back.clicked.connect(self.close_book)
        self.bar.add_left(back)
        self.btn_drawer = MetalButton(tr("目錄"))
        self.btn_drawer.setToolTip(tr("目錄、書籤、筆記（Ctrl+T）、搜尋（Ctrl+F）"))
        self.btn_drawer.clicked.connect(self.toggle_drawer)
        self.bar.add_left(self.btn_drawer)
        self.btn_back = MetalButton(tr("↩ 返回"))
        self.btn_back.setToolTip(tr("回到跳頁之前的位置（Alt+←）"))
        self.btn_back.clicked.connect(self.go_back)
        self.btn_back.hide()
        self.bar.add_left(self.btn_back)
        self.jumps: list[str] = []       # 跳頁之前的 page_key，最近的在最後
        self._link_press: dict | None = None  # 捲頁檢視上按下的連結
        self.links = LinkLayer(self)
        self.textsel = TextSelection(self)          # 選字翻譯工具
        self.translator = TranslatePopup(self)
        self.translator.stickyRequested.connect(self.add_sticky_to_page)
        self.translator.recognized.connect(self.textsel.set_area_text)
        self.translator.editPairsRequested.connect(lambda: open_settings(self, "translate"))
        self.textsel.selectionChanged.connect(lambda: self.canvas.update())
        self.btn_mark = MetalButton("☆")
        self.btn_mark.setToolTip(tr("把這頁加入／移出書籤（Ctrl+D）"))
        self.btn_mark.clicked.connect(self.toggle_bookmark)
        self.btn_page = MetalButton("")
        self.btn_page.setToolTip(tr("跳到課本第幾頁（Ctrl+G）"))
        self.btn_page.clicked.connect(self.ask_go_to)
        self.btn_math = MetalButton(tr("計算紙"))
        self.btn_math.setToolTip(tr("Python／SymPy 計算紙（Ctrl+M）"))
        self.btn_math.clicked.connect(self.toggle_math)
        self.btn_view = MetalButton(tr("顯示 ▾"))
        self.btn_view.setToolTip(tr("紙張顏色、翻頁動畫、參考小窗、截圖標註"))
        self.btn_view.clicked.connect(self._view_menu)
        self.btn_ai = MetalButton(tr("問 AI"))
        self.btn_ai.setToolTip(tr("內建 AI 問答（Ctrl+J）；截圖並問 Ctrl+Shift+A"))
        self.btn_ai.clicked.connect(self.toggle_ai)
        self.btn_hw = MetalButton(tr("手寫計算"))
        self.btn_hw.setToolTip(tr("右側方格紙手寫算式，按「解」或「＝」直接算（Ctrl+K）"))
        self.btn_hw.clicked.connect(self.toggle_hw)
        for b in (self.btn_mark, self.btn_page, self.btn_view, self.btn_math, self.btn_hw, self.btn_ai):
            self.bar.add_right(b)

        # ---- 檢視區 ----
        self.curl = PageCurlWidget()
        self.curl.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.curl.turnFinished.connect(self._on_turn_finished)
        self.curl.turnCancelled.connect(self._update_ribbon)
        self.curl.prevRequested.connect(self.prev_page)
        self.curl.nextUnavailable.connect(self._next_unavailable)
        self.curl.centerClicked.connect(self.toggle_chrome)
        self.curl.glFailed.connect(self._gl_failed)
        self.curl.installEventFilter(self)
        self.curl.setMouseTracking(True)
        self.curl.paint_background = lambda p, area, page: skin.paint_desk(
            p, area, page, self.reading_progress(), night=self.page_tint == "night")
        self.curl.turn_duration = float(library.setting("turn_duration", TURN_SPEEDS["標準"]))
        self.curl.paper_back = tint.PAPER_BACK.get(self.page_tint, tint.PAPER_BACK["white"])
        self.ribbon = RibbonOverlay(self.curl)
        self.ribbon.hide()
        self.canvas = PageCanvas(self)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.canvas)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.sheet(self.scroll, "QScrollArea { background: @desk; }")
        self.scroll.viewport().installEventFilter(self)
        self.scroll.installEventFilter(self)
        for bar in (self.scroll.horizontalScrollBar(), self.scroll.verticalScrollBar()):
            bar.valueChanged.connect(lambda _v: self._hires_timer.start())
            bar.valueChanged.connect(lambda _v: self.canvas.update())  # 桌面的暗角固定在視窗上，捲動時要整片重畫
        self.views = QStackedWidget()
        self.views.addWidget(self.curl)
        self.views.addWidget(self.scroll)
        self.drawer = Drawer()
        self.drawer.hide()
        self.drawer.pageChosen.connect(self.go_to_key)
        self.drawer.searchRequested.connect(self._search)
        self.drawer.tabChanged.connect(lambda _i: self._reload_snips())
        self.drawer.snipAction.connect(self._snip_action)
        self.snips: SnipStore | None = None
        self._thumbs: dict[str, QIcon] = {}  # 截圖 id → 縮圖
        self.refs: list[RefWindow] = []
        self._paste_state: tuple | None = None  # (剪貼簿內容 id, 頁, 第幾次)：同一份連貼幾次要一直錯開
        self._ref_dirty: set[int] | None = set()  # 要重疊劃記的參考小窗頁（None = 全部）
        self._ref_timer = QTimer(self, singleShot=True, interval=80)
        self._ref_timer.timeout.connect(self._apply_ref_refresh)
        self.trim = False  # 裁掉白邊：換頁時自動放大到內容寬度
        self.drawer.escaped.connect(lambda: self.views.currentWidget().setFocus())
        self.found: dict[str, list] = {}  # 搜尋結果：page_key → [[x0,y0,x1,y1], …]，畫在頁面上
        self.found_ink: dict[str, list] = {}  # 全書搜尋找到的手寫（手寫索引認好會再補）
        self._query = ""
        self._last_finish = (0, False)
        self._switch_connected = False
        self.finder = PageFinder(self)  # 在此頁搜尋（Ctrl+F）
        self.searcher = BookSearch(client, self)
        self.searcher.hit.connect(self._search_hit)
        self.searcher.progress.connect(lambda i, n: self.drawer.status.setText(tr("搜尋中… {i} / {n} 頁", i=i, n=n)))
        self.searcher.finished.connect(self._search_finished)
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        self.pencil = PencilCase()
        self.pencil.toolChanged.connect(self._tool_changed)
        self.pencil.snipRequested.connect(self.start_snip)
        self.pencil.set_snap(library.setting("pen_snap", []) or [], notify=False)
        self.pencil.snapChanged.connect(lambda kinds: library.set_setting("pen_snap", sorted(kinds)))
        self.pencil.set_widths(PencilCase.widths_from_settings(library.setting("stroke_widths"),
                                                               library.setting("pen_widths")), notify=False)
        self.pencil.widthsChanged.connect(lambda widths: library.set_setting("stroke_widths", widths))
        self.pencil.set_colors(library.setting("ink_colors", {}) or {}, notify=False)
        self.pencil.colorsChanged.connect(lambda colors: library.set_setting("ink_colors", colors))
        self.pencil.set_recent(library.setting("recent_colors", {}) or {})
        self.pencil.recentChanged.connect(lambda recent: library.set_setting("recent_colors", recent))
        middle.addWidget(self.drawer)
        middle.addWidget(self.pencil)
        self.math = MathPanel(library, self.kernel, self.page_tag, lambda: self.page_key() if self.pages else "")
        self.math.hide()
        self.math.pageRequested.connect(self._math_page)
        self.math.pasteRequested.connect(self.paste_to_page)
        self.math.imagePasteRequested.connect(lambda png: self.paste_to_page(png, image=True))
        self.math.escaped.connect(lambda: self.views.currentWidget().setFocus())
        self.math.closeRequested.connect(self.toggle_math)
        self.ai = AiPanel(library, self._ai_context, self._page_image_for_ai, lambda: self.last_snip)
        self.ai.hide()
        self.ai.pasteRequested.connect(self.paste_to_page)
        self.ai.stickyRequested.connect(self.add_sticky_to_page)
        self.ai.snipRequested.connect(lambda: self._start_snip("ask"))
        self.ai.settingsRequested.connect(self.open_ai_settings)
        self.ai.escaped.connect(lambda: self.views.currentWidget().setFocus())
        self.ai.closeRequested.connect(self.toggle_ai)
        self.hw = HandwritingPanel(library, self.kernel, self.page_tag, lambda: self.page_key() if self.pages else "")
        self.hw.hide()
        self.hw.pageRequested.connect(self._math_page)
        self.hw.pasteRequested.connect(self.paste_to_page)
        self.hw.escaped.connect(lambda: self.views.currentWidget().setFocus())
        self.hw.closeRequested.connect(self.toggle_hw)
        self._snip_purpose = "copy"  # copy：一般截圖；ask：截圖並問 AI；formula：框選公式轉 LaTeX
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(5)
        style.sheet(self.splitter, "QSplitter::handle { background: @line; }")
        self.vsplit = QSplitter(Qt.Orientation.Vertical)  # 上：書頁；下：停靠的參考小窗
        self.vsplit.setHandleWidth(5)
        self.vsplit.setChildrenCollapsible(False)
        style.sheet(self.vsplit, "QSplitter::handle { background: @line; }")
        self.vsplit.addWidget(self.views)
        self.vsplit.splitterMoved.connect(self._dock_moved)
        self.splitter.addWidget(self.vsplit)
        self.splitter.addWidget(self.math)
        self.splitter.addWidget(self.hw)
        self.splitter.addWidget(self.ai)
        self.splitter.setStretchFactor(3, 0)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.splitterMoved.connect(self._splitter_moved)
        middle.addWidget(self.splitter, 1)

        self.bottom = BottomBar()
        self.bottom.slider.sliderMoved.connect(self._slider_moved)
        self.bottom.slider.valueChanged.connect(self.go_to)
        self.bottom.btn_in.clicked.connect(lambda: self.zoom_by(ZOOM_STEP))
        self.bottom.btn_out.clicked.connect(lambda: self.zoom_by(1 / ZOOM_STEP))
        self.bottom.btn_fit.clicked.connect(self.zoom_fit_page)
        self.bottom.btn_grid.clicked.connect(self.insert_grid_page)
        self.bottom.btn_prev.clicked.connect(self.prev_page)
        self.bottom.btn_next.clicked.connect(self.next_page)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        lay.addLayout(middle, 1)
        lay.addWidget(self.bottom)

        self._hires_timer = QTimer(self)
        self._hires_timer.setSingleShot(True)
        self._hires_timer.setInterval(120)
        self._hires_timer.timeout.connect(self._request_hires)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(200)
        self._resize_timer.timeout.connect(self._after_resize)
        self._fit_zoom_seen = 0.0  # 上次算出的「適合頁面」縮放，判斷改變大小前是不是剛好適合頁面
        self._math_width_timer = QTimer(self, singleShot=True, interval=400)
        self._math_width_timer.timeout.connect(
            lambda: (self.math.isVisible() and library.set_setting("math_width", self.math.width()),
                     self.hw.isVisible() and library.set_setting("hw_width", self.hw.width()),
                     self.ai.isVisible() and library.set_setting("ai_width", self.ai.width())))
        client.rendered.connect(self._on_rendered)
        client.failed.connect(self._on_failed)

        shortcuts = [
            ("Ctrl+G", self.ask_go_to), ("Ctrl+D", self.toggle_bookmark), ("Ctrl+T", self.toggle_drawer),
            ("Ctrl+F", self.finder.open), ("Alt+Left", self.go_back),
            ("Ctrl+=", lambda: self.zoom_by(ZOOM_STEP)), ("Ctrl++", lambda: self.zoom_by(ZOOM_STEP)),
            ("Ctrl+-", lambda: self.zoom_by(1 / ZOOM_STEP)), ("Ctrl+0", self.zoom_fit_page),
            ("Ctrl+2", self.zoom_fit_width), ("Ctrl+3", self.toggle_trim), ("Home", lambda: self.go_to(0)),
            ("End", lambda: self.go_to(self.page_count() - 1)),
            ("V", lambda: self.pencil.set_tool("hand")), ("P", lambda: self.pencil.set_tool("pen")),
            ("H", lambda: self.pencil.set_tool("highlighter")), ("E", lambda: self.pencil.set_tool("eraser")),
            ("S", lambda: self.pencil.set_tool("shape")), ("L", lambda: self.pencil.set_tool("lasso")),
            ("T", lambda: self.pencil.set_tool("text")), ("N", self.new_sticky_at_cursor),
            ("R", lambda: self.pencil.set_tool("select")), ("Ctrl+C", self.copy_selected_text),
            ("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo),
            ("Ctrl+Shift+S", self.start_snip), ("Ctrl+Shift+N", self.toggle_all_notes),
            ("Ctrl+Shift+G", self.insert_grid_page), ("Ctrl+M", self.toggle_math), ("Ctrl+.", self.math.interrupt),
            ("Ctrl+J", self.toggle_ai), ("Ctrl+K", self.toggle_hw), ("Ctrl+Shift+A", lambda: self._start_snip("ask")),
            ("Ctrl+Shift+F", lambda: self._start_snip("formula")), ("Ctrl+Shift+R", self.recognize_handwriting),
            ("Ctrl+Shift+P", self.pin_reference), ("Ctrl+X", self.cut_ink), ("Ctrl+V", self.paste_ink),
        ]
        for keys, fn in shortcuts:
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    # ---- 開關書 ---------------------------------------------------------
    def open_book(self, book: Book) -> bool:
        self._clear_search()
        if self.doc is not None:  # 換書：先收掉上一本（不發 closed）
            self.client.cancel(list(self.pending))
            self.client.close_doc(self.doc["doc"])
            self.doc = None
        try:
            doc = self.client.open(book.file_path).result(timeout=120)
        except Exception as exc:
            if isinstance(exc, TimeoutError):
                reason = tr("讀檔逾時（檔案太大或渲染行程沒有回應），請再試一次")
            else:  # 有的例外沒有訊息（str 是空字串）
                reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
            QMessageBox.critical(self, APP_NAME, tr("無法開啟「{title}」：\n{reason}", title=book.title, reason=reason))
            return False
        self.book, self.doc = book, doc
        self._dispose_annotator()
        self.annot = Annotator(self, book.id)
        self.annot.ink_index.updated.connect(self._ink_updated)
        self.annot.ink_index.start()
        if not self._switch_connected:
            ink_index.switch.changed.connect(self._handwriting_switched)
            self._switch_connected = True
        self.snips, self._thumbs = SnipStore(self.library, book.id), {}
        self.nums = PageNumbers(doc["labels"], book.page_offset)
        self.fit_images, self.hires, self.pending = {}, None, {}
        self.links.reset()
        self.textsel.reset()
        self.translator.dismiss()
        self._close_references()
        self.trim = False
        self.jumps = []
        self.btn_back.hide()
        self.curl.clear()
        self.curl.forgetTextures()
        self._load_pages()
        self.page = self._index.get(book.last_page_key or "", 0)
        self.library.mark_opened(book.id)
        self.bar.set_title(book.title)
        self.drawer.set_toc(doc.get("toc") or [], self.nums)
        self._reload_bookmarks()
        self._reload_notes()
        self._reload_snips()
        s = self.bottom.slider
        s.blockSignals(True)
        s.setRange(0, max(0, self.page_count() - 1))
        s.setValue(self.page)
        s.blockSignals(False)
        if self.pencil.tool != "hand":
            self.zoom = self._fit_page_zoom()
            self._set_mode("canvas")
        elif book.zoom and book.zoom > 0 and self._fit_width_zoom() > 0:
            self.zoom = book.zoom * self._fit_width_zoom()
            self._set_mode("canvas")
        else:
            self._set_mode("curl" if self.curl_ok else "canvas")
            if not self.curl_ok:
                self.zoom = self._fit_page_zoom()
        self._fit_zoom_seen = self._fit_page_zoom()
        self.math.set_book(book.id)
        self.ai.set_book(book.id)
        self.hw.set_book(book.id)
        if bool(self.library.setting("math_open", False)) != self.math.isVisibleTo(self):
            self._show_math(not self.math.isVisibleTo(self))
        if bool(self.library.setting("hw_open", False)) != self.hw.isVisibleTo(self):
            self._show_hw(not self.hw.isVisibleTo(self))
        self._after_page_change()
        self.views.currentWidget().setFocus()
        return True

    def close_book(self) -> None:
        if self.book is not None and self.doc is not None:
            n = self.page_count()
            zoomed = self.mode == "canvas" and self.curl_ok and self.zoom > self._fit_page_zoom() * 1.001
            rel = self.zoom / self._fit_width_zoom() if zoomed else 0.0
            self.library.record_reading(self.book.id, self.page_key(), (self.page + 1) / n if n else 0,
                                        zoom=rel)
            self.client.cancel(list(self.pending))
            self.client.close_doc(self.doc["doc"])
        self.book, self.doc = None, None
        self.canvas.drop_layer()
        self._clear_search()
        self.finder.bar.close_bar()
        self.links.reset()
        self.textsel.reset()
        self.translator.dismiss()
        self._close_references()
        self._dispose_annotator()
        self.math.set_book(None)
        self.ai.set_book(None)
        self.hw.set_book(None)
        self.fit_images, self.hires, self.pending = {}, None, {}
        self.curl.clear()
        self.closed.emit()

    def shutdown(self) -> None:
        """關程式前呼叫（書庫還開著的時候）：計算紙存檔、結束計算核心。"""
        if self.book is not None:
            self.close_book()
        self.math.shutdown()
        self.hw.shutdown()
        self.ai.shutdown()
        self.kernel.shutdown()

    def _dispose_annotator(self) -> None:
        if self.annot is not None:
            self.annot.dispose()
            self.annot.deleteLater()
            self.annot = None

    def _load_pages(self) -> None:
        pages = self.library.pages(self.book.id) if self.book else []
        if not pages and self.doc:  # 舊資料或匯入不完整：直接用 PDF 頁
            pages = [PageEntry(f"p{i}", "pdf", i, float(i)) for i in range(self.doc["page_count"])]
        self.pages = pages
        self._index = {e.key: i for i, e in enumerate(pages)}

    def reading_progress(self) -> float:
        n = len(self.pages)
        return self.page / (n - 1) if n > 1 else 0.0

    def page_count(self) -> int:
        return len(self.pages) if self.doc else 0

    def page_key(self, page: int | None = None) -> str:
        return self.pages[self.page if page is None else page].key

    def index_of(self, key: str) -> int | None:
        return self._index.get(key)

    def is_grid(self, page: int | None = None) -> bool:
        i = self.page if page is None else page
        return bool(self.pages) and 0 <= i < len(self.pages) and self.pages[i].kind != "pdf"

    def _pdf_before(self, page: int) -> int | None:
        """page 那一頁（含）往前最近的原書頁的 PDF 頁序；方格紙頁的大小與頁碼跟著它。"""
        for i in range(min(page, len(self.pages) - 1), -1, -1):
            if self.pages[i].kind == "pdf":
                return self.pages[i].source_page
        for e in self.pages:
            if e.kind == "pdf":
                return e.source_page
        return None

    def page_size_pt(self, page: int | None = None) -> tuple[float, float]:
        if not self.doc or not self.pages:
            return (595.0, 842.0)
        src = self._pdf_before(self.page if page is None else page)
        if src is None:
            return (595.0, 842.0)
        w, h = self.doc["sizes"][src]
        right, bottom = self.extension(page)
        return float(w) + right, float(h) + bottom

    def extension(self, page: int | None = None) -> tuple[float, float]:
        """頁邊延伸（右、下，point）。原書內容永遠在左上角，所以劃記、連結、搜尋的座標都不受影響。"""
        i = self.page if page is None else page
        if not 0 <= i < len(self.pages):
            return (0.0, 0.0)
        return self.pages[i].ext_right, self.pages[i].ext_bottom

    def _render(self, info: tuple, page: int, scale: float, clip: tuple | None, priority: int) -> None:
        """要一張頁面圖，好了進 _on_rendered。clip 可以超出原書範圍（頁邊延伸），只渲染有原書內容的部分。"""
        if clip is not None and any(self.extension(page)):
            w, h = self.doc["sizes"][self.pages[page].source_page]
            clip = (clip[0], clip[1], min(clip[2], w), min(clip[3], h))
            if clip[2] - clip[0] < 1 or clip[3] - clip[1] < 1:  # 整塊都在延伸區，沒有原書內容
                self._use_image(info, QImage())
                return
        fut = self.client.render(self.doc["doc"], self.pages[page].source_page, scale, clip=clip, priority=priority)
        self.pending[fut.req_id] = info

    def _extended(self, image: QImage, page: int, scale: float, clip: tuple | None = None) -> QImage:
        """把渲染好的原書頁補成含延伸區的大小；延伸區是方格紙。"""
        if not any(self.extension(page)):
            return image
        full = ink.grid_image(self.page_size_pt(page), scale, clip)
        if not image.isNull():
            p = QPainter(full)
            p.drawImage(0, 0, image)
            p.end()
        return full

    def page_title(self, page: int | None = None) -> str:
        """介面上顯示的頁名：「第 237 頁」或「方格紙（第 237 頁後）」。"""
        i = self.page if page is None else page
        if not self.nums or not self.pages:
            return ""
        src = self._pdf_before(i)
        label = self.nums.label(src) if src is not None else "?"
        return tr("方格紙（第 {label} 頁後）", label=label) if self.is_grid(i) else tr("第 {label} 頁", label=label)

    def page_tag(self, key: str) -> str:
        """計算紙格子上的頁碼籤：「p.237」「p.237 方格紙」。"""
        i = self.index_of(key)
        if i is None or not self.nums:
            return tr("（頁已刪除）")
        src = self._pdf_before(i)
        label = f"p.{self.nums.label(src)}" if src is not None else "p.?"
        return tr("{label} 方格紙", label=label) if self.is_grid(i) else label

    def go_to_key(self, key: str) -> None:
        """跳頁（連結、目錄、書籤、搜尋、輸入頁碼都走這裡），並記住原本的位置給「返回」用。"""
        i = self.index_of(key)
        if i is None or not self.pages:
            return
        before = self.page_key()
        self.go_to(i)
        if self.page_key() != before:
            self.jumps = [*self.jumps[-49:], before]
            self.btn_back.show()

    def go_back(self) -> None:
        """回到上一次跳頁之前的那一頁。"""
        if not self.doc or self.curl.isAnimating():
            return
        while self.jumps:
            i = self.index_of(self.jumps.pop())
            if i is not None and i != self.page:  # 那頁可能已經刪掉，或自己翻回來了
                self.go_to(i)
                break
        self.btn_back.setVisible(bool(self.jumps))

    # ---- 縮放 -----------------------------------------------------------
    def _view_size(self) -> QSize:
        return self.views.size()

    def _fit_page_zoom(self, page: int | None = None) -> float:
        w, h = self.page_size_pt(page)
        vs = self._view_size()
        return max(0.05, min((vs.width() - 2 * PAGE_MARGIN) / w, (vs.height() - 2 * PAGE_MARGIN) / h))

    def _fit_width_zoom(self) -> float:
        w, _ = self.page_size_pt()
        return max(0.05, (self._view_size().width() - 2 * PAGE_MARGIN - 16) / w)  # 16：直向捲軸

    def zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        if not self.doc:
            return
        self.trim = False
        base = self.zoom if self.mode == "canvas" else self._fit_page_zoom()
        self.set_zoom(base * factor, anchor)

    def _curl_allowed(self) -> bool:
        return self.curl_ok and self.pencil.tool == "hand"

    def zoom_fit_page(self) -> None:
        if not self.doc:
            return
        self.trim = False
        if self._curl_allowed():
            self._set_mode("curl")
            self._show_curl()
        else:
            self.set_zoom(self._fit_page_zoom(), allow_curl=False)
            self.scroll.horizontalScrollBar().setValue(0)
            self.scroll.verticalScrollBar().setValue(0)

    def toggle_trim(self) -> None:
        """裁掉白邊：放大到內容剛好和視窗一樣寬，翻頁後也維持。"""
        if self.trim:
            self.zoom_fit_page()
        elif self.doc:
            self.trim = True
            self._apply_trim()

    def _apply_trim(self) -> None:
        base = self.fit_images.get(self.page)
        if base is None:
            return  # 圖還沒到，_on_rendered 會再叫一次
        w, h = self.page_size_pt()
        box = (ink.content_box(*base) if not self.is_grid() and not any(self.extension()) else None) \
            or QRectF(0, 0, w, h)
        pad = 10.0  # point
        view = self.scroll.viewport().width() if self.mode == "canvas" else self.views.width()
        width = max(box.width(), w * 0.6)  # 只有一行標題的頁不要放得超大
        self.set_zoom(view / (width + 2 * pad), allow_curl=False)
        origin = self.canvas.page_rect().topLeft()
        self.scroll.horizontalScrollBar().setValue(int(origin.x() + (box.left() - pad) * self.zoom))
        self.scroll.verticalScrollBar().setValue(int(origin.y() + (box.top() - pad) * self.zoom))

    def zoom_fit_width(self) -> None:
        self.trim = False
        self.set_zoom(self._fit_width_zoom())

    def set_zoom(self, zoom: float, anchor: QPointF | None = None, allow_curl: bool = True) -> None:
        """anchor：視窗（viewport）座標，縮放後這個點下面的內容不動。"""
        if not self.doc:
            return
        fw = self._fit_width_zoom()
        zoom = max(ZOOM_MIN * fw, min(ZOOM_MAX * fw, zoom))
        if allow_curl and self._curl_allowed() and zoom <= self._fit_page_zoom() * 1.001:
            self.zoom_fit_page()
            return
        vp = self.scroll.viewport()
        if anchor is None:
            anchor = QPointF(vp.width() / 2, vp.height() / 2)
        # 縮放前 anchor 對應到頁面上的哪個點（point 座標）
        if self.mode == "canvas":
            r = self.canvas.page_rect()
            cx = self.scroll.horizontalScrollBar().value() + anchor.x()
            cy = self.scroll.verticalScrollBar().value() + anchor.y()
            pt = QPointF((cx - r.left()) / self.zoom, (cy - r.top()) / self.zoom)
        else:
            w, h = self.page_size_pt()
            pt = QPointF(w / 2, h / 2)
        self.zoom = zoom
        self._set_mode("canvas")
        self._resize_canvas()
        r = self.canvas.page_rect()
        self.scroll.horizontalScrollBar().setValue(int(r.left() + pt.x() * zoom - anchor.x()))
        self.scroll.verticalScrollBar().setValue(int(r.top() + pt.y() * zoom - anchor.y()))
        self.hires = None if self.hires is None or self.hires.get("zoom") != zoom else self.hires
        self.canvas.update()
        self._hires_timer.start()
        self._update_labels()
        self._relayout_cards()

    def _resize_canvas(self) -> None:
        w, h = self.page_size_pt()
        vp = self.scroll.viewport().size()
        cw = max(vp.width(), int(w * self.zoom + 2 * PAGE_MARGIN))
        ch = max(vp.height(), int(h * self.zoom + 2 * PAGE_MARGIN))
        self.canvas.resize(cw, ch)

    def _set_mode(self, mode: str) -> None:
        if not self.curl_ok:
            mode = "canvas"
        if mode == self.mode and self.views.currentWidget() is (self.curl if mode == "curl" else self.scroll):
            return
        self.mode = mode
        self.views.setCurrentWidget(self.curl if mode == "curl" else self.scroll)
        if mode == "canvas":
            self._resize_canvas()
        self.views.currentWidget().setFocus()
        self._update_labels()
        self._update_ribbon()
        self._relayout_cards()

    # ---- 頁面切換 ---------------------------------------------------------
    def go_to(self, index: int) -> None:
        if not self.doc or not 0 <= index < self.page_count():
            return
        if self.curl.isAnimating():
            return
        self.page = index
        self.hires = None
        if self.mode == "canvas":
            self._resize_canvas()
            self.scroll.verticalScrollBar().setValue(0)
            self._hires_timer.start()
        self._after_page_change()

    def next_page(self) -> None:
        if not self.doc or self.page + 1 >= self.page_count():
            self._next_unavailable()
            return
        # 捲頁動畫要「目前頁」與「下一頁」兩張圖都在；還在渲染時就直接跳頁，不要讓按鍵沒反應
        ready = self.page in self.fit_images and self.page + 1 in self.fit_images
        if self.mode == "curl" and ready and not self.curl.isAnimating():
            self.ribbon.hide()
            self.curl.turnForward()
            self._relayout_cards()
        elif self.mode == "canvas":
            self.go_to(self.page + 1)
        elif not self.curl.isAnimating():
            self.go_to(self.page + 1)

    def prev_page(self) -> None:
        if not self.doc or self.page == 0 or self.curl.isAnimating():
            return
        prev = self.page - 1
        if self.mode == "curl" and prev in self.fit_images and self.page in self.fit_images:
            self.ribbon.hide()
            img, sc = self.fit_images[prev]
            img = self.annot.composite(prev, img, sc) if self.annot else img
            self.page = prev
            self.curl.turnBackward(img, self._curl_key(prev, sc))
            self._relayout_cards()  # 動畫中先收起卡片
            self._after_page_change(show=False)
        else:
            self.go_to(prev)
            if self.mode == "canvas":  # 往回翻時停在上一頁的底部，閱讀比較連續
                self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum())

    def _next_unavailable(self) -> None:
        if self.doc and self.page + 1 >= self.page_count():
            show_toast(self, tr("已經是最後一頁"), 1500)
        elif self.doc and not self.curl.isAnimating():
            self.go_to(self.page + 1)

    def _on_turn_finished(self, direction: int) -> None:
        if direction == 1:
            self.page += 1
        self._after_page_change()
        self._relayout_cards()

    def _after_page_change(self, show: bool = True) -> None:
        if self.annot is not None:
            self.annot.lasso.clear()
        self._request_around()
        if show:
            if self.mode == "curl":
                self._show_curl()
            else:
                self.canvas.update()
        self._update_labels()
        self._update_ribbon()
        self._relayout_cards()
        self.links.page_changed()
        self.finder.page_changed()
        self.translator.dismiss()
        if self.pencil.tool == "select":
            self.textsel.page_changed()
        else:
            self.textsel.clear()
        if self.trim:
            self._apply_trim()

    # ---- 渲染 -----------------------------------------------------------
    def _fit_scale(self, page: int) -> float:
        return self._fit_page_zoom(page) * self.devicePixelRatioF()

    def _request_around(self) -> None:
        if not self.doc:
            return
        n = self.page_count()
        wanted = [self.page + o for o in (0, 1, -1, *range(2, PREFETCH + 1), *range(-PREFETCH, -1))]
        wanted = [p for p in wanted if 0 <= p < n]
        # 取消已經離目前頁太遠的預渲染（快速拖滑桿時很多）
        stale = [rid for rid, info in self.pending.items() if info[0] == "fit" and info[1] not in wanted]
        if stale:
            self.client.cancel(stale)
            for rid in stale:
                self.pending.pop(rid, None)
        in_flight = {info[1] for info in self.pending.values() if info[0] == "fit"}
        for p in wanted:
            scale = self._fit_scale(p)
            cached = self.fit_images.get(p)
            if cached is not None and abs(cached[1] - scale) / scale < 0.12:
                continue
            if p in in_flight:
                continue
            if self.is_grid(p):  # 方格紙頁：主行程直接畫，很快
                self.fit_images[p] = (ink.grid_image(self.page_size_pt(p), scale), scale)
                continue
            self._render(("fit", p, scale), p, scale, None, priority=abs(p - self.page))
        # 快取只留目前頁附近
        for p in sorted(self.fit_images, key=lambda q: -abs(q - self.page))[: max(0, len(self.fit_images) - FIT_CACHE)]:
            del self.fit_images[p]

    def _request_hires(self) -> None:
        if not self.doc or self.mode != "canvas" or self.is_grid():
            return  # 方格紙頁在 PageCanvas 直接用向量畫，放大也清楚
        dpr = self.devicePixelRatioF()
        scale = self.zoom * dpr
        w, h = self.page_size_pt()
        base = self.fit_images.get(self.page)
        if base is not None and base[1] >= scale * 0.98:
            self.hires = None  # 底圖已經夠清楚
            return
        clip = None
        if w * h * scale * scale > HIRES_MAX_PIXELS:
            # 只渲染看得到的範圍（多抓半個畫面，平移時不會馬上看到模糊）
            r = self.canvas.page_rect()
            vp = self.scroll.viewport()
            x0 = (self.scroll.horizontalScrollBar().value() - r.left()) / self.zoom
            y0 = (self.scroll.verticalScrollBar().value() - r.top()) / self.zoom
            vw, vh = vp.width() / self.zoom, vp.height() / self.zoom
            clip = (max(0.0, x0 - vw / 2), max(0.0, y0 - vh / 2), min(w, x0 + vw * 1.5), min(h, y0 + vh * 1.5))
            hi = self.hires
            if hi and hi["page"] == self.page and hi["scale"] == scale and hi["clip"] and hi.get("image") is not None:
                cx0, cy0, cx1, cy1 = hi["clip"]
                if cx0 <= max(0.0, x0) and cy0 <= max(0.0, y0) and cx1 >= min(w, x0 + vw) and cy1 >= min(h, y0 + vh):
                    return  # 目前的高解析度圖已經涵蓋看得到的範圍
        elif self.hires and self.hires["page"] == self.page and self.hires["scale"] == scale:
            return
        for rid, info in list(self.pending.items()):
            if info[0] == "hires":
                self.client.cancel([rid])
                self.pending.pop(rid, None)
        self._render(("hires", self.page, scale, clip), self.page, scale, clip, priority=-1)

    def _on_rendered(self, req_id: int, image: QImage) -> None:
        info = self.pending.pop(req_id, None)
        if info is not None and self.doc:
            self._use_image(info, image)

    def _use_image(self, info: tuple, image: QImage) -> None:
        """info：(用途, 頁, 解析度[, clip])，見 self.pending。"""
        image = self._extended(image, info[1], info[2], info[3] if len(info) > 3 else None)
        if info[0] == "fit":
            _, page, scale = info
            self.fit_images[page] = (image, scale)
            if self.mode == "curl" and page in (self.page, self.page + 1) and not self.curl.isAnimating():
                self._show_curl()
            elif self.mode == "canvas" and page == self.page:
                self.canvas.update()
                self._hires_timer.start()
            if page == self.page and self.trim:
                self._apply_trim()
        elif info[0] == "snip":
            self._finish_snip(info, image)
        elif info[0] == "ref":
            self._reference_rendered(info[1], image, info[4] if len(info) > 4 else None)
        elif info[0] == "ocr":
            self._ocr_rendered(info, image)
        else:
            _, page, scale, clip = info
            if page == self.page and abs(scale - self.zoom * self.devicePixelRatioF()) < 1e-6:
                self.hires = {"page": page, "scale": scale, "clip": clip, "image": image, "zoom": self.zoom}
                self.canvas.update()

    def _on_failed(self, req_id: int, message: str) -> None:
        info = self.pending.pop(req_id, None)
        if info is not None:
            reason = (message.splitlines() or [tr("未知錯誤")])[0]
            text = (tr("第 {n} 頁截圖失敗：{reason}", n=info[1] + 1, reason=reason) if info[0] == "snip"
                    else tr("第 {n} 頁渲染失敗：{reason}", n=info[1] + 1, reason=reason))
            show_toast(self, text, 4000)

    def _show_curl(self) -> None:
        front = self.fit_images.get(self.page)
        if front is None:
            self.curl.clear()
            return
        under = self.fit_images.get(self.page + 1)
        front_img, under_img = front[0], under[0] if under else None
        if self.annot is not None:
            front_img = self.annot.composite(self.page, front_img, front[1])
            if under is not None:
                under_img = self.annot.composite(self.page + 1, under_img, under[1])
        # 頁緣厚度差半個像素以上、或切換夜間模式才重畫背景
        self.curl.background_key = (round(self.reading_progress() * 18), self.page_tint == "night")
        self.curl.setPages(front_img, under_img, self._curl_key(self.page, front[1]),
                           self._curl_key(self.page + 1, under[1]) if under else None)
        self._update_ribbon()

    def _curl_key(self, page: int, scale: float) -> tuple:
        """捲頁貼圖快取的 key：看得到的內容變了（劃記、紙色、搜尋標記）就要重新上傳。"""
        return (self.page_key(page), scale, self.annot.revision(page) if self.annot else 0, self.page_tint,
                str(self.search_rects(page)))

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._resize_timer.start()
        self._update_ribbon()

    def _after_resize(self) -> None:
        if not self.doc:
            return
        fit = self._fit_page_zoom()
        was_fit = abs(self.zoom - self._fit_zoom_seen) < self._fit_zoom_seen * 0.005
        self._fit_zoom_seen = fit
        if self.mode == "canvas":
            if was_fit:  # 拿著筆、剛好適合頁面時改變大小：維持適合頁面
                self.zoom_fit_page()
            self._resize_canvas()
            self._hires_timer.start()
        self._request_around()  # 適合頁面的解析度變很多時會重新渲染
        self._update_ribbon()
        self._relayout_cards()

    def _gl_failed(self, message: str) -> None:
        self.curl_ok = False
        self._set_mode("canvas")
        if self.doc:
            self.zoom = self._fit_page_zoom()
            self._resize_canvas()
        show_toast(self, tr("顯示卡不支援捲頁動畫，改用一般翻頁。"), 4000)

    # ---- 頁碼、書籤、抽屜 ---------------------------------------------------
    def _update_labels(self) -> None:
        if not self.doc or not self.nums:
            return
        title = self.page_title()
        n = self.page_count()
        self.btn_page.setText(f"{title} ▾")
        self.btn_page.updateGeometry()
        self.bottom.label.setText(f"{title}　{self.page + 1} / {n}")
        self.bottom.btn_prev.setEnabled(self.page > 0)
        self.bottom.btn_next.setEnabled(self.page + 1 < n)
        s = self.bottom.slider
        s.blockSignals(True)
        s.setValue(self.page)
        s.blockSignals(False)
        if self.mode == "canvas":
            # 100% = 實際大小（1 point = 1/72 英吋，螢幕以 96 DPI 計），和一般 PDF 閱讀器一致
            self.bottom.zoom_label.setText(f"{round(self.zoom * 72 / 96 * 100)}%")
        else:
            self.bottom.zoom_label.setText("")
        self.btn_mark.setText("★" if self.is_bookmarked() else "☆")

    def _slider_moved(self, value: int) -> None:
        if self.nums:
            from PySide6.QtGui import QCursor
            from PySide6.QtWidgets import QToolTip

            QToolTip.showText(QCursor.pos(), self.page_title(value), self.bottom.slider)

    def ask_go_to(self) -> None:
        if not self.nums:
            return
        text, ok = QInputDialog.getText(
            self, tr("跳到第幾頁"),
            tr("輸入課本上印的頁碼（例如 237、xii），或 #37 表示檔案的第 37 頁："),
            text=self.nums.label(self._pdf_before(self.page) or 0))
        if not ok:
            return
        index = self.nums.resolve(text)
        if index is None:
            show_toast(self, tr("找不到第「{page}」頁", page=text.strip()) + ("" if self.nums.real else
                                                                tr("（可在書櫃右鍵「設定印刷頁碼」校正）")), 3500)
            return
        self.go_to_key(f"p{index}")

    def is_bookmarked(self) -> bool:
        return bool(self.pages) and self.page_key() in self.bookmarked

    def toggle_bookmark(self) -> None:
        if not self.book or not self.nums:
            return
        on = self.library.toggle_bookmark(self.book.id, self.page_key(), self.page_title())
        self._reload_bookmarks()
        self._update_labels()
        self._update_ribbon()
        self.canvas.update()
        show_toast(self, tr("已加入書籤") if on else tr("已移除書籤"), 1200)

    def _reload_bookmarks(self) -> None:
        marks = self.library.bookmarks(self.book.id) if self.book else []
        self.bookmarked = {k for k, _ in marks}
        self.drawer.set_bookmarks([(k, t) for k, t in marks if k in self._index])

    def _update_ribbon(self) -> None:
        show = (self.mode == "curl" and self.doc is not None and self.is_bookmarked()
                and not self.curl.isAnimating() and self.page in self.fit_images)
        if show:
            x, y, w, _ = self.curl._page_rect()
            self.ribbon.move(int(x + w - 58), int(y - 4))
            self.ribbon.show()
            self.ribbon.raise_()
        else:
            self.ribbon.hide()

    def _reload_notes(self) -> None:
        """抽屜「筆記」分頁：整本書的便利貼與文字方塊，依頁序、頁內由上到下。"""
        notes = [(self._index[n.page_key], n.y, n) for n in self.annot.store.notes(images=False) if n.page_key in self._index] \
            if self.annot is not None else []
        notes.sort(key=lambda row: row[:2])
        self.drawer.set_notes([(n.page_key, f"{self.page_tag(n.page_key)}　{n.title}") for _, _, n in notes])

    def show_notes_list(self) -> None:
        self.drawer.show_tab(NOTES)
        if not self.drawer.isVisible():
            self.toggle_drawer()

    # ---- 釘選參考頁 -----------------------------------------------------------
    def pin_reference(self) -> None:
        """把目前頁變成參考小窗（上次停靠就停靠在書頁下方，否則浮動）。"""
        if not self.doc:
            return
        self._render_reference(self.page, None)

    def _render_reference(self, page: int, ref_id: int | None) -> None:
        """渲染參考小窗要的頁；ref_id None 表示要開一個新的小窗。"""
        if self.is_grid(page):
            self._reference_rendered(page, ink.grid_image(self.page_size_pt(page), RENDER_SCALE), ref_id)
            return
        self._render(("ref", page, RENDER_SCALE, None, ref_id), page, RENDER_SCALE, None, priority=-1)

    def _ref_image(self, page: int, base: QImage) -> QImage:
        """參考小窗看到的樣子：底圖＋這頁現在的劃記＋紙色。"""
        w, h = self.page_size_pt(page)
        image = self.annot.paint_snip(base, page, RENDER_SCALE, (0, 0, w, h)) if self.annot is not None else base
        return tint.apply(image, self.page_tint)

    def _reference_rendered(self, page: int, image: QImage, ref_id: int | None) -> None:
        if not 0 <= page < len(self.pages):
            return
        base = image
        image = self._ref_image(page, base)
        self.refs = [r for r in self.refs if isValid(r)]
        if ref_id is not None:
            for r in self.refs:
                if id(r) == ref_id:
                    r.set_page(page, image, base)
            return
        ref = RefWindow(self, _RefNav(self), page, image)
        ref.base = base
        ref.goRequested.connect(self.go_to_key)
        ref.pageRequested.connect(lambda i, r=ref: self._render_reference(i, id(r)))
        ref.dockRequested.connect(lambda on, r=ref: self.dock_reference(r, on))
        ref.closed.connect(lambda r=ref: self._reference_closed(r))
        self.refs.append(ref)
        if self.library.setting("ref_docked", False) and self.docked_ref() is None:
            self.dock_reference(ref, True)
            return
        ref.move(self.mapToGlobal(QPoint(self.width() - ref.width() - 60 - 30 * (len(self.refs) % 5),
                                         90 + 30 * (len(self.refs) % 5))))
        ref.show()

    def _refresh_references(self, pages: set[int] | None = None) -> None:
        """劃記或紙色變了：看著這些頁（None = 全部）的參考小窗重疊一次劃記。等一下才做，連續寫字時不會每筆都重畫。"""
        if pages is None or self._ref_dirty is None:
            self._ref_dirty = None
        else:
            self._ref_dirty |= pages
        self._ref_timer.start()

    def _apply_ref_refresh(self) -> None:
        dirty, self._ref_dirty = self._ref_dirty, set()
        for r in self.refs:
            if isValid(r) and not r.base.isNull() and 0 <= r.index < len(self.pages) \
                    and (dirty is None or r.index in dirty):
                r.refresh(self._ref_image(r.index, r.base))

    def docked_ref(self) -> RefWindow | None:
        for r in self.refs:
            if isValid(r) and r.docked and r.isVisible():
                return r
        return None

    def dock_reference(self, ref: RefWindow, on: bool) -> None:
        """停靠到書頁下方（只停一個，原本停著的變回浮動），或變回浮動小窗。記住這次的選擇。"""
        if not isValid(ref):
            return
        self.library.set_setting("ref_docked", on)
        ref.hold_size()
        if on:
            old = self.docked_ref()
            if old is not None and old is not ref:
                self.dock_reference(old, False)
                self.library.set_setting("ref_docked", True)
            self.vsplit.addWidget(ref)  # 變成子元件（不再是獨立視窗）
            ref.set_docked(True)
            ref.show()
            total = self.vsplit.height()
            want = int(self.library.setting("ref_dock_height", 0) or total * 0.4)
            want = max(150, min(want, total - 200))
            self.vsplit.setSizes([max(200, total - want), want])
        else:
            ref.setParent(self, Qt.WindowType.Tool)  # 從分割區拿出來，變回獨立的小視窗
            ref.set_docked(False)
            ref.resize(460, 580)
            ref.move(self.mapToGlobal(QPoint(max(0, self.width() - 520), 90)))
            ref.show()
        self._resize_timer.start()

    def _dock_moved(self, _pos: int, _index: int) -> None:
        ref = self.docked_ref()
        if ref is not None:
            self.library.set_setting("ref_dock_height", ref.height())
        self._resize_timer.start()

    def _reference_closed(self, ref: RefWindow) -> None:
        """參考小窗關掉：從清單拿掉；停靠的那個藏起來就不佔高度，書頁拿回空間。"""
        self.refs = [r for r in self.refs if isValid(r) and r is not ref]
        self._resize_timer.start()

    def _close_references(self) -> None:
        for r in self.refs:
            if isValid(r):
                r.close()
        self.refs = []

    def _reload_snips(self) -> None:
        """錯題本清單。要解開一堆圖檔，所以只在看得到那一頁時才做。"""
        if self.snips is None or not self.drawer.isVisible() or self.drawer.tab != SNIPS:
            return
        rows = []
        for s in self.snips.snips():
            if s.id not in self._thumbs:
                reader = QImageReader(str(s.path))
                size = reader.size()
                if size.isValid():
                    reader.setScaledSize(size.scaled(QSize(500, 220), Qt.AspectRatioMode.KeepAspectRatio))
                self._thumbs[s.id] = QIcon(QPixmap.fromImage(reader.read()))
            rows.append((s.id, s.page_key, ("✔ " if s.done else "") + s.title, self._thumbs[s.id]))
        self.drawer.set_snips(rows)

    def _snip_action(self, action: str, snip_id: str) -> None:
        snip = next((s for s in self.snips.snips() if s.id == snip_id), None) if self.snips else None
        if snip is None:
            return
        if action == "copy":
            QGuiApplication.clipboard().setImage(QImage(str(snip.path)))
            show_toast(self, tr("已複製圖片"), 1200)
        elif action == "done":
            self.snips.set_done(snip.id, not snip.done)
        elif action == "delete":
            self.snips.delete(snip)
        self._reload_snips()

    def toggle_drawer(self) -> None:
        show = not self.drawer.isVisible()
        if not show:
            self._clear_search()  # 標記跟著抽屜一起收掉
            if self.drawer.isAncestorOf(self.focusWidget() or self):
                self.views.currentWidget().setFocus()
        self.drawer.setVisible(show)
        self._reload_snips()
        self._resize_timer.start()

    # ---- 搜尋 -----------------------------------------------------------------
    def open_search(self) -> None:
        if not self.drawer.isVisible():
            self.toggle_drawer()
        self.drawer.focus_search()

    def search_book(self, text: str) -> None:
        """在此頁搜尋改成找整本書：打開側欄的搜尋、帶字過去。"""
        if not self.drawer.isVisible():
            self.toggle_drawer()
        self.drawer.search_for(text)

    def search_rects(self, page: int) -> list:
        if not 0 <= page < len(self.pages):
            return []
        key = self.page_key(page)
        return [*self.found.get(key, []), *self.found_ink.get(key, []), *self.finder.rects(key)]

    def search_current(self, page: int):
        """在此頁搜尋目前這一個（標得比較深）。"""
        return self.finder.current_rect(self.page_key(page)) if 0 <= page < len(self.pages) else None

    def _search(self, text: str) -> None:
        self.searcher.stop()
        had, self.found, self.found_ink, self._query = bool(self.found or self.found_ink), {}, {}, text
        if had:
            self._refresh_page()
        if not text or not self.doc or self.annot is None:
            return
        for n in sorted(self.annot.store.notes(images=False), key=lambda n: self._index.get(n.page_key, 0)):
            if text.lower() in n.body.lower() and n.page_key in self._index:
                self.drawer.add_hit(n.page_key, f"{self.page_tag(n.page_key)}　📝 {n.title}")
        index = self.annot.ink_index
        for key in sorted(index.keys(), key=lambda k: self._index.get(k, 0)):
            self._add_ink_hits(key)
        if index.busy():
            index.flush()  # 還沒認的手寫現在就認，認好由 _ink_updated 補上
        self.searcher.start(self.doc["doc"], self.doc["page_count"], text)

    def _add_ink_hits(self, key: str) -> None:
        """全書搜尋：這頁手寫裡找得到的話列出來、標在頁面上（前瞻功能「手寫轉文字」打開時）。"""
        if key not in self._index or self.annot is None or not ink_index.enabled():
            return
        hits = self.annot.ink_index.find(key, self._query)
        if not hits:
            return
        self.found_ink[key] = [box for box, _ in hits]
        snippet = "、".join(dict.fromkeys(text for _, text in hits))
        self.drawer.add_hit(key, f"{self.page_tag(key)}　✍ {snippet}", "ink")

    def _handwriting_switched(self, on: bool) -> None:
        """設定裡開關「手寫轉文字」：打開就開始在背景認這本書的手寫；關掉就拿掉搜尋裡的手寫結果。"""
        if self.annot is None:
            return
        index = self.annot.ink_index
        if on:
            index.available = None  # 之前因為沒有辨識器而停掉的，再試一次
            index.start(500)
        else:
            index.stop()
            for key in list(self.found_ink):
                self.drawer.remove_hits(key, "ink")
            self.found_ink = {}
            self.finder.ink_updated([])
            self._refresh_page()

    def _ink_updated(self, keys: list) -> None:
        """手寫索引認好了幾頁：搜尋中的話補上（或拿掉）那幾頁的手寫結果。"""
        self.finder.ink_updated(keys)
        if not self._query:
            return
        changed = False
        for key in keys:
            self.drawer.remove_hits(key, "ink")
            changed |= self.found_ink.pop(key, None) is not None
            self._add_ink_hits(key)
            changed |= key in self.found_ink
        if changed:
            self._refresh_page()
        if not self.searcher.running():
            self._search_finished(*self._last_finish)

    def _search_hit(self, pdf_page: int, rects: list, snippet: str) -> None:
        key = f"p{pdf_page}"
        if key not in self._index:
            return
        self.found[key] = rects
        self.drawer.add_hit(key, f"{self.page_tag(key)}　{snippet}")
        if self._index[key] in (self.page, self.page + 1):
            self._refresh_page()

    def _search_finished(self, pages: int, stopped: bool) -> None:
        self._last_finish = (pages, stopped)
        if not self._query:
            return
        index = self.annot.ink_index if self.annot is not None else None
        if stopped:
            text = tr("符合的地方太多，只列前 {pages} 頁。多打幾個字縮小範圍。", pages=pages)
        elif self.drawer.hits.count():
            text = tr("找到 {n} 筆", n=self.drawer.hits.count())
        else:
            text = tr("找不到。掃描版的書沒有文字可以搜尋。")
        if index is not None and index.busy():
            text += tr("（手寫還在辨識，認好會再補上）")
        elif index is not None and index.available is False and index.has_ink and ink_index.enabled():
            text += tr("（這台電腦沒有手寫辨識，搜尋不到手寫）")
        self.drawer.status.setText(text)

    def _clear_search(self) -> None:
        self.drawer.reset_search()
        self._search("")

    def _refresh_page(self) -> None:
        """重畫目前頁（內容沒變、疊在上面的東西變了）。翻頁動畫中不動，翻完會自己重畫。"""
        self.canvas.update()
        if self.doc and self.mode == "curl" and not self.curl.isAnimating():
            self._show_curl()

    # ---- 顯示設定 -------------------------------------------------------------
    def _view_menu(self) -> None:
        menu = QMenu(self)
        menu.addSection(tr("紙張顏色"))
        for mode, name in tint.MODES.items():
            a = menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(mode == self.page_tint)
            a.triggered.connect(lambda _=False, m=mode: self.set_page_tint(m))
        menu.addSection(tr("翻頁動畫"))
        for name, seconds in TURN_SPEEDS.items():
            a = menu.addAction(tr(name))
            a.setCheckable(True)
            a.setChecked(abs(self.curl.turn_duration - seconds) < 0.01)
            a.triggered.connect(lambda _=False, s=seconds: self.set_turn_duration(s))
        menu.addSeparator()
        a = menu.addAction(tr("裁掉白邊（Ctrl+3）"))
        a.setCheckable(True)
        a.setChecked(self.trim)
        a.triggered.connect(lambda _=False: self.toggle_trim())
        menu.addAction(tr("顯示參考小窗（Ctrl+Shift+P）"), self.pin_reference)
        a = menu.addAction(tr("截圖附上書名與頁碼"))
        a.setCheckable(True)
        a.setChecked(self.library.setting("snip_caption", True))
        a.triggered.connect(lambda on: self.library.set_setting("snip_caption", bool(on)))
        menu.addSeparator()
        menu.addAction(tr("手寫計算板（Ctrl+K）"), self.toggle_hw)
        menu.addAction(tr("AI 設定（Claude／Gemini／Llama）…"), self.open_ai_settings)
        menu.addAction(tr("⚙ 設定…"), lambda: open_settings(self))
        menu.exec(self.btn_view.mapToGlobal(self.btn_view.rect().bottomLeft()))

    def set_page_tint(self, mode: str) -> None:
        self.page_tint = mode
        self.library.set_setting("page_tint", mode)
        self.curl.paper_back = tint.PAPER_BACK[mode]
        self._refresh_page()
        self._refresh_references()

    def set_turn_duration(self, seconds: float) -> None:
        self.curl.turn_duration = seconds
        self.library.set_setting("turn_duration", seconds)

    # ---- 計算紙（M4）----------------------------------------------------------
    def toggle_math(self) -> None:
        show = not self.math.isVisible()
        self._show_math(show)
        self.library.set_setting("math_open", show)
        if not show:
            self.views.currentWidget().setFocus()
        elif self.math.ordered():
            self.math.ordered()[-1].editor.setFocus()
        else:
            self.math.setFocus()

    def _show_math(self, show: bool) -> None:
        self.math.setVisible(show)
        self.btn_math.set_kind("done" if show else "normal")
        self._layout_side_panels()

    def _layout_side_panels(self) -> None:
        """右側的計算紙、手寫計算與 AI 面板：寬度用上次記住的，書頁至少留 320 px。"""
        total = self.splitter.width()
        widths = []
        for panel, key, default in ((self.math, "math_width", 430), (self.hw, "hw_width", 380),
                                    (self.ai, "ai_width", 400)):
            want = int(self.library.setting(key, default)) if panel.isVisible() else 0
            widths.append(max(panel.minimumWidth(), want) if want else 0)
        room = total - 320
        if sum(widths) > room > 0:  # 放不下：等比例縮
            widths = [max(280, int(w * room / sum(widths))) if w else 0 for w in widths]
        self.splitter.setSizes([max(320, total - sum(widths))] + widths)
        self._resize_timer.start()

    def toggle_hw(self) -> None:
        show = not self.hw.isVisible()
        self._show_hw(show)
        self.library.set_setting("hw_open", show)
        if show:
            self.hw.focus_pad()
        else:
            self.views.currentWidget().setFocus()

    def _show_hw(self, show: bool) -> None:
        self.hw.setVisible(show)
        self.btn_hw.set_kind("done" if show else "normal")
        self._layout_side_panels()

    def toggle_ai(self) -> None:
        show = not self.ai.isVisible()
        self.ai.setVisible(show)
        self.btn_ai.set_kind("done" if show else "normal")
        self._layout_side_panels()
        if show:
            self.ai.refresh_provider()
            self.ai.input.setFocus()
        else:
            self.views.currentWidget().setFocus()

    def open_ai_settings(self) -> None:
        if AiSettingsDialog(self.library, self).exec():
            self.ai.refresh_provider()

    def _ai_context(self) -> str:
        if self.book is None or not self.pages:
            return ""
        return tr("《{title}》的{page}", title=self.book.title, page=self.page_title(self.page))

    def _page_image_for_ai(self) -> QImage | None:
        """目前頁（含劃記）給 AI 看。"""
        base = self.fit_images.get(self.page)
        if base is None:
            return None
        img, scale = base
        if self.annot is not None:
            w, h = self.page_size_pt()
            img = self.annot.paint_snip(img.copy(), self.page, scale, (0.0, 0.0, w, h))
        return img

    # ---- 選字翻譯 ---------------------------------------------------------
    def translate_selection(self) -> None:
        """把選到的字交給翻譯小窗，放在選取範圍下面。"""
        text = self.textsel.text()
        if not text or self.textsel.rect() is None:
            return
        self.translator.run(text)
        self.translator.show_near(self._selection_area())

    def translate_area(self) -> None:
        """框選：把框起來的那塊從 PDF 重新渲染成清楚的圖（只有書的內容，不含劃記），再交給翻譯小窗辨識、翻譯。"""
        r = self.textsel.rect()
        if r is None or not self.doc or self.is_grid():
            return
        w, h = self.page_size_pt()
        # 往外多渲染一點：框太緊會切掉 g、y 的下半（Figure 認成 Fiaure），整行認錯
        g = OCR_GROW
        clip = (max(0.0, r.left() - g), max(0.0, r.top() - g), min(w, r.right() + g), min(h, r.bottom() + g))
        if clip[2] - clip[0] < 2 or clip[3] - clip[1] < 2:
            return
        # Windows 的文字辨識：小字放大認得比較好。最多 6 倍（432 DPI），長邊最多 4000 像素（整頁約 4.7 倍）
        side = max(clip[2] - clip[0], clip[3] - clip[1])
        scale = min(OCR_MAX_SCALE, OCR_MAX_SIDE / side)
        self._ocr_job += 1
        self.translator.dismiss()
        self._render(("ocr", self.page, scale, clip, self._ocr_job), self.page, scale, clip, priority=-2)

    def _ocr_rendered(self, info: tuple, image: QImage) -> None:
        _, page, _scale, clip, job = info
        if job != self._ocr_job or page != self.page or self.textsel.area is None:
            return   # 已經換頁或又框了別的地方
        # 四周補白邊：字貼著圖邊時辨識器會把一行拆成好幾段
        padded = QImage(image.width() + 2 * OCR_MARGIN, image.height() + 2 * OCR_MARGIN, QImage.Format.Format_RGB32)
        padded.fill(Qt.GlobalColor.white)
        p = QPainter(padded)
        p.drawImage(OCR_MARGIN, OCR_MARGIN, image)
        p.end()
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        padded.save(buf, "PNG")
        # 直的框（例如 y 軸標題）：辨識時另外轉 90 度試
        vertical = (clip[3] - clip[1]) > 1.5 * (clip[2] - clip[0])
        self.translator.run_image(bytes(buf.data()), rotate=vertical)
        self.translator.show_near(self._selection_area())

    def _selection_area(self) -> QRect:
        """選取範圍在閱讀器座標的外框（翻譯小窗放在它旁邊）。"""
        r = self.textsel.rect() or QRectF()
        origin, z = self.canvas.page_rect().topLeft(), self.zoom
        area = QRectF(origin.x() + r.x() * z, origin.y() + r.y() * z, r.width() * z, r.height() * z)
        return QRect(self.canvas.mapTo(self, area.topLeft().toPoint()), area.size().toSize())

    def copy_selected_text(self) -> None:
        """Ctrl+C：焦點在可選字的標籤（翻譯小窗的譯文）上而且有選字時，複製那段；套索選了東西就複製筆跡；
        否則複製選到的 PDF 文字。"""
        focus = QApplication.focusWidget()
        if isinstance(focus, QLabel) and focus.hasSelectedText():
            QApplication.clipboard().setText(focus.selectedText())
            return
        if self.copy_ink():
            return
        if self.textsel.copy():
            show_toast(self, tr("已複製選取的文字"), 1500)

    # ---- 套索複製／貼上 ---------------------------------------------------------
    def copy_ink(self, cut: bool = False) -> bool:
        """套索選到的筆跡與文字方塊放進剪貼簿（NoteX 自己的格式＋一張圖）。cut=True 時同時刪掉。"""
        if self.annot is None or self.annot.lasso.box is None:
            return False
        lasso = self.annot.lasso
        data = lasso.payload()
        mime = QMimeData()
        mime.setData(LASSO_MIME, json.dumps(data).encode("utf-8"))
        mime.setImageData(lasso.image())
        QApplication.clipboard().setMimeData(mime)
        n = len(data["strokes"]) + len(data["notes"])
        if cut:
            lasso.delete()
            show_toast(self, tr("已剪下 {n} 個（Ctrl+V 貼上）", n=n), 1500)
        else:
            show_toast(self, tr("已複製 {n} 個（Ctrl+V 貼上，也可以貼成圖片到別的程式）", n=n), 1800)
        return True

    def cut_ink(self) -> None:
        self.copy_ink(cut=True)

    def clipboard_ink(self) -> dict | None:
        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasFormat(LASSO_MIME):
            return None
        try:
            data = json.loads(bytes(mime.data(LASSO_MIME)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def paste_ink(self, at: QPointF | None = None) -> bool:
        """Ctrl+V：剪貼簿裡的筆跡貼到這頁。滑鼠在頁面上就貼在滑鼠那裡，否則貼在原本的位置。"""
        data = self.clipboard_ink() if self.annot is not None and self.doc else None
        if data is None:
            return False
        if at is None:
            at = self._cursor_page_point()
        key = self.page_key()
        last = self._paste_state
        repeat = last[2] + 1 if last and last[0] == data.get("id") and last[1] == key and at is None else 0
        if not self.annot.lasso.paste(data, at, repeat):
            return False
        self._paste_state = (data.get("id"), key, repeat)
        if self.pencil.tool != "lasso":
            self.pencil.set_tool("lasso")  # 貼上後可以直接拖去放好
            self.annot.lasso._select(self.annot.lasso.strokes, self.annot.lasso.notes)
        show_toast(self, tr("已貼上，可以直接拖動"), 1200)
        return True

    def _cursor_page_point(self) -> QPointF | None:
        """滑鼠在目前頁面上的位置（頁面 point）；不在頁面上是 None。"""
        geo = self.view_geometry()
        if geo is None:
            return None
        pos = QPointF(self.views.mapFromGlobal(QCursor.pos()))
        origin, zoom = geo
        pt = QPointF((pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom)
        w, h = self.page_size_pt()
        if 0 <= pt.x() <= w and 0 <= pt.y() <= h and self.views.rect().contains(pos.toPoint()):
            return pt
        return None

    def add_sticky_to_page(self, text: str) -> None:
        if self.annot is None or not self.pages:
            return
        w, h = self.page_size_pt()
        self.annot.add_sticky(text, QPointF(w * 0.5, h * 0.3))
        show_toast(self, tr("已存成這頁的便利貼"), 1800)

    # ---- 手寫算式辨識（M6）----------------------------------------------------
    def recognize_handwriting(self) -> None:
        """套索圈起來的手寫筆跡 → 確認小窗（候選、＝、解）→ 結果貼在筆跡右邊。"""
        if self.annot is None:
            return
        lasso = self.annot.lasso
        strokes = [s for s in lasso.strokes if s.tool in ("pen", "shape")]
        if not strokes or lasso.box is None:
            if self.pencil.tool != "lasso":
                self.pencil.set_tool("lasso")
            show_toast(self, tr("用套索圈起手寫的算式，再按 Ctrl+Shift+R（或右鍵）"), 2600)
            return
        image = ink.strokes_image(strokes)
        box = lasso.box
        page_w, _ = self.page_size_pt()
        size = max(11.0, min(36.0, box.height() * 0.95))  # 結果的數字和手寫差不多高（數字約字級的 0.7）
        if box.right() + 80 < page_w:  # 放在手寫右邊、垂直置中；右邊沒空間就放下面
            anchor = QPointF(box.right() + 8, box.center().y() - size * 0.45)  # 實測對齊手寫中線
        else:
            anchor = QPointF(box.left(), box.bottom() + 6)
        place = lambda text: (self.annot.add_textbox(text, anchor, size), lasso.clear())  # noqa: E731
        FormulaDialog(image_png(image), image, True, self.kernel, self.library, place, self).exec()

    # ---- 手寫轉文字 ---------------------------------------------------------
    def ink_to_textbox(self) -> None:
        """套索選起來的鋼筆字認成文字，確認（可以改）後換成文字方塊；一個復原步驟。"""
        self._read_lasso_ink(self._replace_with_textbox)

    def copy_ink_text(self) -> None:
        self._read_lasso_ink(self._copy_read_text)

    def _read_lasso_ink(self, then) -> None:
        """在背景認套索選起來的鋼筆字，認好呼叫 then(詞, 筆跡, 頁)。按了才認，所以不管前瞻功能開不開都能用。"""
        if self.annot is None:
            return
        strokes = [s for s in self.annot.lasso.strokes if s.tool == "pen"]
        if not strokes:
            show_toast(self, tr("用套索圈起手寫的字，再按右鍵"), 2200)
            return
        key = self.page_key()
        show_toast(self, tr("正在認手寫…"), 1500)
        task = run_in_background(_read_ink, inkocr.pen_points(strokes))
        task.finished.connect(lambda words: then(words, strokes, key))
        task.failed.connect(lambda msg: show_toast(self, msg, 5000))

    def _copy_read_text(self, words: list, strokes: list, key: str) -> None:
        text = inkocr.as_text(words)
        if not text:
            show_toast(self, tr("認不出字"), 1800)
            return
        QApplication.clipboard().setText(text)
        show_toast(self, tr("已複製：{text}", text=text if len(text) <= 30 else text[:30] + "…"), 2200)

    def _replace_with_textbox(self, words: list, strokes: list, key: str) -> None:
        text = inkocr.as_text(words)
        if not text:
            show_toast(self, tr("認不出字"), 1800)
            return
        if self.annot is None or key != self.page_key():
            return  # 認的時候換頁或關書了
        body = self._ask_text(tr("手寫轉成文字方塊"), tr("認出來的字（可以先修改，按確定後取代手寫）："), text)
        if not body or not body.strip():
            return
        boxes = [s.bbox() for s in strokes]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes)
        heights = sorted(w["b"][3] - w["b"][1] for w in words)
        size = round(max(8.0, min(36.0, heights[len(heights) // 2] * 0.75)), 1)  # 字跟手寫差不多大
        colors = [s.color for s in strokes]
        page_w, _ = self.page_size_pt()
        note = Note.new(key, "textbox", x0, y0, body.strip(), color=max(set(colors), key=colors.count), font_pt=size)
        note.w = max(40.0, min(max(x1 - x0 + size * 2, 60.0), page_w - x0 - 4))
        self.annot.lasso.clear()
        self.annot.undo.push(AddItems(key, [], [note], remove=strokes))
        show_toast(self, tr("已換成文字方塊（Ctrl+Z 可以復原）"), 2000)

    def _ask_text(self, title: str, label: str, text: str) -> str | None:
        """多行文字確認框（測試會換掉這個）。"""
        dlg = QInputDialog(self)
        dlg.setWindowTitle(title)
        dlg.setLabelText(label)
        dlg.setOption(QInputDialog.InputDialogOption.UsePlainTextEditForTextInput)
        dlg.setTextValue(text)
        dlg.resize(440, 260)
        return dlg.textValue() if dlg.exec() else None

    def _formula_from_snip(self, image: QImage, page: int, clip: tuple) -> None:
        """框選課本上的公式 → LaTeX（可計算），結果放在框的下面。"""
        if page != self.page or self.annot is None:
            return
        anchor = QPointF(clip[0], clip[3] + 4)
        place = lambda text: self.annot.add_textbox(text, anchor)  # noqa: E731
        FormulaDialog(image_png(image), image, False, self.kernel, self.library, place, self).exec()

    def _splitter_moved(self, _pos: int, _index: int) -> None:
        self._math_width_timer.start()
        self._resize_timer.start()

    def _math_page(self, key: str) -> None:
        if self.index_of(key) is None:
            show_toast(self, tr("那一頁已經刪除了"), 1500)
        else:
            self.go_to_key(key)

    def paste_to_page(self, text: str, image: bool = False) -> None:
        """計算結果貼到目前頁：放在看得到的範圍裡，可以復原、可以用文字工具拖到別處。"""
        geo = self.view_geometry()
        if self.annot is None or geo is None:
            return
        origin, zoom = geo
        w, h = self.page_size_pt()
        # 看得到的頁面範圍（point）
        x0, y0 = max(0.0, -origin.x() / zoom), max(0.0, -origin.y() / zoom)
        y1 = min(h, (self.views.height() - origin.y()) / zoom)
        pt = QPointF(min(x0 + 40, w * 0.6), y0 + (y1 - y0) * 0.4)
        self.annot.add_image(text, pt) if image else self.annot.add_textbox(text, pt)
        show_toast(self, tr("已貼到書頁；按 T 後可以拖到想要的位置"), 2600)

    def toggle_chrome(self) -> None:
        """點頁面中間：隱藏／顯示上下工具列（專心閱讀）。"""
        visible = not self.bottom.isVisible()
        self.bottom.setVisible(visible)
        self.bar.setVisible(visible)

    # ---- 鍵盤與滾輪 ---------------------------------------------------------
    def keyPressEvent(self, ev) -> None:
        key = ev.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space, Qt.Key.Key_Down):
            self.next_page()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp, Qt.Key.Key_Up):
            self.prev_page()
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.annot is not None and self.annot.lasso.delete():
            pass
        elif key == Qt.Key.Key_Escape:
            if self.annot is not None and self.annot.lasso.active():
                self.annot.lasso.clear()  # 先取消選取，再按一次才放下工具
            elif self.pencil.tool != "hand":
                self.pencil.set_tool("hand")  # 先放下筆
            elif self.mode == "canvas" and self.curl_ok:
                self.zoom_fit_page()
            elif not self.bar.isVisible():
                self.toggle_chrome()
            else:
                self.close_book()
        else:
            super().keyPressEvent(ev)

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        if obj is self.curl and self.annot is not None and t in (
                QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            # 捲頁檢視上的便利貼標籤：停留展開、點一下釘選、雙擊編輯（其他點擊交給捲頁元件）
            geo = self.view_geometry()
            tab = self.annot.tab_at(ev.position(), *geo) if geo and not self.curl.isAnimating() else None
            link = self.links.at(ev.position(), *geo) if geo and tab is None and not self.curl.isAnimating() else None
            if t == QEvent.Type.MouseMove:
                self.annot.hover(tab if not ev.buttons() else None)
                self.links.hover(link if not ev.buttons() else None, ev.globalPosition().toPoint())
                self.curl.setCursor(Qt.CursorShape.PointingHandCursor if tab or link else Qt.CursorShape.ArrowCursor)
                if ev.buttons():
                    self._relayout_cards()
            elif tab is not None and ev.button() == Qt.MouseButton.LeftButton:
                if t == QEvent.Type.MouseButtonDblClick:
                    self.annot.double_click_tab(tab)
                else:
                    self.annot.click_tab(tab)
                return True
            elif link is not None and ev.button() == Qt.MouseButton.LeftButton:
                self._link_press = link  # 放開時還在同一個連結上才跳，見下面
                return True
        if obj is self.curl and t == QEvent.Type.MouseButtonRelease and self._link_press is not None:
            geo, link, self._link_press = self.view_geometry(), self._link_press, None
            if geo and self.links.at(ev.position(), *geo) is link:
                self.links.activate(link)
            return True
        if obj is self.curl and t == QEvent.Type.Leave:
            self.links.hover(None)
        if obj is self.curl and t == QEvent.Type.ContextMenu:
            self.show_page_menu(ev.globalPos())
            return True
        if t == QEvent.Type.Wheel:
            mods = ev.modifiers()
            if mods & Qt.KeyboardModifier.ControlModifier:
                anchor = ev.position() if obj is self.scroll.viewport() else None
                self.zoom_by(ZOOM_STEP if ev.angleDelta().y() > 0 else 1 / ZOOM_STEP, anchor)
                return True
            vbar = self.scroll.verticalScrollBar()
            if obj is self.curl or (obj is self.scroll.viewport() and vbar.maximum() == 0):
                # 適合頁面時滾輪翻頁（累積一格 120 才翻，觸控板的小幅滾動不會亂翻）
                self._wheel_acc += ev.angleDelta().y()
                if self._wheel_acc <= -120:
                    self._wheel_acc = 0
                    self.next_page()
                elif self._wheel_acc >= 120:
                    self._wheel_acc = 0
                    self.prev_page()
                return True
        if t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and obj is self.scroll \
                and ev.key() == Qt.Key.Key_Space and self.pencil.tool != "hand":
            if not ev.isAutoRepeat():
                self.space_down = t == QEvent.Type.KeyPress  # 書寫時按住空白鍵拖曳＝平移
            return True
        if t == QEvent.Type.KeyPress and obj is self.scroll:
            vbar = self.scroll.verticalScrollBar()
            key = ev.key()
            if key in (Qt.Key.Key_PageDown, Qt.Key.Key_Space) and vbar.value() >= vbar.maximum():
                self.next_page()
                return True
            if key == Qt.Key.Key_PageUp and vbar.value() <= vbar.minimum():
                self.prev_page()
                return True
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Escape):
                self.keyPressEvent(ev)
                return True
        if t == QEvent.Type.Resize and obj is self.scroll.viewport() and self.mode == "canvas":
            self._resize_canvas()
        return super().eventFilter(obj, ev)

    # ---- 插入方格紙頁（M3）-------------------------------------------------------
    def insert_grid_page(self) -> None:
        """在目前頁後面插入一張方格紙，並翻過去。"""
        if not self.book or not self.pages or self.curl.isAnimating():
            return
        entry = self.library.insert_page(self.book.id, self.page_key(), "grid")
        self._pages_changed()
        self.go_to(self._index[entry.key])
        show_toast(self, tr("已插入方格紙頁（右鍵頁面可刪除）"), 1800)

    def delete_grid_page(self) -> None:
        if not self.book or not self.is_grid():
            return
        key = self.page_key()
        strokes, notes = self.annot.page_data(self.page) if self.annot else ([], [])
        if strokes or notes:
            answer = QMessageBox.question(
                self, tr("刪除方格紙頁"),
                tr("這張方格紙上有 {strokes} 筆筆跡、{notes} 則文字，刪除後無法復原。確定刪除？",
                   strokes=len(strokes), notes=len(notes)))
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self.library.delete_page(self.book.id, key)
        except LibraryError as exc:
            show_toast(self, str(exc), 2500)
            return
        target = max(0, self.page - 1)
        self._pages_changed()
        self.go_to(min(target, self.page_count() - 1))
        show_toast(self, tr("已刪除方格紙頁"), 1500)

    def toggle_extension(self, side: str) -> None:
        """side："right" 或 "bottom"。在原書頁旁加出空白計算區，再按一次收掉。"""
        if not self.doc or self.is_grid() or self.curl.isAnimating():
            return
        w, h = self.doc["sizes"][self.pages[self.page].source_page]
        right, bottom = self.extension()
        if side == "right":
            right = 0.0 if right else w * 0.6
        else:
            bottom = 0.0 if bottom else h * 0.5
        if self.annot is not None and self.annot.reaches_beyond(w + right, h + bottom):
            show_toast(self, tr("計算區裡還有筆跡或文字，先移走或刪除才能收掉"), 3000)
            return
        self.library.extend_page(self.book.id, self.page_key(), right, bottom)
        self._pages_changed()
        self.zoom_fit_page()
        self._request_around()
        self._relayout_cards()

    def _pages_changed(self) -> None:
        """頁面增刪後：頁序全部重排，依頁序的快取一律作廢。"""
        self.client.cancel([rid for rid, info in self.pending.items() if info[0] in ("fit", "hires")])
        self.pending = {rid: info for rid, info in self.pending.items() if info[0] not in ("fit", "hires")}
        current = self.page_key() if self.pages else None
        self._load_pages()
        self.fit_images, self.hires = {}, None
        self.curl.forgetTextures()
        if self.annot is not None:
            self.annot.reset_cache()
        self.page = self._index.get(current, 0) if current else 0
        s = self.bottom.slider
        s.blockSignals(True)
        s.setRange(0, max(0, self.page_count() - 1))
        s.blockSignals(False)
        self._reload_bookmarks()
        self._reload_notes()
        self.math.refresh_labels()
        self.hw.refresh_labels()

    def show_page_menu(self, global_pos) -> None:
        if not self.doc:
            return
        menu = QMenu(self)
        if self.textsel.text():
            menu.addAction(tr("翻譯選取的文字"), self.translate_selection)
            menu.addAction(tr("複製文字（Ctrl+C）"), self.copy_selected_text)
            menu.addSeparator()
        if self.annot is not None and self.annot.lasso.box is not None:
            menu.addAction(tr("複製（Ctrl+C）"), self.copy_ink)
            menu.addAction(tr("剪下（Ctrl+X）"), self.cut_ink)
            menu.addAction(tr("刪除（Delete）"), self.annot.lasso.delete)
            menu.addSeparator()
        elif self.clipboard_ink() is not None and self.annot is not None:
            at = self._menu_page_point(global_pos)
            menu.addAction(tr("貼上（Ctrl+V）"), lambda: self.paste_ink(at))
            menu.addSeparator()
        if self.annot is not None and any(s.tool in ("pen", "shape") for s in self.annot.lasso.strokes):
            menu.addAction(tr("辨識圈起來的手寫算式（＝／解）　Ctrl+Shift+R"), self.recognize_handwriting)
            if any(s.tool == "pen" for s in self.annot.lasso.strokes):  # 按了才認，不受前瞻功能開關影響
                menu.addAction(tr("手寫轉成文字方塊…"), self.ink_to_textbox)
                menu.addAction(tr("複製手寫的文字"), self.copy_ink_text)
            menu.addSeparator()
        menu.addAction(tr("在這頁後插入方格紙"), self.insert_grid_page)
        if self.is_grid():
            menu.addAction(tr("刪除這張方格紙"), self.delete_grid_page)
        else:
            for side, name, on in zip(("right", "bottom"), (tr("右側加出計算區"), tr("下方加出計算區")), self.extension(), strict=True):
                a = menu.addAction(name)
                a.setCheckable(True)
                a.setChecked(bool(on))
                a.triggered.connect(lambda _=False, s=side: self.toggle_extension(s))
        menu.addSeparator()
        menu.addAction(tr("移除書籤") if self.is_bookmarked() else tr("加入書籤"), self.toggle_bookmark)
        menu.addAction(tr("截圖（Ctrl+Shift+S）"), self.start_snip)
        menu.addAction(tr("截圖並問 AI（Ctrl+Shift+A）"), lambda: self._start_snip("ask"))
        menu.addAction(tr("框選公式轉 LaTeX／計算（Ctrl+Shift+F）"), lambda: self._start_snip("formula"))
        menu.addAction(tr("手寫算式辨識（套索圈起後 Ctrl+Shift+R）"), self.recognize_handwriting)
        menu.addAction(tr("顯示參考小窗（Ctrl+Shift+P）"), self.pin_reference)
        if self.annot is not None:
            menu.addAction(tr("展開／收起這頁的便利貼"), self.toggle_all_notes)
        menu.addSeparator()
        menu.addAction(tr("匯出含劃記的 PDF…"), lambda: self.exportRequested.emit(self.book.id))
        menu.addSeparator()
        menu.addAction(tr("⚙ 設定…"), lambda: open_settings(self))
        menu.exec(global_pos)

    # ---- 劃記（M3）--------------------------------------------------------------
    def view_geometry(self) -> tuple[QPointF, float] | None:
        """目前頁面左上角在 self.views 座標系的位置、以及每 point 幾個邏輯像素。

        捲頁檢視的 curl、放大檢視的 scroll 都放在 views 的 (0, 0)，所以 curl 座標 = views 座標。
        """
        if not self.doc:
            return None
        if self.mode == "curl":
            x, y, w, _ = self.curl._page_rect()
            return QPointF(x, y), w / self.page_size_pt()[0]
        r = self.canvas.page_rect()
        top_left = self.canvas.mapTo(self.views, r.topLeft().toPoint())
        return QPointF(top_left), self.zoom

    def _tool_changed(self, tool: str) -> None:
        if tool == "select":
            self.textsel.page_changed()
        else:
            self.textsel.clear()
            self.translator.dismiss()
        if self.annot is not None:
            self.annot.leave()  # 收掉橡皮擦游標
            self.annot.lasso.clear()
        if tool != "hand" and self.mode == "curl" and self.doc:
            # 書寫要用 PageCanvas：維持「適合頁面」的大小，只是換成可書寫的檢視
            self.zoom_fit_page()
        elif tool == "hand" and self.mode == "canvas" and self.doc and self.zoom <= self._fit_page_zoom() * 1.001:
            self.zoom_fit_page()  # 放下筆、又是適合頁面大小：回到捲頁檢視
        self.canvas.setCursor(TOOL_CURSORS.get(tool, Qt.CursorShape.ArrowCursor))
        names = {"hand": tr("手形"), "pen": tr("鋼筆"), "highlighter": tr("螢光筆"), "eraser": tr("橡皮擦"),
                 "shape": tr("圖形"), "lasso": tr("套索"), "text": tr("文字方塊"), "select": tr("選字翻譯"),
                 "sticky": tr("便利貼")}
        if self.doc:
            show_toast(self, names.get(tool, tool), 700)

    def annotations_changed(self, page: int) -> None:
        self._reload_notes()
        if 0 <= page < len(self.pages):
            self.finder.annotations_changed(self.page_key(page))
        if any(isValid(r) and r.index == page for r in self.refs):
            self._refresh_references({page})  # 參考小窗開著同一頁：筆跡跟著更新
        if page == self.page:
            self.canvas.update()
        if self.mode == "curl" and page in (self.page, self.page + 1) and not self.curl.isAnimating():
            self._show_curl()
        self._relayout_cards()

    def _relayout_cards(self) -> None:
        if self.annot is not None:
            self.annot.relayout_cards()

    def undo(self) -> None:
        if self.annot is None:
            return
        self.annot.lasso.clear()  # 選取的東西可能正要被改掉
        cmd = self.annot.undo.undo()
        if cmd is None:
            show_toast(self, tr("沒有可以復原的動作"), 1000)
        else:
            self._reveal_change(cmd.page_key)

    def redo(self) -> None:
        if self.annot is None:
            return
        self.annot.lasso.clear()
        cmd = self.annot.undo.redo()
        if cmd is None:
            show_toast(self, tr("沒有可以重做的動作"), 1000)
        else:
            self._reveal_change(cmd.page_key)

    def _reveal_change(self, page_key: str) -> None:
        """復原的動作在別頁時跳過去，讓使用者看到發生了什麼。"""
        page = self.index_of(page_key)
        if page is not None and page != self.page:
            self.go_to(page)

    def _menu_page_point(self, global_pos) -> QPointF | None:
        """右鍵選單的位置換成頁面 point（貼上就貼在按右鍵的地方）。"""
        geo = self.view_geometry()
        if geo is None:
            return None
        pos = QPointF(self.views.mapFromGlobal(QPoint(int(global_pos.x()), int(global_pos.y()))))
        origin, zoom = geo
        pt = QPointF((pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom)
        w, h = self.page_size_pt()
        return pt if 0 <= pt.x() <= w and 0 <= pt.y() <= h else None

    def new_sticky_at_cursor(self) -> None:
        """N：滑鼠在頁面上就直接在那裡新增便利貼，否則切到便利貼工具。"""
        geo = self.view_geometry()
        if self.annot is not None and geo is not None:
            pos = QPointF(self.views.mapFromGlobal(QCursor.pos()))
            origin, zoom = geo
            pt = QPointF((pos.x() - origin.x()) / zoom, (pos.y() - origin.y()) / zoom)
            w, h = self.page_size_pt()
            if 0 <= pt.x() <= w and 0 <= pt.y() <= h and self.views.rect().contains(pos.toPoint()):
                self.annot.new_note("sticky", pt)
                return
        self.pencil.set_tool("sticky")

    def toggle_all_notes(self) -> None:
        if self.annot is not None:
            self.annot.toggle_all_pins()

    # ---- 一鍵截圖 -------------------------------------------------------------
    def start_snip(self) -> None:
        self._start_snip("copy")

    def _start_snip(self, purpose: str) -> None:
        if not self.doc or self._snip_overlay is not None or self.curl.isAnimating():
            return
        self._snip_purpose = purpose
        if purpose != "copy":
            show_toast(self, tr("框選要問 AI 的地方") if purpose == "ask" else tr("框選一個公式"), 1500)
        self._snip_overlay = SnipOverlay(self.views)
        self._snip_overlay.selected.connect(self._snip_selected)
        self._snip_overlay.cancelled.connect(self._snip_done)

    def _snip_done(self) -> None:
        self._snip_overlay = None
        self._snip_purpose = "copy"

    def _snip_selected(self, rect) -> None:
        self._snip_overlay = None
        geo = self.view_geometry()
        if geo is None:
            return
        origin, zoom = geo
        w, h = self.page_size_pt()
        x0 = max(0.0, (rect.left() - origin.x()) / zoom)
        y0 = max(0.0, (rect.top() - origin.y()) / zoom)
        x1 = min(w, (rect.right() + 1 - origin.x()) / zoom)
        y1 = min(h, (rect.bottom() + 1 - origin.y()) / zoom)
        if x1 - x0 < 2 or y1 - y0 < 2:
            show_toast(self, tr("框選範圍不在頁面上"), 1500)
            return
        clip = (x0, y0, x1, y1)
        # 從 PDF 重新渲染：螢幕看到的 2 倍、至少 3 倍（216 DPI），太大就降
        scale = max(3.0, zoom * self.devicePixelRatioF() * 2)
        area = (x1 - x0) * (y1 - y0)
        if area * scale * scale > SNIP_MAX_PIXELS:
            scale = (SNIP_MAX_PIXELS / area) ** 0.5
        if self.is_grid():
            self._finish_snip(("snip", self.page, scale, clip), ink.grid_image(self.page_size_pt(), scale, clip))
            return
        self._render(("snip", self.page, scale, clip), self.page, scale, clip, priority=-2)

    def _finish_snip(self, info: tuple, image: QImage) -> None:
        _, page, scale, clip = info
        purpose, self._snip_purpose = self._snip_purpose, "copy"
        if self.annot is not None:
            image = self.annot.paint_snip(image, page, scale, clip)
        if purpose == "ask":
            if not self.ai.isVisible():
                self.toggle_ai()
            self.ai.attach_image(image)
            return
        if purpose == "formula":
            self._formula_from_snip(image, page, clip)
            return
        if self.library.setting("snip_caption", True):
            image = add_caption(image, f"{self.book.title}　{self.page_title(page)}", scale)
        QGuiApplication.clipboard().setImage(image)
        self.last_snip = image
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        saved = tr("，並收進錯題本")
        try:
            self.snips.add(self.page_key(page), self.page_title(page), bytes(buf.data()))
        except OSError as exc:  # 磁碟滿了之類：剪貼簿那份還是好的
            saved = tr("（沒有收進錯題本：{error}）", error=exc.strerror)
        self._reload_snips()
        show_toast(self, tr("已複製截圖（{w}×{h}）", w=image.width(), h=image.height()) + saved, 2200)


class _RefNav:
    """參考小窗問閱讀器的頁碼、目錄（ref_window.RefNav）。頁是閱讀順序的索引。"""

    def __init__(self, reader: ReaderWindow):
        self.r = reader

    def count(self) -> int:
        return len(self.r.pages)

    def key(self, index: int) -> str:
        return self.r.page_key(index)

    def title(self, index: int) -> str:
        return self.r.page_title(index)

    def label(self, index: int) -> str:
        src = self.r._pdf_before(index)
        return self.r.nums.label(src) if src is not None and self.r.nums else "?"

    def last_label(self) -> str:
        if not self.r.nums or not self.r.nums.count:
            return "?"
        return self.r.nums.label(self.r.nums.count - 1)

    def resolve(self, text: str) -> int | None:
        if not self.r.nums:
            return None
        src = self.r.nums.resolve(text)
        return None if src is None else self.r.index_of(f"p{src}")

    def toc(self) -> list[tuple[int, str, int | None]]:
        out = []
        for entry in (self.r.doc or {}).get("toc") or []:
            level, title, page = entry[0], entry[1], entry[2]
            index = self.r.index_of(f"p{page - 1}") if page and page > 0 else None
            out.append((int(level), str(title), index))
        return out


def _read_ink(points: list) -> list:
    """背景執行緒：認一段手寫（套索選起來的）。"""
    if not inkocr.recognizers():
        raise inkocr.InkOcrError(tr("這台電腦沒有手寫辨識。到 Windows 設定 → 時間與語言 → 語言，"
                                    "在中文或英文的「語言選項」裡加入「手寫」。"))
    return inkocr.recognize({"sel": points}).get("sel", [])
