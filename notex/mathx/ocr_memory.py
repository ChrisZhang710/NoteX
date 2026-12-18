"""手寫辨識「用了會變準」：記住使用者每次送出的辨識結果，之後重排候選（D36）。不 import Qt。

兩種記憶，都只存在使用者自己的書庫（ocr_memory 資料表，library.py schema v9），不上傳：
1. 同一份筆跡：模型 encoder 對這張圖的特徵向量（平均後正規化，384 維，存 float16）＋最後用的 LaTeX。
   之後辨識的圖幾乎一樣（cos ≥ NEAR，例如書頁上同一段手寫再圈一次），就把那時用的答案放第一。
   限制：同一個式子「重寫一次」的特徵差很多（模擬手寫：同式子相似度中位數 0.92、不同式子最高到 0.98，
   tools/ocr_memory_calibrate.py），所以認不出「寫法很像」，只認得出「同一份」。適應使用者寫法主要靠第 2 種。
2. 改法：模型第一名 → 使用者最後用的，逐 token 比對找出被改的片段（例如 `\\bar{5}` → `5`、`C` → `\\subset`）。
   同一種改法出現 RULE_MIN 次以上、而且比「沒改直接用」的次數多，之後候選裡有那個片段就多產生一個改好的候選，排在原本那個前面。

和誰互動：hw_panel、formula_dialog 送出計算時呼叫 `remember`；formula_ocr.recognize_png 辨識完呼叫 `rerank`。
記憶最多 MAX_ROWS 筆，超過刪最舊的。存的 PNG 與筆跡是為了之後拿使用者自己的字再微調模型（training/README.md）。
"""

from __future__ import annotations

import difflib
import json
import re
import threading
import time
from collections import Counter

import numpy as np

NEAR = 0.995          # 特徵向量 cos 相似度門檻：只認「同一份筆跡再辨識一次」（見模組說明）
RULE_MIN = 2          # 同一種改法至少出現幾次才自動套用
MAX_FRAGMENT = 6      # 改法片段最多幾個 token（太長的多半是整個重寫，不是固定的認錯）
MAX_ROWS = 1000

_TOKEN = re.compile(r"\\[a-zA-Z]+|\\.|\S")


def tokens(tex: str) -> list[str]:
    return _TOKEN.findall(tex)


def fixes(wrong: str, right: str) -> list[tuple[str, str]]:
    """模型給的 wrong 被改成 right：回傳被改的片段 [(錯的, 對的)]（token 用空白隔開）。

    相鄰的修改中間只隔 1–2 個沒改的 token 時合成一段（`\\bar{5}` → `5` 是刪掉 `\\bar {` 和 `}` 兩處）。
    """
    a, b = tokens(wrong), tokens(right)
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    if matcher.ratio() < 0.5 and min(len(a), len(b)) > 3:   # 長式子大半都改了：是整個重寫，不是固定的認錯
        return []
    ops = matcher.get_opcodes()
    groups: list[list[int]] = []
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        if groups and i1 - groups[-1][1] <= 2 and j1 - groups[-1][3] <= 2:
            groups[-1][1], groups[-1][3] = i2, j2
        else:
            groups.append([i1, i2, j1, j2])
    out = []
    for i1, i2, j1, j2 in groups:
        if i1 == i2:                     # 純插入：帶上前一個 token 當錨點
            if i1 == 0:
                continue
            i1, j1 = i1 - 1, j1 - 1
        if i2 - i1 > MAX_FRAGMENT or j2 - j1 > MAX_FRAGMENT:
            continue
        out.append((" ".join(a[i1:i2]), " ".join(b[j1:j2])))
    return out


def _replace_tokens(tex: str, wrong: str, right: str) -> str | None:
    """把 tex 裡（以 token 為單位）所有 wrong 換成 right；沒有出現回傳 None。"""
    t, w = tokens(tex), wrong.split(" ")
    out, i, hit = [], 0, False
    while i < len(t):
        if t[i:i + len(w)] == w:
            out.extend(right.split(" ") if right else [])
            i += len(w)
            hit = True
        else:
            out.append(t[i])
            i += 1
    return join_tokens(out) if hit else None


def join_tokens(toks: list[str]) -> str:
    """token 接回字串：指令後面接字母要空一格（\\times x），其他直接接。"""
    s, prev = "", ""
    for tok in toks:
        if re.fullmatch(r"\\[a-zA-Z]+", prev) and tok[:1].isalpha():
            s += " "
        s += tok
        prev = tok
    return s


