"""書櫃畫面與封面編輯器（無視窗模式）。

注意：offscreen 模式在 Windows 上沒有字型，文字會畫成方塊；這裡只檢查版面與行為，
外觀請用 spikes/shelf_preview.py 在真視窗截圖確認。
"""

import time

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from notex.core.library import Library


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def lib(tmp_path):
    library = Library(tmp_path / "lib")
    for i in range(5):
        p = tmp_path / f"書{i}.pdf"
        p.write_bytes(b"%PDF fake " + bytes([i]))
        book = library.add_file(p)
        if i < 4:
            img = QImage(300, 400, QImage.Format.Format_RGB32)
            img.fill(0x336699 + i * 0x101010)
            img.save(str(book.cover_path))
            library.finish_import(book.id, 10)
    yield library
    library.close()


def test_shelf_layout_and_hit_test(app, lib):
    from notex.ui.shelf import BOOK_H, SLOT_W, ShelfView

    view = ShelfView()
    view.resize(SLOT_W * 3 + 100, 700)
    view.set_books(lib.books())
    assert view.per_row() == 3
    assert len(view.slots) == 5
    # 第 4 本換到第二層
    assert view.slots[3].rect.top() > view.slots[0].rect.bottom()
    assert all(abs(s.rect.height() - BOOK_H) < 1e-6 for s in view.slots)
    first = view.slots[0]
    assert view.book_at(first.rect.center()).id == first.book.id
    assert view.book_at(QPointF(2, 2)) is None
    img = view.grab()
    assert not img.isNull()


