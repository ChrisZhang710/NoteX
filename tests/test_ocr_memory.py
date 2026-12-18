"""手寫辨識的修正記憶（mathx/ocr_memory.py）：改法擷取、規則何時生效、很像的筆跡、存進書庫。"""

import numpy as np

from notex.core.library import Library
from notex.mathx import ocr_memory
from notex.mathx.ocr_memory import OcrMemory, fixes


def test_fixes_finds_changed_fragment():
    assert fixes(r"2\bar{5}", "25") == [(r"\bar { 5 }", "5")]
    assert fixes("ACB", r"A\subset B") == [("C", r"\subset")]
    assert fixes(r"\times\subset A", r"x\subset A") == [(r"\times", "x")]
    assert fixes("5+2=7", "5+2=7") == []
    # 整個重寫的不算「固定的認錯」
    assert fixes(r"\int_{0}^{1}xdx", r"\sum_{n=1}^{\infty}\frac{1}{n^{2}}") == []


def test_rule_needs_repeats_and_beats_keeps():
    m = OcrMemory()
    m.remember(None, r"2\bar{5}", "25")
    assert m.rerank([r"2\bar{5}", "2^{5}"], None) == [r"2\bar{5}", "2^{5}"]      # 改過一次還不算
    m.remember(None, r"\bar{5}+1", "5+1")
    assert m.rerank([r"7\bar{5}", "75"], None)[0] == "75"                         # 兩次：自動改
    assert m.rerank([r"3\bar{5}"], None) == ["35", r"3\bar{5}"]                   # 原本的留在後面
    # 使用者真的要 \bar{5}（沒改直接用）比改的次數多：規則失效
    for _ in range(3):
        m.remember(None, r"\bar{5}", r"\bar{5}")
    assert m.rerank([r"\bar{5}"], None) == [r"\bar{5}"]


def test_subset_rule_and_spacing():
    m = OcrMemory()
    m.remember(None, "ACB", r"A\subset B")
    m.remember(None, "XCY", r"X\subset Y")
    got = m.rerank(["PCQ", "PcQ"], None)
    assert got[0] == r"P\subset Q" and "PCQ" in got
    m2 = OcrMemory()
    for _ in range(2):
        m2.remember(None, r"\times=5", "x=5")
    assert m2.rerank([r"2\times y"], None)[0] == "2x y" or m2.rerank([r"2\times y"], None)[0] == "2xy"


def test_near_vector_puts_old_answer_first():
    m = OcrMemory()
    v = np.random.default_rng(1).normal(size=384).astype(np.float32)
    v /= np.linalg.norm(v)
    m.remember(v, r"\bar{D}", "5")
    near = v + np.random.default_rng(2).normal(size=384).astype(np.float32) * 0.005
    near /= np.linalg.norm(near)
    assert m.rerank([r"\bar{D}", r"\nabla"], near)[0] == "5"
    far = np.random.default_rng(3).normal(size=384).astype(np.float32)
    far /= np.linalg.norm(far)
    assert m.rerank([r"\bar{D}", r"\nabla"], far)[0] == r"\bar{D}"


def test_saved_in_library_and_capped(tmp_path, monkeypatch):
    lib = Library(tmp_path / "lib")
    m = ocr_memory.for_library(lib)
    v = np.ones(384, np.float32) / np.sqrt(384)
    m.remember(v, r"2\bar{5}", "25", b"png", ocr_memory.ink_json([[(1.0, 2.0), (3.0, 4.0)]]))
    m.remember(None, r"\bar{5}", "5")
    again = OcrMemory(lib)                       # 重開程式：從書庫讀回來
    assert again.answers == ["25"] and again.vectors.shape == (1, 384)
    assert again.rules() == [(r"\bar { 5 }", "5", 2)]
    row = lib._db.execute("SELECT png, ink FROM ocr_memory WHERE tex='25'").fetchone()
    assert row[0] == b"png" and row[1] == "[[1.0,2.0,3.0,4.0]]"
    monkeypatch.setattr(ocr_memory, "MAX_ROWS", 3)
    for i in range(5):
        m.remember(None, "a", f"b{i}")
    assert lib._db.execute("SELECT COUNT(*) FROM ocr_memory").fetchone()[0] == 3
    m.clear()
    assert OcrMemory(lib).size() == 0
    lib.close()


def test_learn_uses_last_recognition(tmp_path, monkeypatch):
    """learn 只記「剛辨識過的那張圖」，同一張圖先算再貼只記一次；設定關掉就不記。"""
    from notex.mathx import formula_ocr

    lib = Library(tmp_path / "lib")
    monkeypatch.setattr(ocr_memory, "_last_learned", None)
    monkeypatch.setattr(formula_ocr, "_last", None)
    ocr_memory.learn(lib, b"img", "5")                           # 沒辨識過：不記
    count = lambda: lib._db.execute("SELECT COUNT(*) FROM ocr_memory").fetchone()[0]  # noqa: E731
    assert count() == 0
    import hashlib

    monkeypatch.setattr(formula_ocr, "_last", (hashlib.sha1(b"img").hexdigest(), None, r"\bar{5}"))
    ocr_memory.learn(lib, b"img", "5")
    ocr_memory.learn(lib, b"img", "5")
    assert count() == 1
    lib.set_setting("ocr_learn", False)
    ocr_memory.learn(lib, b"img", "6")
    assert count() == 1
    lib.close()


def test_rank_rewrites_common_misreads():
    """不用訓練的補救（formula_ocr.REWRITES）：數字上橫線、開頭的 ×、大寫中間的 C、\\5。"""
    from notex.mathx.formula_ocr import rank

    assert rank({r"2\bar{5}": -0.1, "2^{5}": -0.3})[0] == "25"
    assert rank({r"\times=5": -0.1})[0] == "x=5"
    assert rank({r"f(\times)": -0.1})[0] == "f(x)"
    assert rank({r"3\times4": -0.1}) == [r"3\times4"]                  # 真的乘號不動
    got = rank({"ACB": -0.1})
    assert got[0] == "ACB" and r"A\subset B" in got[:3]                # ⊂ 只補進候選，不搶第一（也可能是矩陣乘法）
    assert rank({r"\5": -0.05, "5": -0.3})[0] == "5"
