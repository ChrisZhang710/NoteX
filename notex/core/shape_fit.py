"""手繪圖形校正（純函式，不依賴 Qt）：把畫歪的直線、圓、橢圓、方形／長方形換成標準圖形。

閱讀器的鋼筆、螢光筆與便利貼手寫板放開筆時呼叫 `correct(points, enabled, min_size)`；
認不出來（或那種圖形的開關關著）回傳 None，筆跡保持原樣。

做法：
1. 依弧長重新取樣成 N 點（手畫時快慢不同，原始點的密度不均）。
2. 直線：起點到終點的距離幾乎等於筆跡總長，而且每一點離連線都很近。接近水平／垂直時對齊。
3. 封閉圖形（頭尾接近）：同時試橢圓與矩形，取誤差小的那個。
   - 橢圓：用主軸方向（二階動差）當旋轉角，在旋轉後的座標裡用範圍定出中心與半徑。
     長短軸接近（≥ CIRCLE_RATIO）→ 圓。
   - 矩形：試凸包每條邊的方向，取面積最小的外接矩形；邊長接近（≥ SQUARE_RATIO）→ 正方形。
   - 旋轉角離水平／垂直不到 SNAP_DEG 度就擺正。
誤差都除以圖形大小，所以和縮放無關；min_size 擋掉太小的筆跡（寫字時的 o、l、1 不會被改成圓或直線）。
"""

from __future__ import annotations

import math

from ..i18n import tr

Point = tuple[float, float]
KINDS = {"line": tr("直線"), "circle": tr("圓"), "ellipse": tr("橢圓"), "rect": tr("方形")}

N = 64
LINE_STRAIGHTNESS = 0.94      # 起訖距離 / 總長
LINE_DEVIATION = 0.055        # 離連線最遠的點 / 線長
CLOSE_GAP = 0.35              # 頭尾距離 / 圖形較長邊
ELLIPSE_ERROR = 0.09          # 平均 |正規化半徑 - 1|
RECT_ERROR = 0.04             # 平均離邊距離 / 平均邊長（畫得很圓的圓也有 0.04 左右，要靠下面的比較分開）
CIRCLE_RATIO = 0.80           # 短軸 / 長軸
SQUARE_RATIO = 0.88           # 短邊 / 長邊
SNAP_DEG = 8.0


def _length(pts: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:], strict=False))


def resample(pts: list[Point], n: int = N) -> list[Point]:
    """沿弧長等距取 n 點。"""
    total = _length(pts)
    if total <= 0 or len(pts) < 2:
        return list(pts)
    step = total / (n - 1)
    out = [pts[0]]
    acc = 0.0
    prev = pts[0]
    i = 1
    while i < len(pts) and len(out) < n:
        cur = pts[i]
        d = math.dist(prev, cur)
        if acc + d >= step and d > 0:
            t = (step - acc) / d
            q = (prev[0] + (cur[0] - prev[0]) * t, prev[1] + (cur[1] - prev[1]) * t)
            out.append(q)
            prev, acc = q, 0.0
        else:
            acc += d
            prev = cur
            i += 1
    while len(out) < n:
        out.append(pts[-1])
    return out


def _snap_angle(theta: float, period: float) -> float:
    """theta 接近 period 的整數倍（差 SNAP_DEG 度以內）就對齊。"""
    k = round(theta / period)
    return k * period if abs(theta - k * period) <= math.radians(SNAP_DEG) else theta


def _rotate(pts, theta: float, center: Point = (0.0, 0.0)) -> list[Point]:
    c, s = math.cos(theta), math.sin(theta)
    cx, cy = center
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in pts]


# ── 直線 ──────────────────────────────────────────────────────────────

def fit_line(pts: list[Point]) -> tuple[list[Point], float] | None:
    total = _length(pts)
    a, b = pts[0], pts[-1]
    d = math.dist(a, b)
    if total <= 0 or d / total < LINE_STRAIGHTNESS:
        return None
    dx, dy = (b[0] - a[0]) / d, (b[1] - a[1]) / d
    dev = max(abs((x - a[0]) * dy - (y - a[1]) * dx) for x, y in pts)
    if dev / d > LINE_DEVIATION:
        return None
    theta = _snap_angle(math.atan2(b[1] - a[1], b[0] - a[0]), math.pi / 2)
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    half = d / 2
    ux, uy = math.cos(theta), math.sin(theta)
    return [(mid[0] - ux * half, mid[1] - uy * half), (mid[0] + ux * half, mid[1] + uy * half)], dev / d


# ── 橢圓／圓 ──────────────────────────────────────────────────────────

def _principal_angle(pts: list[Point]) -> float:
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts) / n
    syy = sum((p[1] - my) ** 2 for p in pts) / n
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts) / n
    return 0.5 * math.atan2(2 * sxy, sxx - syy)


