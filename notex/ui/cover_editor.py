"""封面編輯器（右鍵書本 →「更換封面…」）。

四種封面，最後都畫成 books/<id>/cover.png，種類與參數記在 books.cover_kind / cover_meta：
    auto   第一頁
    page   書中某一頁（例如真正的封面在第 3 頁）
    image  使用者的圖片，拖曳框選 3:4 範圍裁切
    cloth  布面燙金書皮（選顏色、書名、作者）

頁面渲染經渲染行程，在背景執行緒等結果，主執行緒不會卡住。
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QRadioButton, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..core.importer import render_page_image, save_cover
from ..core.library import Book, Library
from ..i18n import tr
from . import skin, style

CROP_ASPECT = 3 / 4  # 寬 / 高


class CoverPreview(QWidget):
    """顯示目前封面結果，畫成立體書本的樣子。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image: QImage | None = None
        self.message = ""
        self.setMinimumSize(260, 340)

    def set_image(self, image: QImage | None, message: str = "") -> None:
        self.image, self.message = image, message
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), style.c("surface2"))
        area = QRectF(self.rect()).adjusted(24, 20, -24, -24)
        if self.image is None or self.image.isNull():
            p.setPen(style.c("text2"))
            p.drawText(area, int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.message or tr("預覽"))
            return
        aspect = max(0.6, min(0.85, self.image.width() / self.image.height()))
        h = min(area.height(), area.width() / aspect)
        w = h * aspect
        r = QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(10, 0, -1):
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(r.adjusted(-i * 0.7, -i * 0.3 + 4, i * 0.7, i * 0.8 + 4), 6 + i, 6 + i)
        clip = QPainterPath()
        clip.addRoundedRect(r, 6, 6)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, self.image)
        p.restore()
        p.setPen(QPen(style.c("line"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)


class CropView(QWidget):
    """顯示圖片，上面一個固定 3:4 的框：拖曳移動、滾輪或拖右下角縮放。"""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image: QImage | None = None
        self.crop = QRectF()  # 圖片座標
        self._drag: tuple[str, QPointF, QRectF] | None = None
        self.setMinimumSize(320, 340)
        self.setMouseTracking(True)

    def set_image(self, image: QImage) -> None:
        self.image = image
        iw, ih = image.width(), image.height()
        h = min(ih, iw / CROP_ASPECT)
        w = h * CROP_ASPECT
        self.crop = QRectF((iw - w) / 2, (ih - h) / 2, w, h)
        self.update()
        self.changed.emit()

    def result(self) -> QImage | None:
        if self.image is None:
            return None
        return self.image.copy(self.crop.toRect())

    def _view_rect(self) -> QRectF:
        area = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        iw, ih = self.image.width(), self.image.height()
        s = min(area.width() / iw, area.height() / ih)
        return QRectF(area.center().x() - iw * s / 2, area.center().y() - ih * s / 2, iw * s, ih * s)

    def _scale(self) -> float:
        return self._view_rect().width() / self.image.width()

    def _to_view(self, r: QRectF) -> QRectF:
        v, s = self._view_rect(), self._scale()
        return QRectF(v.left() + r.left() * s, v.top() + r.top() * s, r.width() * s, r.height() * s)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#2B2D31"))
        if self.image is None:
            p.setPen(QColor(200, 200, 200))
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), tr("按「選擇圖片…」"))
            return
        v = self._view_rect()
        p.drawImage(v, self.image)
        c = self._to_view(self.crop)
        outside = QPainterPath()
        outside.addRect(v)
        inner = QPainterPath()
        inner.addRect(c)
        p.fillPath(outside.subtracted(inner), QColor(0, 0, 0, 140))
        p.setPen(QPen(QColor("white"), 2))
        p.drawRect(c)
        p.setBrush(QColor("white"))
        p.drawEllipse(c.bottomRight(), 6, 6)

    def _clamp(self, r: QRectF) -> QRectF:
        iw, ih = self.image.width(), self.image.height()
        w = max(40.0, min(r.width(), iw, ih * CROP_ASPECT))
        h = w / CROP_ASPECT
        x = max(0.0, min(r.left(), iw - w))
        y = max(0.0, min(r.top(), ih - h))
        return QRectF(x, y, w, h)

    def mousePressEvent(self, ev) -> None:
        if self.image is None:
            return
        pos = ev.position()
        c = self._to_view(self.crop)
        if (pos - c.bottomRight()).manhattanLength() < 16:
            self._drag = ("resize", pos, QRectF(self.crop))
        elif c.contains(pos):
            self._drag = ("move", pos, QRectF(self.crop))

    def mouseMoveEvent(self, ev) -> None:
        if self.image is None:
            return
        pos = ev.position()
        if self._drag is None:
            c = self._to_view(self.crop)
            if (pos - c.bottomRight()).manhattanLength() < 16:
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif c.contains(pos):
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.unsetCursor()
            return
        mode, start, orig = self._drag
        d = (pos - start) / self._scale()
        if mode == "move":
            self.crop = self._clamp(orig.translated(d))
        else:
            self.crop = self._clamp(QRectF(orig.left(), orig.top(), orig.width() + d.x(), 0))
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, ev) -> None:
        self._drag = None

    def wheelEvent(self, ev) -> None:
        if self.image is None:
            return
        factor = 0.92 if ev.angleDelta().y() > 0 else 1.08
        c = self.crop.center()
        w = self.crop.width() * factor
        h = w / CROP_ASPECT
        self.crop = self._clamp(QRectF(c.x() - w / 2, c.y() - h / 2, w, h))
        self.update()
        self.changed.emit()


