r"""介面語言掃描：打開書櫃、閱讀器、設定、側邊面板、選單與對話框，列出「翻譯漏掉」的文字。

用法：
    .venv\Scripts\python spikes\i18n_sweep.py           # 英文介面：列出畫面上還有中文的文字
    .venv\Scripts\python spikes\i18n_sweep.py zh_TW     # 中文介面：列出整段是英文的文字（例如 Qt 內建的 Cancel）

靜態檢查（tests/test_i18n.py）只看得到 tr("字面字串")；這個看的是實際顯示出來的字，
tr(變數)、Qt 自己的按鈕、組出來的字串都抓得到。自己畫的元件（鉛筆盒、封面）要另外截圖看。
預期會列出的（不是錯）：英文介面的字型預覽、語言名稱「繁體中文」與「換成繁體中文」的提示、全形＋－；
中文介面的字型名稱、模型名稱、網址、程式碼範例、資料夾路徑。
"""
import os, re, sys, time, tempfile
from pathlib import Path


def main():
    LANG = sys.argv[1] if len(sys.argv) > 1 else "en"
    os.environ["NOTEX_LANG"] = LANG
    os.environ["NOTEX_PREFS"] = str(Path(tempfile.mkdtemp()) / "prefs.json")
    os.environ["NOTEX_DATA_DIR"] = tempfile.mkdtemp()
    sys.path.insert(0, os.getcwd())
    sys.path.insert(0, os.path.join(os.getcwd(), "tools"))
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QListWidget, QMenu,
                                   QTabBar, QTableWidget, QTreeWidget, QWidget, QDialog)

    app = QApplication([])
    from notex.ui.theme import apply_theme
    apply_theme(app)
    from notex.i18n import language
    from notex.i18n import install_qt_translations
    install_qt_translations(app)
    assert language() == LANG, language()
    from make_sample_pdf import build
    from notex.core.library import Library
    from notex.core.importer import BookImporter
    from notex.render.client import RenderClient
    from notex.ui.reader import ReaderWindow
    from notex.ui.shelf import ShelfWindow

    CJK = re.compile(r"[\u3400-\u9fff\u3001-\u3011\uff01-\uff0f\uff1a-\uff20]")
    CONTENT = re.compile(r"第 \d+ 章|一階微分|高階線性|拉氏轉換|傅立葉|設 f\(t\)|例題|習題")  # 範例書本身的內容
    hits: dict[str, set[str]] = {}


    OK_WORDS = re.compile(r"^(NoteX|AI|PDF|LaTeX|Claude|Gemini|Ollama|Llama|Python|OK|Enter|Esc|Ctrl|Shift|Alt|PageUp|"
                          r"PageDown|Tab|Home|End|English|book|pip|Delete|Del|[A-Z]|v?[0-9.]+|[a-z]+\.[a-z]+|https?:.*)$")

    def check(where, s):
        if not isinstance(s, str):
            return
        if LANG == "en":
            bad = CJK.search(s) and not CONTENT.search(s)
        else:  # 中文介面：整段沒有中文、又有英文字
            words = re.findall(r"[A-Za-z][A-Za-z']+", re.sub(r"<[^>]+>|&\w+;|\$[^$]*\$|\{[^}]*\}", " ", s))
            words = [w for w in words if not OK_WORDS.match(w)]
            bad = not CJK.search(s) and words and len(" ".join(words)) >= 3 and "QFontComboBox" not in where
        if bad:
            hits.setdefault(s.strip()[:90], set()).add(where)


    def scan_menu(m, where, seen=None):
        seen = seen if seen is not None else set()
        if id(m) in seen:
            return
        seen.add(id(m))
        check(where + ".title", m.title())
        for a in m.actions():
            check(where + ".action", a.text())
            check(where + ".tip", a.toolTip() if a.toolTip() != a.text().replace("&", "") else "")
            if a.menu():
                scan_menu(a.menu(), where + ">" + a.text()[:12], seen)


    def scan(root, label):
        for w in [root] + root.findChildren(QWidget):
            n = f"{label}/{type(w).__name__}"
            for attr in ("toolTip", "windowTitle", "placeholderText", "statusTip"):
                f = getattr(w, attr, None)
                if callable(f):
                    try:
                        check(n + "." + attr, f())
                    except TypeError:
                        pass
            if isinstance(w, (QLabel, QAbstractButton, QLineEdit)):
                check(n + ".text", w.text())
            if isinstance(w, QComboBox):
                for i in range(w.count()):
                    check(n + ".item", w.itemText(i))
            if isinstance(w, QTabBar):
                for i in range(w.count()):
                    check(n + ".tab", w.tabText(i))
            if isinstance(w, QListWidget):
                for i in range(w.count()):
                    check(n + ".row", w.item(i).text())
                    check(n + ".rowtip", w.item(i).toolTip())
            if isinstance(w, QTreeWidget):
                h = w.headerItem()
                for c in range(w.columnCount()):
                    check(n + ".head", h.text(c))
            if isinstance(w, QTableWidget):
                for c in range(w.columnCount()):
                    it = w.horizontalHeaderItem(c)
                    check(n + ".head", it.text() if it else "")
            if isinstance(w, QMenu):
                scan_menu(w, n)
            for a in w.actions():
                check(n + ".act", a.text())
                if a.menu():
                    scan_menu(a.menu(), n)


    def pump(t=0.3):
        end = time.time() + t
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)


    def wait(cond, t=20):
        end = time.time() + t
        while time.time() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        return False


    def popup(trigger, label, tries=60):
        """trigger 會跳出選單或對話框（可能是 exec 擋住）：抓到就掃描再關掉。"""
        state = {"n": 0, "done": False}

        def grab():
            w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
            if w is None:
                for top in QApplication.topLevelWidgets():
                    if isinstance(top, QDialog) and top.isVisible() and top not in before:
                        w = top
            if w is None:
                state["n"] += 1
                if state["n"] < tries:
                    QTimer.singleShot(50, grab)
                return
            pump(0.15)
            scan(w, label)
            state["done"] = True
            if isinstance(w, QMenu):
                # 子選單也打開掃
                w.close()
            elif isinstance(w, QDialog):
                w.reject()
            else:
                w.close()

        before = {t for t in QApplication.topLevelWidgets() if t.isVisible()}
        QTimer.singleShot(80, grab)
        trigger()
        wait(lambda: state["done"], 5)
        if not state["done"]:
            print("!! 沒抓到彈出的東西：", label)


    tmp = Path(tempfile.mkdtemp())
    pdf = build(tmp / "book.pdf", pages=12)
    lib = Library(tmp / "lib")
    b = lib.add_file(pdf)
    lib.finish_import(b.id, 12)
    client = RenderClient()
    importer = BookImporter(lib, client)

    # ---- 書櫃 ----
    shelf = ShelfWindow(lib, importer, client)
    shelf.resize(1200, 800)
    shelf.show()
    pump(0.5)
    scan(shelf, "shelf")
    scan_menu(shelf.build_context_menu(b.id), "shelf.context")
    scan_menu(shelf.build_view_menu(), "shelf.view")
    scan_menu(shelf.build_shelves_menu(), "shelf.shelves")
    from notex.ui.settings import open_settings
    dlg = open_settings(shelf)
    pump(0.4)
    for i in range(getattr(dlg, "pages", None).count() if hasattr(dlg, "pages") else 0):
        dlg.pages.setCurrentIndex(i)
        pump(0.1)
    scan(dlg, "settings")
    dlg.close()

    # 清單檢視
    shelf.set_list_view(True)
    pump(0.3)
    scan(shelf, "shelf.list")
    shelf.set_list_view(False)

    # ---- 閱讀器 ----
    r = ReaderWindow(lib, client)
    r.resize(1280, 860)
    r.show()
    assert r.open_book(lib.get(b.id))
    wait(lambda: r.page in r.fit_images)
    pump(0.5)
    scan(r, "reader")
    popup(r._view_menu, "reader.viewmenu")
    popup(lambda: r.show_page_menu(r.mapToGlobal(QPoint(600, 400))), "reader.pagemenu")
    popup(r.btn_page.click, "reader.btn_page")
    r.toggle_drawer(); pump(0.3); scan(r.drawer, "drawer")
    for i in range(len(r.drawer.tabs)):
        r.drawer.show_tab(i); pump(0.2); scan(r.drawer, f"drawer.tab{i}")
    r.toggle_drawer()
    r.toggle_math(); pump(0.5); scan(r.math, "math"); r.toggle_math()
    r.toggle_hw(); pump(0.5); scan(r.hw, "hw"); r.toggle_hw()
    r.toggle_ai(); pump(0.5); scan(r.ai, "ai"); r.toggle_ai()
    popup(r.open_ai_settings, "ai_settings")
    for tool in ("pen", "highlighter", "shape", "eraser", "lasso", "text", "select", "sticky"):
        r.pencil.set_tool(tool); pump(0.1); scan(r.pencil, "pencil." + tool)
    r.pencil.set_tool("pen")
    r.pencil.open_picker(); pump(0.3)
    if getattr(r.pencil, "picker", None):
        scan(r.pencil.picker, "ink_picker"); r.pencil.picker.close()
    r.pin_reference(); wait(lambda: r.refs); pump(0.3)
    ref = r.refs[0]
    scan(ref, "ref"); scan_menu(ref.build_toc_menu(), "ref.toc")
    ref.btn_dock.click(); pump(0.2); scan(ref, "ref.docked")
    # 便利貼編輯器
    from notex.core.annotations import Note
    from notex.ui.notes import NoteEditor
    ed = NoteEditor(Note.new(r.page_key(0), "sticky", 100, 100, ""), r, is_new=True)
    ed.show(); pump(0.3); scan(ed, "note_editor"); ed.reject()
    ed = NoteEditor(Note.new(r.page_key(0), "textbox", 100, 100, "x"), r)
    ed.show(); pump(0.3); scan(ed, "textbox_editor"); ed.reject()
    # 翻譯小窗
    from notex.ui.translate_popup import TranslatePopup
    tp = TranslatePopup(r)
    scan(tp, "translate_popup")

    pump(0.2)
    scan(tp, "translate_popup.loading")
    # 公式對話框
    from notex.ui.formula_dialog import FormulaDialog
    img = QImage(200, 80, QImage.Format.Format_RGB32); img.fill(0xFFFFFF)
    from notex.ui.reader import image_png
    fd = FormulaDialog(image_png(img), img, True, r.kernel, lib, None, r)
    fd.show(); pump(0.5); scan(fd, "formula_dialog"); fd.reject()
    r.close_book()
    pump(0.3)
    scan(r, "reader.closed")
    client.shutdown()

    print(f"\n{LANG}：共 {len(hits)} 段要看一下：")
    for s, where in sorted(hits.items()):
        print(f"  {s!r}  ← {', '.join(sorted(where))[:160]}")


if __name__ == '__main__':
    main()