def fit_ellipse(pts: list[Point]) -> tuple[Point, float, float, float, float] | None:
    """(中心, 長半軸 a, 短半軸 b, 旋轉角, 誤差)。"""
    theta = _principal_angle(pts)
    local = _rotate(pts, -theta)
    xs, ys = [p[0] for p in local], [p[1] for p in local]
    a, b = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    if a <= 0 or b <= 0:
        return None
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    err = sum(abs(math.hypot((x - cx) / a, (y - cy) / b) - 1) for x, y in local) / len(local)
    center = _rotate([(cx, cy)], theta)[0]
    if b > a:
        a, b, theta = b, a, theta + math.pi / 2
    return center, a, b, theta, err


def ellipse_points(center: Point, a: float, b: float, theta: float, n: int = 49) -> list[Point]:
    cx, cy = center
    c, s = math.cos(theta), math.sin(theta)
    out = []
    for i in range(n):
        t = 2 * math.pi * i / (n - 1)
        x, y = a * math.cos(t), b * math.sin(t)
        out.append((cx + x * c - y * s, cy + x * s + y * c))
    return out


# ── 矩形 ──────────────────────────────────────────────────────────────

def _hull(pts: list[Point]) -> list[Point]:
    """Andrew monotone chain 凸包。"""
    ps = sorted(set(pts))
    if len(ps) <= 2:
        return ps

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in ps:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(ps):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def fit_rect(pts: list[Point]) -> tuple[list[Point], float, float, float, float] | None:
    """(四個角, 寬, 高, 旋轉角, 誤差)：面積最小的外接矩形。"""
    hull = _hull(pts)
    if len(hull) < 3:
        return None
    angles = {_principal_angle(pts) % (math.pi / 2)}
    for a, b in zip(hull, hull[1:] + hull[:1], strict=True):
        angles.add(math.atan2(b[1] - a[1], b[0] - a[0]) % (math.pi / 2))
    best = None
    for theta in angles:
        local = _rotate(hull, -theta)
        xs, ys = [p[0] for p in local], [p[1] for p in local]
        area = (max(xs) - min(xs)) * (max(ys) - min(ys))
        if best is None or area < best[0]:
            best = (area, theta)
    theta = best[1]
    local = _rotate(pts, -theta)
    xs, ys = [p[0] for p in local], [p[1] for p in local]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None
    err = sum(min(abs(x - x0), abs(x - x1), abs(y - y0), abs(y - y1)) for x, y in local) / len(local)
    err /= (w + h) / 2
    corners = _rotate([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], theta)
    return corners, w, h, theta, err


def rect_points(center: Point, w: float, h: float, theta: float) -> list[Point]:
    """方框：轉角的點重複一次（ink.stroke_path 才會畫成尖角，和 geometry.shape_points 一樣）。"""
    cx, cy = center
    local = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    c = _rotate([(cx + x, cy + y) for x, y in local], theta, center)
    return [c[0], c[1], c[1], c[2], c[2], c[3], c[3], c[0]]


# ── 入口 ──────────────────────────────────────────────────────────────

def correct(points: list[Point], enabled, min_size: float = 0.0) -> tuple[str, list[Point]] | None:
    """認得出來就回傳 (種類, 新的點)；enabled 是開著的種類（KINDS 的鍵）。"""
    enabled = set(enabled)
    if not enabled or len(points) < 3:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    size = max(max(xs) - min(xs), max(ys) - min(ys))
    if size < max(min_size, 1e-9):
        return None
    pts = resample(points)

    if "line" in enabled:
        line = fit_line(pts)
        if line is not None:
            return "line", line[0]

    gap = math.dist(points[0], points[-1])
    if gap > CLOSE_GAP * size or _length(pts) < 2.2 * size:
        return None
    closed = pts[:-1] if math.dist(pts[0], pts[-1]) < 1e-9 else pts
    ell = fit_ellipse(closed) if enabled & {"circle", "ellipse"} else None
    rect = fit_rect(closed) if "rect" in enabled else None
    ell_ok = ell is not None and ell[4] <= ELLIPSE_ERROR
    rect_ok = rect is not None and rect[4] <= RECT_ERROR
    # 兩種都像時：圓對外接正方形的誤差本來就有 0.04 左右，矩形對橢圓則在 0.1 以上；
    # 矩形誤差不到橢圓誤差的一半才算矩形（實測：歪得厲害的圓也不會被當成方形）
    if ell_ok and rect_ok:
        if rect[4] * 2 < ell[4]:
            ell_ok = False
        else:
            rect_ok = False
    if ell_ok:
        center, a, b, theta, _ = ell
        if b / a >= CIRCLE_RATIO and "circle" in enabled:
            r = (a + b) / 2
            return "circle", ellipse_points(center, r, r, 0.0)
        if "ellipse" in enabled:
            return "ellipse", ellipse_points(center, a, b, _snap_angle(theta, math.pi / 2))
        return None
    if rect_ok:
        corners, w, h, theta, _ = rect
        cx = sum(p[0] for p in corners) / 4
        cy = sum(p[1] for p in corners) / 4
        if min(w, h) / max(w, h) >= SQUARE_RATIO:
            w = h = (w + h) / 2
        return "rect", rect_points((cx, cy), w, h, _snap_angle(theta, math.pi / 2))
    return None
