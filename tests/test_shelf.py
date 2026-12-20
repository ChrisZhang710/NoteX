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


def _act(menu, text):
    """選單裡文字開頭是 text 的項目（書櫃項目後面有 \\t 本數）。"""
    for a in menu.actions():
        if a.text().split("\t")[0].removesuffix("  ✓") == text:
            return a
        if a.menu():
            found = _act(a.menu(), text)
            if found:
                return found
    raise AssertionError(f"選單沒有「{text}」：{[a.text() for a in menu.actions()]}")


def test_color_tags_and_filter(window, lib):
    ids = {b.title: b.id for b in lib.books()}
    _act(window.build_context_menu(ids["書1"]), "紅色").trigger()  # 右鍵 → 顏色標籤 → 紅色
    assert _act(window.build_context_menu(ids["書1"]), "紅色").text().endswith("✓")
    window._set_color(ids["書3"], "blue")
    window._set_color(ids["書0"], "red")
    assert lib.get(ids["書1"]).color == "red"
    window.color_filter.set_selected({"red"})
    assert shown(window) == ["書0", "書1"]
    window.view.grab()  # 書背色帶、書名前的圓點畫得出來
    window.color_filter.set_selected({"red", "blue"})
    assert shown(window) == ["書0", "書1", "書3"]
    window.color_filter.set_selected({"green"})
    assert shown(window) == [] and "綠色" in window.view.empty_hint
    window.search.setText("書")  # 搜尋也套用顏色篩選
    assert shown(window) == []
    window.search.clear()
    _act(window.build_view_menu(), "顯示全部顏色").trigger()
    assert window.colors == set() and len(shown(window)) == 5
    _act(window.build_context_menu(ids["書1"]), "沒有顏色").trigger()
    assert lib.get(ids["書1"]).color == ""
    # 點圓點：第一顆是黃色
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    window.color_filter.resize(window.color_filter.sizeHint())
    QTest.mouseClick(window.color_filter, Qt.MouseButton.LeftButton, pos=QPoint(14, 16))
    assert window.colors == {"yellow"}
    QTest.mouseClick(window.color_filter, Qt.MouseButton.LeftButton, pos=QPoint(14, 16))
    assert window.colors == set()


def test_sort_menu_and_list(window, lib):
    ids = {b.title: b.id for b in lib.books()}
    lib.record_reading(ids["書2"], "p0", 0.3)
    window.reload()
    assert [s.book.title for s in window.view.slots][0] == "書2"  # 預設：最後開啟的在最前面
    _act(window.build_view_menu(), "書名").trigger()
    assert [s.book.title for s in window.view.slots] == [f"書{i}" for i in range(5)]
    _act(window.build_view_menu(), "降冪（Z → A）").trigger()
    assert [s.book.title for s in window.view.slots] == [f"書{i}" for i in range(4, -1, -1)]
    assert (lib.setting("shelf_order"), lib.setting("shelf_desc")) == ("title", True)
    window._toggle_list(True)
    rows = window.list
    assert [rows.topLevelItem(i).text(0) for i in range(5)] == [f"書{i}" for i in range(4, -1, -1)]
    _act(window.build_view_menu(), "加入時間").trigger()  # 換排序方式：方向回到新的在前
    assert window.descending is True and rows.sortColumn() == 5
    window._toggle_list(False)


def test_shelves_menu_add_rename_delete(window, lib, monkeypatch):
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    answers = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (answers.pop(0), True))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton",
                        lambda self: next(b for b in self.buttons() if b.text() == "刪除書櫃"))
    assert not _act(window.build_shelves_menu(), "刪除這個書櫃…").isEnabled()  # 預設書櫃不能刪
    answers.append("生物")
    _act(window.build_shelves_menu(), "＋ 新增書櫃…").trigger()
    assert window.shelf == "生物" and shown(window) == [] and "生物" in window.view.empty_hint
    assert "生物" in window.btn_title.text()
    answers.append("生物")  # 重複的名稱：不建、留在原地
    window.new_shelf()
    assert lib.shelves() == ["我的書櫃", "生物"]
    book = next(b for b in lib.books() if b.title == "書1")
    window._move(book.id, "生物")
    assert shown(window) == ["書1"]
    assert _act(window.build_shelves_menu(), "生物").text().endswith("\t1")
    answers.append("生物學")
    _act(window.build_shelves_menu(), "重新命名這個書櫃…").trigger()
    assert window.shelf == "生物學" and lib.get(book.id).shelf == "生物學"
    _act(window.build_shelves_menu(), "全部書櫃").trigger()
    assert window.shelf is None and len(shown(window)) == 5 and window.bar.title == "全部書櫃"
    window._switch_shelf("生物學")
    window.delete_shelf()
    assert window.shelf == "我的書櫃" and lib.get(book.id).shelf == "我的書櫃" and lib.shelves() == ["我的書櫃"]
    window._switch_shelf("我的書櫃")


def test_shelf_settings_remembered(app, lib):
    from PySide6.QtCore import QObject, Signal

    from notex.ui.shelf import ShelfWindow

    class FakeImporter(QObject):
        started = Signal(str)
        finished = Signal(str)
        failed = Signal(str, str)
        duplicate = Signal(str, str)

    lib.add_shelf("論文")
    w = ShelfWindow(lib, FakeImporter(), None)
    w._switch_shelf("論文")
    w._set_order("title")
    w._set_descending(True)
    w.color_filter.set_selected({"red"})
    w.deleteLater()
    again = ShelfWindow(lib, FakeImporter(), None)
    assert (again.shelf, again.order, again.descending, again.colors) == ("論文", "title", True, set())
    lib.delete_shelf("論文")
    again.reload()  # 記住的書櫃被刪了：回到預設書櫃
    assert again.shelf == "我的書櫃"
    again.deleteLater()
