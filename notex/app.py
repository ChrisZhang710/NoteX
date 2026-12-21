"""NoteX 主程式：主視窗 = 書櫃 ↔ 閱讀器 兩個畫面切換（QStackedWidget），點書時有開書動畫。

共用服務在 MainWindow 建立一次：Library（書庫）、RenderClient（渲染行程）、BookImporter（匯入）。

閱讀器在 notex/ui/reader.py（捲頁、縮放平移、目錄、書籤、印刷頁碼跳頁）。

命令列：python -m notex [檔案.pdf]  → 直接把檔案匯入書櫃。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QProcess, QPropertyAnimation, QRect, Qt
from PySide6.QtGui import QIcon, QPixmap, QSurfaceFormat
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QLabel, QMainWindow, QStackedWidget, QWidget

from . import APP_NAME, __version__
from .paths import resource_dir
from .core.importer import BookImporter
from .core.library import Library
from .render.client import RenderClient
from .ui.page_curl import default_surface_format
from .ui.reader import ReaderWindow
from .ui.shelf import ShelfWindow
from .paths import self_command
from .ui.settings import load_fonts
from .guide import GuideOpener, first_run
from .i18n import install_qt_translations
from .ui.theme import apply_theme

OPEN_ANIM_MS = 420


class _OpenBookOverlay(QLabel):
    """開書動畫：封面從書架上的位置放大到畫面中央，接著淡出露出閱讀器。"""

    def __init__(self, host: QWidget, pixmap: QPixmap, start: QRect, end: QRect):
        super().__init__(host)
        self.setPixmap(pixmap)
        self.setScaledContents(True)
        self.setGeometry(start)
        self.show()
        self.raise_()
        self.grow = QPropertyAnimation(self, b"geometry", self)
        self.grow.setDuration(OPEN_ANIM_MS)
        self.grow.setStartValue(start)
        self.grow.setEndValue(end)
        self.grow.setEasingCurve(QEasingCurve.Type.OutCubic)

    def fade_out(self) -> None:
        fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(fx)
        anim = QPropertyAnimation(fx, b"opacity", self)
        anim.setDuration(220)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.finished.connect(self.deleteLater)
        anim.start()


class MainWindow(QMainWindow):
    def __init__(self, library: Library | None = None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 860)
        self.setMinimumSize(640, 540)  # 再矮鉛筆盒的選項會放不下
        self.library = library or Library()
        self.client = RenderClient(self)
        self.importer = BookImporter(self.library, self.client, self)
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)
        self.shelf = ShelfWindow(self.library, self.importer, self.client)
        self.reader = ReaderWindow(self.library, self.client)  # 計算核心（KernelWorker）由閱讀器持有
        self.guide = GuideOpener(self)   # 使用說明書（notex/guide.py）
        self.stack.addWidget(self.shelf)
        self.stack.addWidget(self.reader)
        self._opening = False
        self.shelf.openBook.connect(self.open_book)
        self.reader.closed.connect(self.show_shelf)
        self.reader.exportRequested.connect(self.shelf.export_pdf)

    def open_book(self, book_id: str) -> None:
        if self._opening or self.stack.currentWidget() is self.reader:
            return  # 連點兩下或動畫還在跑：只開一次
        book = self.library.get(book_id)
        start = self.shelf.view.cover_rect(book_id)
        pixmap = QPixmap(str(book.cover_path)) if book.cover_path.exists() else QPixmap()
        if start is None or pixmap.isNull():
            self._show_reader(book_id)
            return
        top_left = self.shelf.view.mapTo(self, start.topLeft().toPoint())
        start_rect = QRect(top_left, start.size().toSize())
        area = self.centralWidget().geometry()
        h = int(area.height() - 2 * 24 - 84)  # 扣掉上下工具列，大約是閱讀器頁面的大小
        w = int(h * start.width() / start.height())
        end_rect = QRect(area.center().x() - w // 2, area.top() + 44 + 24, w, h)
        overlay = _OpenBookOverlay(self, pixmap, start_rect, end_rect)
        self._opening = True

        def finished():
            self._opening = False
            if self._show_reader(book_id):
                overlay.fade_out()
            else:
                overlay.deleteLater()

        overlay.grow.finished.connect(finished)
        overlay.grow.start()

    def _show_reader(self, book_id: str) -> bool:
        book = self.library.get(book_id)
        # 先切到閱讀器再開書：渲染解析度依閱讀器的實際大小計算，沒顯示前大小不對、字會糊
        self.stack.setCurrentWidget(self.reader)
        if self.reader.open_book(book):
            self.setWindowTitle(f"{book.title} — {APP_NAME}")
            return True
        self.stack.setCurrentWidget(self.shelf)
        return False

    def open_guide(self) -> None:
        """設定視窗的「使用說明」：打開說明書（書櫃上沒有就重新匯入）。"""
        self.guide.add(open_it=True)

    def show_shelf(self) -> None:
        self.shelf.reload()
        self.stack.setCurrentWidget(self.shelf)
        self.setWindowTitle(APP_NAME)

    def restart(self) -> None:
        """設定視窗的「立即重新啟動」（換語言）：照常關閉（存檔、結束子行程），再開一個新的 NoteX。"""
        if self.close():
            cmd = self_command()
            QProcess.startDetached(cmd[0], cmd[1:])
            QApplication.quit()

    def closeEvent(self, ev) -> None:
        self.reader.shutdown()  # 存檔、結束計算核心；要在關書庫之前
        self.shelf.exporter.shutdown()
        self.importer.shutdown()
        self.client.shutdown()
        self.library.close()
        super().closeEvent(ev)


def _set_app_user_model_id() -> None:
    """Windows 工作列依 AppUserModelID 分組並取圖示；不設的話開發模式會顯示成 python.exe 的圖示。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NoteX.Reader")
    except (AttributeError, OSError):
        pass


def run(argv: list[str]) -> int:
    QSurfaceFormat.setDefaultFormat(default_surface_format())
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    _set_app_user_model_id()
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("notex")   # Linux：工作列圖示對到 notex.desktop（Windows 不用）
    app.setApplicationVersion(__version__)
    icon = resource_dir() / "notex.ico"   # tools\build_icon.py 產生；視窗左上角與工作列都用它
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    apply_theme(app)
    install_qt_translations(app)  # Qt 內建按鈕（是／否、取消）跟著介面語言
    load_fonts()  # 設定視窗匯入的字型
    win = MainWindow()
    win.show()
    files = [a for a in argv[1:] if Path(a).suffix.lower() in (".pdf", ".epub") and Path(a).is_file()]
    first_run(win, open_it=not files)   # 第一次啟動：說明書放上書櫃（剛安裝、書櫃空的就直接打開）
    if files:
        win.shelf.import_paths(files)
    return app.exec()