def test_shelf_signals_and_edit_mode(app, lib):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent

    from notex.ui.shelf import ShelfView

    view = ShelfView()
    view.resize(900, 700)
    view.set_books(lib.books())
    opened, deleted = [], []
    view.openRequested.connect(opened.append)
    view.deleteRequested.connect(deleted.append)

    def click(pos: QPointF):
        ev = QMouseEvent(QEvent.Type.MouseButtonRelease, pos, view.mapToGlobal(pos.toPoint()),
                         Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        view.mouseReleaseEvent(ev)

    slot = view.slots[1]
    click(slot.rect.center())
    assert opened == [slot.book.id]
    view.set_editing(True)
    assert view._anim.isActive()  # 抖動動畫
    click(slot.rect.center())  # 編輯模式點書本不會打開
    assert opened == [slot.book.id]
    click(view._badge_center(slot.rect))
    assert deleted == [slot.book.id]
    view.grab()  # 編輯模式的繪製不能出錯（曾經因 QPen 關鍵字參數而當掉）
    view.set_editing(False)


def test_placeholder_for_importing_book(app, lib):
    from notex.ui.shelf import ShelfView

    view = ShelfView()
    view.resize(900, 700)
    view.set_books(lib.books())
    importing = [b for b in view.books if b.status == "importing"]
    assert len(importing) == 1
    assert view._anim.isActive()  # 匯入中的「…」動畫
    assert not view.grab().isNull()


def test_cloth_cover_applies(app, lib):
    from notex.ui.cover_editor import CoverEditor

    book = next(b for b in lib.books() if b.status == "ready")
    dlg = CoverEditor(lib, book, render_client=None)
    dlg.group.button(3).setChecked(True)
    dlg.cloth_title.setText("訊號與系統")
    dlg._set_cloth_color("#7A2430")
    dlg._apply()
    updated = lib.get(book.id)
    assert updated.cover_kind == "cloth"
    assert updated.cover_meta == {"title": "訊號與系統", "author": updated.author, "color": "#7A2430"}
    assert updated.cover_rev == book.cover_rev + 1
    cover = QImage(str(updated.cover_path))
    assert cover.width() == 540 and cover.height() == 720


def test_crop_keeps_aspect(app):
    from notex.ui.cover_editor import CROP_ASPECT, CropView

    crop = CropView()
    crop.resize(400, 400)
    img = QImage(1600, 900, QImage.Format.Format_RGB32)
    img.fill(0xffffff)
    crop.set_image(img)
    out = crop.result()
    assert abs(out.width() / out.height() - CROP_ASPECT) < 0.01
    assert out.height() == 900  # 寬圖：以高度為準取最大範圍


def test_skin_photo_textures(app):
    """內建的 CC0 照片材質（notex/resources/textures）都讀得到。"""
    from notex.ui import skin

    skin.texture.cache_clear()
    for name in ("wood", "plank", "linen", "leather"):
        img = skin.texture(name)
        assert not img.isNull() and img.width() >= 512 and img.height() >= 512, name


def test_skin_textures_fallback_cached(app, tmp_path, monkeypatch):
    """找不到照片材質時退回程式產生，第二次從 PNG 快取讀。"""
    from notex.ui import skin

    monkeypatch.setattr(skin, "resource_dir", lambda: tmp_path / "no_resources")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    skin.texture.cache_clear()
    try:
        t0 = time.perf_counter()
        wood = skin.texture("wood")
        assert wood.width() == 1024 and wood.height() == 512
        assert list((tmp_path / "NoteX" / "skin").glob("wood_v*.png"))
        skin.texture.cache_clear()
        again = skin.texture("wood")
        assert again.size() == wood.size()
        assert time.perf_counter() - t0 < 10
    finally:
        skin.texture.cache_clear()  # 別讓後面的測試拿到產生的材質


@pytest.fixture
def window(app, lib):
    from PySide6.QtCore import QObject, Signal

    from notex.ui.shelf import ShelfWindow

    class FakeImporter(QObject):
        started = Signal(str)
        finished = Signal(str)
        failed = Signal(str, str)
        duplicate = Signal(str, str)

    w = ShelfWindow(lib, FakeImporter(), None)
    yield w
    w.deleteLater()


def shown(w):
    return sorted(s.book.title for s in w.view.slots)


def test_search_covers_all_shelves(window, lib):
    lib.move_to_shelf(next(b for b in lib.books() if b.title == "書3").id, "大二上")
    window.reload()
    assert "書3" not in shown(window)
    window.search.setText("書3")
    assert shown(window) == ["書3"]
    window.search.setText("沒有這本")
    assert shown(window) == [] and "沒有這本" in window.view.empty_hint
    window.search.clear()
    assert window.bar.title == window.shelf


def test_restore_from_menu(window, lib):
    book = next(b for b in lib.books() if b.title == "書2")
    folder = lib.delete(book.id)
    window.reload()
    assert "書2" not in shown(window)
    window._restore(folder)
    assert "書2" in shown(window)
    window._restore(folder)  # 資料夾已經不在：提示失敗，不當掉


def test_export_from_menu_refuses_library_folder(window, lib, monkeypatch, tmp_path):
    """匯出位置選在書庫裡（可能蓋掉原檔）要擋下來；選取消什麼都不做。"""
    from PySide6.QtWidgets import QFileDialog

    book = next(b for b in lib.books() if b.title == "書1")
    asked = []

    def pick(path):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (asked.append(a[2]), (path, ""))[1])
        window.export_pdf(book.id)

    original = book.file_path.read_bytes()
    pick("")
    pick(str(book.file_path))
    assert not window.exporter.is_busy() and book.file_path.read_bytes() == original
    assert asked[0].endswith("書1（劃記）.pdf")


def test_list_view(window, lib):
    from PySide6.QtCore import Qt

    opened = []
    window.openBook.connect(opened.append)
    window._toggle_list(True)
    assert lib.setting("shelf_list") is True and not window.btn_edit.isVisibleTo(window)
    rows = window.list
    assert rows.topLevelItemCount() == 5
    rows.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    assert [rows.topLevelItem(i).text(0) for i in range(5)] == [f"書{i}" for i in range(5)]
    window.search.setText("書3")
    assert rows.topLevelItemCount() == 1
    rows.itemActivated.emit(rows.topLevelItem(0), 0)
    assert len(opened) == 1 and lib.get(opened[0]).title == "書3"
    window.search.setText("沒有這本")
    assert rows.topLevelItemCount() == 0 and "找不到" in rows.empty_hint and not rows.grab().isNull()
    window.search.clear()
    assert window.view.cover_rect(opened[0]) is None  # 清單檢視時不做開書動畫
    window._toggle_list(False)
    assert window.btn_edit.isVisibleTo(window)


def test_bundle_from_menu(window, lib, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    dest = tmp_path / "書1.notex"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(dest), ""))
    window.export_bundle(next(b for b in lib.books() if b.title == "書1").id)
    window._bundle_thread.join(10)
    assert dest.exists()