class CoverEditor(QDialog):
    _rendered = Signal(int, int, QImage)  # 請求序號, 頁序, 圖（從背景執行緒送回主執行緒）

    def __init__(self, library: Library, book: Book, render_client, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("更換封面：{title}", title=book.title))
        self.library = library
        self.book = book
        self.client = render_client
        self._req = 0
        self._result: QImage | None = None
        self._page_images: dict[int, QImage] = {}
        self._rendered.connect(self._on_rendered)
        # 輸入停下 0.22 秒才重畫預覽（分頁建構時就會用到，所以要最先建立）
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(220)
        self._debounce.timeout.connect(self._refresh)

        modes = QHBoxLayout()
        self.group = QButtonGroup(self)
        for i, label in enumerate([tr("第一頁"), tr("書中某頁"), tr("圖片"), tr("布面書皮")]):
            rb = QRadioButton(label)
            self.group.addButton(rb, i)
            modes.addWidget(rb)
        modes.addStretch(1)
        self.stack = QStackedWidget()
        self.stack.addWidget(QLabel(tr("用 PDF 的第一頁當封面（匯入時的預設）。")))
        self.stack.addWidget(self._build_page_tab())
        self.stack.addWidget(self._build_image_tab())
        self.stack.addWidget(self._build_cloth_tab())
        self.preview = CoverPreview()

        body = QHBoxLayout()
        left = QVBoxLayout()
        left.addLayout(modes)
        left.addWidget(self.stack, 1)
        body.addLayout(left, 3)
        body.addWidget(self.preview, 2)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("套用"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("取消"))
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addLayout(body, 1)
        root.addWidget(buttons)
        self.resize(820, 520)

        self.group.idToggled.connect(lambda i, on: on and self._mode_changed(i))
        start = {"auto": 0, "page": 1, "image": 2, "cloth": 3}.get(book.cover_kind, 0)
        if start == 2:
            start = 0  # 原圖沒有保存，重新選
        self.group.button(start).setChecked(True)

    # ---- 分頁 -----------------------------------------------------------
    def _build_page_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, max(1, self.book.page_count))
        self.page_spin.setValue(int(self.book.cover_meta.get("page", 0)) + 1)
        self.page_spin.valueChanged.connect(lambda _v: self._debounce.start())
        form.addRow(tr("檔案第幾頁："), self.page_spin)
        form.addRow(QLabel(tr("提示：掃描版課本的真正封面常在第 1–3 頁。")))
        return w

    def _build_image_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        pick = QPushButton(tr("選擇圖片…"))
        pick.clicked.connect(self._pick_image)
        self.crop = CropView()
        self.crop.changed.connect(self._debounce.start)
        lay.addWidget(pick, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.crop, 1)
        lay.addWidget(QLabel(tr("拖曳框框移動，滾輪或拖右下角圓點縮放。")))
        return w

    def _build_cloth_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        meta = self.book.cover_meta if self.book.cover_kind == "cloth" else {}
        self.cloth_title = QLineEdit(meta.get("title", self.book.title))
        self.cloth_author = QLineEdit(meta.get("author", self.book.author))
        self.cloth_color = meta.get("color", skin.CLOTH_COLORS[0])
        for edit in (self.cloth_title, self.cloth_author):
            edit.textChanged.connect(lambda _t: self._debounce.start())
        swatches = QHBoxLayout()
        self._swatch_buttons = []
        for color in skin.CLOTH_COLORS:
            b = QPushButton()
            b.setFixedSize(QSize(34, 34))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=color: self._set_cloth_color(c))
            self._swatch_buttons.append((b, color))
            swatches.addWidget(b)
        swatches.addStretch(1)
        self._style_swatches()
        form.addRow(tr("書名："), self.cloth_title)
        form.addRow(tr("作者："), self.cloth_author)
        form.addRow(tr("顏色："), swatches)
        return w

    def _style_swatches(self) -> None:
        for b, color in self._swatch_buttons:
            border = "3px solid #E2B84C" if color == self.cloth_color else "1px solid #555"
            b.setStyleSheet(f"QPushButton{{background:{color}; border:{border}; border-radius:6px;}}")

    def _set_cloth_color(self, color: str) -> None:
        self.cloth_color = color
        self._style_swatches()
        self._refresh()

    def _pick_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("選擇封面圖片"), str(Path.home() / "Pictures"),
                                              tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp)"))
        if path:
            img = QImage(path)
            if img.isNull():
                self.preview.set_image(None, tr("無法讀取這張圖片"))
                return
            self.crop.set_image(img)

    # ---- 預覽 -----------------------------------------------------------
    def _mode_changed(self, mode: int) -> None:
        self.stack.setCurrentIndex(mode)
        self._refresh()

    def _refresh(self) -> None:
        mode = self.group.checkedId()
        if mode in (0, 1):
            page = 0 if mode == 0 else self.page_spin.value() - 1
            if page in self._page_images:
                self._set_result(self._page_images[page])
            else:
                self._set_result(None, tr("渲染中…"))
                self._render_async(page)
        elif mode == 2:
            img = self.crop.result()
            self._set_result(img, "" if img else tr("還沒選圖片"))
        else:
            self._set_result(skin.cloth_cover(self.cloth_title.text().strip(), self.cloth_author.text().strip(),
                                              self.cloth_color))

    def _set_result(self, img: QImage | None, message: str = "") -> None:
        self._result = img
        self.preview.set_image(img, message)

    def _render_async(self, page: int) -> None:
        self._req += 1
        req = self._req

        def work():
            try:
                img = render_page_image(self.client, self.book.file_path, page)
            except Exception:
                img = QImage()
            try:
                self._rendered.emit(req, page, img)
            except RuntimeError:
                pass  # 對話框已經關掉

        threading.Thread(target=work, daemon=True, name="notex-cover-render").start()

    def _on_rendered(self, req: int, page: int, img: QImage) -> None:
        if not img.isNull():
            self._page_images[page] = img
        # 只在「目前模式還是頁面封面、而且要的正是這頁」時才顯示；否則晚到的結果會蓋掉布面書皮或圖片
        mode = self.group.checkedId()
        wanted = 0 if mode == 0 else (self.page_spin.value() - 1 if mode == 1 else None)
        if req == self._req and page == wanted:
            self._set_result(img if not img.isNull() else None, "" if not img.isNull() else tr("這頁渲染失敗"))

    # ---- 套用 -----------------------------------------------------------
    def _current_image(self, mode: int) -> QImage | None:
        """依目前欄位算出封面。預覽有 0.22 秒防抖，直接用 self._result 可能是舊的（剛打完字就按套用）。"""
        if mode == 0:
            return self._page_images.get(0)
        if mode == 1:
            return self._page_images.get(self.page_spin.value() - 1)
        if mode == 2:
            return self.crop.result()
        return skin.cloth_cover(self.cloth_title.text().strip(), self.cloth_author.text().strip(), self.cloth_color)

    def _apply(self) -> None:
        mode = self.group.checkedId()
        image = self._current_image(mode)
        if image is None or image.isNull():
            self.preview.set_image(None, tr("頁面還在渲染，請稍候再按套用"))
            return
        self._result = image
        kind, meta = {
            0: ("auto", {}),
            1: ("page", {"page": self.page_spin.value() - 1}),
            2: ("image", {}),
            3: ("cloth", {"title": self.cloth_title.text().strip(), "author": self.cloth_author.text().strip(),
                          "color": self.cloth_color}),
        }[mode]
        save_cover(self.book, self._result)
        self.library.cover_changed(self.book.id, kind, meta)
        self.accept()

    def result_image(self) -> QImage | None:
        return self._result