class OcrMemory:
    """記憶的內容（從書庫讀進來，numpy 陣列給 rerank 用）。rerank 可以在背景執行緒呼叫。"""

    def __init__(self, library=None):
        self.library = library
        self._lock = threading.Lock()
        self.vectors = np.zeros((0, 384), np.float32)
        self.answers: list[str] = []
        self.fix_count: Counter = Counter()     # (錯, 對) → 改了幾次
        self.keep_count: Counter = Counter()    # 錯的片段 → 沒改直接用了幾次
        if library is not None:
            self.reload()

    # ---- 讀寫書庫 ---------------------------------------------------------------
    def reload(self) -> None:
        with self.library._lock:
            rows = self.library._db.execute("SELECT vector, top, tex FROM ocr_memory ORDER BY created_at").fetchall()
        vecs, answers, fix_count, keep_count = [], [], Counter(), Counter()
        for blob, top, tex in rows:
            if blob:
                vecs.append(np.frombuffer(blob, np.float16).astype(np.float32))
                answers.append(tex)
            self._count(top, tex, fix_count, keep_count)
        with self._lock:
            self.vectors = np.stack(vecs) if vecs else np.zeros((0, 384), np.float32)
            self.answers, self.fix_count, self.keep_count = answers, fix_count, keep_count

    @staticmethod
    def _count(top: str, tex: str, fix_count: Counter, keep_count: Counter) -> None:
        if not top:
            return
        if top == tex:
            for frag in {f for f, _ in _known_fragments(fix_count) if f and f in " ".join(tokens(tex))}:
                keep_count[frag] += 1
        else:
            for pair in fixes(top, tex):
                fix_count[pair] += 1

    def remember(self, vector: np.ndarray | None, top: str, tex: str, png: bytes = b"", ink: str = "") -> None:
        """使用者送出了 tex（模型第一名是 top）。vector 是 formula_ocr.embedding 的結果，沒有也可以。"""
        tex, top = tex.strip(), (top or "").strip()
        if not tex:
            return
        blob = vector.astype(np.float16).tobytes() if vector is not None else None
        if self.library is not None:
            with self.library._lock:
                db = self.library._db
                db.execute("INSERT INTO ocr_memory(created_at, vector, top, tex, png, ink) VALUES (?,?,?,?,?,?)",
                           (time.time(), blob, top, tex, png, ink))
                db.execute("DELETE FROM ocr_memory WHERE rowid NOT IN "
                           "(SELECT rowid FROM ocr_memory ORDER BY created_at DESC LIMIT ?)", (MAX_ROWS,))
                db.commit()
        with self._lock:
            if vector is not None:
                self.vectors = np.vstack([self.vectors, vector.astype(np.float16).astype(np.float32)[None]])
                self.answers.append(tex)
            self._count(top, tex, self.fix_count, self.keep_count)

    def clear(self) -> None:
        if self.library is not None:
            with self.library._lock:
                self.library._db.execute("DELETE FROM ocr_memory")
                self.library._db.commit()
        with self._lock:
            self.vectors, self.answers = np.zeros((0, 384), np.float32), []
            self.fix_count, self.keep_count = Counter(), Counter()

    def size(self) -> int:
        with self._lock:
            return len(self.answers) + sum(self.fix_count.values())

    # ---- 用記憶重排 ---------------------------------------------------------------
    def rules(self) -> list[tuple[str, str, int]]:
        """目前會自動套用的改法 [(錯, 對, 次數)]，次數多的在前。"""
        with self._lock:
            return sorted(((w, r, n) for (w, r), n in self.fix_count.items()
                           if n >= RULE_MIN and n > self.keep_count.get(w, 0) and w),
                          key=lambda x: -x[2])

    def rerank(self, cands: list[str], vector: np.ndarray | None) -> list[str]:
        out = list(cands)
        # 2. 改法：在原本的候選前面插入改好的版本
        for wrong, right, _ in self.rules():
            new = []
            for c in out:
                fixed = _replace_tokens(c, wrong, right)
                if fixed is not None:      # 已經在候選裡也要提到原本那個前面（最後去重留第一次出現的）
                    new.append(fixed)
                new.append(c)
            out = new
        # 1. 很像的筆跡：那時用的答案放第一
        if vector is not None:
            with self._lock:
                vecs, answers = self.vectors, list(self.answers)
            if len(answers):
                sims = vecs @ vector
                best = int(np.argmax(sims))
                if sims[best] >= NEAR:
                    tex = answers[best]
                    out = [tex] + [c for c in out if c != tex]
        seen, uniq = set(), []
        for c in out:
            if c not in seen:
                seen.add(c)
                uniq.append(c)
        return uniq


def _known_fragments(fix_count: Counter):
    return list(fix_count.keys())


def ink_json(strokes) -> str:
    """筆跡存成 JSON（之後微調用）：[[x, y, x, y, …], …]，座標取到小數一位。"""
    return json.dumps([[round(v, 1) for p in s for v in p] for s in strokes], separators=(",", ":"))


_shared: dict[int, OcrMemory] = {}


def for_library(library) -> OcrMemory:
    """同一個書庫共用一份記憶（手寫計算板、確認小窗都用這個）。"""
    mem = _shared.get(id(library))
    if mem is None or mem.library is not library:
        mem = _shared[id(library)] = OcrMemory(library)
    return mem


def learn(library, png: bytes, tex: str, strokes=None) -> None:
    """使用者送出了 tex：png 是剛才辨識的圖（沒辨識過、直接打字的不記）。"""
    from .formula_ocr import vector_of

    global _last_learned
    vector, top = vector_of(png)
    if not top or library.setting("ocr_learn", True) is False:
        return
    key = (hash(png), tex.strip())
    if key == _last_learned:      # 同一張圖先算再貼：只記一次
        return
    _last_learned = key
    for_library(library).remember(vector, top, tex, png, ink_json(strokes) if strokes else "")


_last_learned: tuple[int, str] | None = None
