"""擬物化材質：照片材質用 ambientCG 的 CC0 素材（notex/resources/textures，見 ASSETS.md 與 tools/build_textures.py），
找不到檔案時退回程式產生（不用任何 Apple 素材），產生的結果快取成 PNG。

材質（見 docs/UI_SPEC.md 色票）：
    wood()      書櫃背板的胡桃木紋（橫向木紋，可左右上下無縫拼貼）
    plank()     層板用的較亮木紋
    linen()     閱讀器背景的深色亞麻布
    leather()   左側抽屜的棕色皮革
    cloth_cover(title, author, color)  布面燙金書皮（封面編輯器用）

繪圖小工具：paint_metal_bar()（藍灰金屬工具列）、draw_embossed_text()（白字 1 px 下陰影的浮雕字）。

快取位置 %LOCALAPPDATA%\\NoteX\\skin\\<名稱>_v<SKIN_VERSION>.png。改了產生演算法就把 SKIN_VERSION 加一，
舊快取自然失效。雜訊用固定亂數種子，所以每台電腦產生的材質都一樣。
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)

from ..paths import local_app_dir, resource_dir

SKIN_VERSION = 3

# 色票（與 UI_SPEC.md 一致）
WOOD_DARK = (0x4A, 0x2E, 0x17)
WOOD_LIGHT = (0x8B, 0x5A, 0x2B)
LINEN = (0x3B, 0x3E, 0x44)
LEATHER = (0x6B, 0x42, 0x26)
METAL_TOP = QColor("#8EA4C1")
METAL_BOTTOM = QColor("#5E7AA0")
CLOTH_COLORS = ["#2E4A7D", "#7A2430", "#2F5D45", "#4B3A63", "#3A3A3A", "#8A6A2E"]  # 深藍、酒紅、墨綠、紫、炭黑、土黃
GOLD = QColor("#D9B85C")


# ---- 雜訊 -------------------------------------------------------------------
def _value_noise(h: int, w: int, cells_y: int, cells_x: int, rng: np.random.Generator) -> np.ndarray:
    """可無縫拼貼的 value noise（0–1），格點之間用 smoothstep 插值。"""
    grid = rng.random((cells_y, cells_x))
    ys = np.arange(h) * cells_y / h
    xs = np.arange(w) * cells_x / w
    y0 = np.floor(ys).astype(int)
    x0 = np.floor(xs).astype(int)
    ty = ys - y0
    tx = xs - x0
    ty = ty * ty * (3 - 2 * ty)
    tx = tx * tx * (3 - 2 * tx)
    y1 = (y0 + 1) % cells_y
    x1 = (x0 + 1) % cells_x
    a = grid[y0][:, x0]
    b = grid[y0][:, x1]
    c = grid[y1][:, x0]
    d = grid[y1][:, x1]
    top = a + (b - a) * tx[None, :]
    bottom = c + (d - c) * tx[None, :]
    return top + (bottom - top) * ty[:, None]


def _fbm(h: int, w: int, cells_y: int, cells_x: int, octaves: int, rng: np.random.Generator) -> np.ndarray:
    total = np.zeros((h, w))
    amp, norm = 1.0, 0.0
    for i in range(octaves):
        total += amp * _value_noise(h, w, cells_y * 2 ** i, cells_x * 2 ** i, rng)
        norm += amp
        amp *= 0.5
    return total / norm


def _to_qimage(rgb: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(np.clip(rgb, 0, 255).astype(np.uint8))
    h, w, _ = arr.shape
    return QImage(arr.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def _mix(c0, c1, t: np.ndarray) -> np.ndarray:
    c0 = np.array(c0, dtype=float)
    c1 = np.array(c1, dtype=float)
    return c0 + (c1 - c0) * t[..., None]


# ---- 材質 -------------------------------------------------------------------
def _gen_wood(h: int, w: int, seed: int, dark, light, rings: float = 5.0) -> np.ndarray:
    """順著 x 方向的木紋：年輪（寬色帶）＋細纖維（很長很細的條紋）＋導管（短短的深色小線）。"""
    rng = np.random.default_rng(seed)
    wave = (_fbm(h, w, 2, 2, 3, rng) - 0.5) * h * 0.22            # 年輪的起伏，同一條紋上下彎
    rows = (np.arange(h)[:, None] + wave) % h
    cols = np.broadcast_to(np.arange(w), (h, w))

    def along(noise: np.ndarray) -> np.ndarray:                   # 讓紋理跟著年輪彎，上下仍可無縫拼貼
        return noise[rows.astype(int) % h, cols]

    phase = rows / h * rings + 0.8 * along(_fbm(h, w, 6, 2, 2, rng))
    band = (phase % 1.0) ** 1.8                                    # 一側慢慢變深、另一側突然變淺（真的年輪長這樣）
    band = np.where(phase % 1.0 > 0.93, band * (1 - (phase % 1.0 - 0.93) / 0.07), band)
    fiber = along(_fbm(h, w, h // 4, 3, 2, rng))
    streak = along(_fbm(h, w, 40, 2, 3, rng))
    pores = along((_value_noise(h, w, h // 2, 48, rng) > 0.86).astype(float))
    t = 0.18 + 0.42 * streak + 0.34 * fiber + 0.22 * (1 - band) - 0.13 * pores + rng.normal(0, 0.012, (h, w))
    return _mix(dark, light, np.clip(t, 0, 1))


def _gen_linen(h: int, w: int, seed: int, base) -> np.ndarray:
    rng = np.random.default_rng(seed)
    rows = rng.normal(0, 1, h)[:, None]                 # 每條緯線深淺不同
    cols = rng.normal(0, 1, w)[None, :]
    rows = np.convolve(np.tile(rows[:, 0], 3), [0.25, 0.5, 0.25], "same")[h:2 * h][:, None]
    cols = np.convolve(np.tile(cols[0], 3), [0.25, 0.5, 0.25], "same")[w:2 * w][None, :]
    weave = np.where((np.arange(h)[:, None] + np.arange(w)[None, :]) % 2 == 0, rows, cols)
    slub = _fbm(h, w, 6, 6, 3, rng) - 0.5               # 布料粗細不均
    v = 1 + 0.07 * weave + 0.12 * slub + rng.normal(0, 0.03, (h, w))
    return np.array(base, dtype=float)[None, None, :] * v[..., None]


def _gen_leather(h: int, w: int, seed: int, base) -> np.ndarray:
    """牛皮：細密的皺褶（雜訊的「山脊線」）圍出一顆顆小凸起，加上大範圍的深淺不均。"""
    rng = np.random.default_rng(seed)
    crease = np.minimum(np.abs(_value_noise(h, w, 64, 64, rng) - 0.5), np.abs(_value_noise(h, w, 78, 78, rng) - 0.5))
    bump = np.clip(crease / 0.16, 0, 1) ** 0.6          # 0 = 皺褶底、1 = 凸起頂
    light = np.roll(bump, 1, axis=0) - bump             # 上方打光：凸起的上緣亮、下緣暗
    mottle = _fbm(h, w, 3, 3, 4, rng) - 0.5
    v = 0.90 + 0.14 * bump - 0.30 * light + 0.28 * mottle + rng.normal(0, 0.012, (h, w))
    return np.array(base, dtype=float)[None, None, :] * v[..., None]


_GENERATORS = {
    "wood": lambda: _gen_wood(512, 1024, 11, WOOD_DARK, WOOD_LIGHT),
    "plank": lambda: _gen_wood(256, 1024, 23, (0x7A, 0x4B, 0x24), (0xC4, 0x8A, 0x4C), rings=2.0),
    "linen": lambda: _gen_linen(256, 256, 31, LINEN),
    "leather": lambda: _gen_leather(512, 512, 47, LEATHER),
}


@lru_cache(maxsize=None)
def texture(name: str) -> QImage:
    """取得材質圖（QImage，可在任何執行緒使用）。優先用內建的照片材質；沒有才產生並寫入快取。"""
    photo = resource_dir() / "textures" / f"{name}.jpg"
    if photo.exists():
        img = QImage(str(photo))
        if not img.isNull():
            return img.convertToFormat(QImage.Format.Format_RGB32)
    folder = local_app_dir() / "skin"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}_v{SKIN_VERSION}.png"
    img = QImage(str(path)) if path.exists() else QImage()
    if img.isNull():
        img = _to_qimage(_GENERATORS[name]())
        img.save(str(path), "PNG")
    return img


def brush(name: str) -> QBrush:
    """拼貼用的筆刷。需要 QGuiApplication 已建立（QPixmap 的限制）。"""
    return QBrush(QPixmap.fromImage(texture(name)))


def wood() -> QImage:
    return texture("wood")


def plank() -> QImage:
    return texture("plank")


def linen() -> QImage:
    return texture("linen")


def leather() -> QImage:
    return texture("leather")


# ---- 繪圖小工具 ---------------------------------------------------------------
def paint_metal_bar(p: QPainter, rect: QRectF) -> None:
    """iOS 早期的藍灰金屬工具列：上亮下暗漸層 + 頂部高光線 + 底部暗線。"""
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0.0, METAL_TOP.lighter(112))
    g.setColorAt(0.5, METAL_TOP)
    g.setColorAt(0.51, METAL_TOP.darker(106))
    g.setColorAt(1.0, METAL_BOTTOM)
    p.fillRect(rect, g)
    p.setPen(QPen(QColor(255, 255, 255, 110), 1))
    p.drawLine(QPointF(rect.left(), rect.top() + 0.5), QPointF(rect.right(), rect.top() + 0.5))
    p.setPen(QPen(QColor(30, 45, 70), 1))
    p.drawLine(QPointF(rect.left(), rect.bottom() - 0.5), QPointF(rect.right(), rect.bottom() - 0.5))


def paint_desk(p: QPainter, area: QRectF, page: QRectF | None, progress: float = 0.0, spread: float = 1.0,
               night: bool = False) -> None:
    """閱讀器的桌面：深色亞麻布、四周暗角；page 給了就再畫書的厚度（左右露出的頁緣）與投影。

    progress（0–1）：讀到哪裡。已讀的頁堆在左邊、未讀的在右邊，所以兩側厚度會慢慢此消彼長。
    night：夜間模式，頁緣調暗，不然兩條亮邊很刺眼。
    spread：頁緣最大厚度的倍率（放大檢視時頁面很大，頁緣跟著大一點才自然）。
    """
    p.save()
    p.fillRect(area, brush("linen"))
    glow = QRadialGradient(area.center(), max(area.width(), area.height()) * 0.72)
    glow.setColorAt(0.0, QColor(255, 250, 235, 26))
    glow.setColorAt(0.55, QColor(0, 0, 0, 0))
    glow.setColorAt(1.0, QColor(0, 0, 0, 120))
    p.fillRect(area, glow)
    if page is None:
        p.restore()
        return
    progress = max(0.0, min(1.0, progress))
    left, right = (2 + 9 * progress) * spread, (2 + 9 * (1 - progress)) * spread
    block = page.adjusted(-left, 0, right, 3 * spread)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(10, 0, -1):  # 疊很多層很淡的圓角矩形＝柔和投影
        p.setBrush(QColor(0, 0, 0, 13))
        p.drawRoundedRect(block.adjusted(-i * 1.1, -i * 0.4, i * 1.1, i * 1.7), 3 + i, 3 + i)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    base, light, dark = ("#4A453C", "#5E584C", "#353129") if night else ("#D9CFB9", "#FBF6EA", "#B9AC90")
    p.fillRect(block, QColor(base))
    for x0, x1, step in ((page.left(), block.left(), -1.5), (page.right(), block.right(), 1.5)):
        n = int(abs(x1 - x0) / 1.5)
        for i in range(n + 1):  # 一條一條的頁緣
            x = x0 + i * step
            p.setPen(QPen(QColor(light if i % 2 == 0 else dark), 1))
            p.drawLine(QPointF(x, block.top() + i * 0.35), QPointF(x, block.bottom() - 1 - i * 0.2))
    p.setPen(QPen(QColor(70, 55, 30, 150), 1))
    p.drawLine(QPointF(block.left() + 1, block.bottom()), QPointF(block.right() - 1, block.bottom()))
    p.restore()


def draw_embossed_text(p: QPainter, rect: QRectF, text: str, font: QFont,
                       color: QColor | None = None, shadow: QColor | None = None,
                       flags=Qt.AlignmentFlag.AlignCenter, dy: float = -1.0) -> None:
    """浮雕字：先畫偏移 1 px 的陰影再畫本體。dy=-1 是 iOS 工具列白字的「上陰影」，
    木頭上的刻字用 dy=+1、陰影改亮色。"""
    color = color if color is not None else QColor("white")
    shadow = shadow if shadow is not None else QColor(0, 0, 0, 120)
    p.save()
    p.setFont(font)
    p.setPen(shadow)
    p.drawText(rect.translated(0, dy), flags, text)
    p.setPen(color)
    p.drawText(rect, flags, text)
    p.restore()


def ui_font(size: float, bold: bool = False) -> QFont:
    f = QFont(["Microsoft JhengHei UI", "Segoe UI"])
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def cloth_cover(title: str, author: str = "", color: str = CLOTH_COLORS[0],
                width: int = 540, height: int = 720) -> QImage:
    """布面燙金書皮：布紋底色、書脊壓痕、金色邊框、燙金書名（下凹陰影）。"""
    base = QColor(color)
    rgb = _gen_linen(height, width, 59, (base.red(), base.green(), base.blue()))
    img = _to_qimage(rgb).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    w, h = float(width), float(height)
    # 書脊：左側一條壓痕與陰影
    spine = QLinearGradient(0, 0, w * 0.09, 0)
    spine.setColorAt(0, QColor(0, 0, 0, 120))
    spine.setColorAt(0.7, QColor(0, 0, 0, 30))
    spine.setColorAt(0.85, QColor(255, 255, 255, 35))
    spine.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(QRectF(0, 0, w * 0.09, h), spine)
    # 四周略暗（布面受光不均）
    vignette = QRadialGradient(QPointF(w * 0.55, h * 0.45), max(w, h) * 0.75)
    vignette.setColorAt(0.6, QColor(0, 0, 0, 0))
    vignette.setColorAt(1.0, QColor(0, 0, 0, 90))
    p.fillRect(QRectF(0, 0, w, h), vignette)
    # 金色雙框
    left = w * 0.14
    for inset, width_px in ((0.0, 3.0), (w * 0.025, 1.2)):
        r = QRectF(left + inset, h * 0.06 + inset, w - left - w * 0.06 - 2 * inset, h * 0.88 - 2 * inset)
        p.setPen(QPen(QColor(0, 0, 0, 90), width_px))
        p.drawRect(r.translated(1, 1.5))
        p.setPen(QPen(GOLD, width_px))
        p.drawRect(r)
    # 燙金書名與作者
    text_rect = QRectF(left + w * 0.06, h * 0.2, w - left - w * 0.18, h * 0.42)
    _gold_text(p, text_rect, title or "未命名", _fit_font(p, title or "未命名", text_rect, 46, bold=True))
    if author:
        _gold_text(p, QRectF(text_rect.left(), h * 0.72, text_rect.width(), h * 0.1), author, ui_font(20))
    p.end()
    return img


def _fit_font(p: QPainter, text: str, rect: QRectF, start_pt: float, bold: bool) -> QFont:
    size = start_pt
    while size > 14:
        f = ui_font(size, bold)
        p.setFont(f)
        br = p.boundingRect(rect, int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), text)
        if br.height() <= rect.height() and br.width() <= rect.width():
            return f
        size -= 2
    return ui_font(size, bold)


def _gold_text(p: QPainter, rect: QRectF, text: str, font: QFont) -> None:
    p.setFont(font)
    path = QPainterPath()
    # 用 QPainterPath 才能填金屬漸層
    fm = p.fontMetrics()
    wrapped = _wrap(p, text, rect.width())
    total = len(wrapped) * fm.lineSpacing()
    top = rect.center().y() - total / 2
    br = QRectF(rect.left(), top, rect.width(), total)
    # 逐行放進 path（drawText 不能用漸層筆刷填字形，所以轉成路徑）
    y = top + fm.ascent()
    for line in wrapped:
        x = rect.left() + (rect.width() - fm.horizontalAdvance(line)) / 2
        path.addText(QPointF(x, y), font, line)
        y += fm.lineSpacing()
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 110))  # 下凹陰影
    p.drawPath(path.translated(0, 1.5))
    g = QLinearGradient(0, br.top(), 0, br.bottom())
    g.setColorAt(0, QColor("#F4E3A1"))
    g.setColorAt(0.5, GOLD)
    g.setColorAt(1, QColor("#A8842F"))
    p.setBrush(g)
    p.drawPath(path)
    p.restore()


def _wrap(p: QPainter, text: str, width: float) -> list[str]:
    """簡單斷行：中文逐字、英文以空白為界。"""
    fm = p.fontMetrics()
    lines, cur = [], ""
    tokens = []
    for word in text.replace("\n", " \n ").split(" "):
        if word == "\n":
            tokens.append("\n")
        elif any(ord(ch) > 0x2E80 for ch in word):
            tokens.extend(list(word))
        else:
            tokens.append(word + " ")
    for tok in tokens:
        if tok == "\n":
            lines.append(cur.rstrip())
            cur = ""
            continue
        if cur and fm.horizontalAdvance(cur + tok) > width:
            lines.append(cur.rstrip())
            cur = tok.lstrip()
        else:
            cur += tok
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [text]
