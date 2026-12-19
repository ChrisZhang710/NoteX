"""筆跡的幾何運算（純函式，不依賴 Qt）：圖形的點、局部擦除、套索命中、縮放平移。座標都是 PDF point。"""

from __future__ import annotations

import math
from dataclasses import replace

from ..i18n import tr
from .annotations import Note, Stroke

Point = tuple[float, float]
SHAPES = {"line": tr("直線"), "arrow": tr("箭頭"), "box": tr("方框"), "ellipse": tr("橢圓")}


def shape_points(kind: str, a: Point, b: Point, regular: bool = False) -> list[Point]:
    """從 a 拖到 b 的圖形，用一筆筆跡表示（所以橡皮擦、套索、匯出都不用另外處理）。

    regular（按住 Shift）：直線與箭頭對齊 45 度、方框變正方形、橢圓變正圓。
    轉角的點重複一次：ink.stroke_path 會把點與點之間畫成圓滑曲線，重複的點會變成尖角。
    """
    (ax, ay), (bx, by) = a, b
    if regular:
        if kind in ("line", "arrow"):
            length, step = math.hypot(bx - ax, by - ay), math.pi / 4
            angle = round(math.atan2(by - ay, bx - ax) / step) * step
            bx, by = ax + length * math.cos(angle), ay + length * math.sin(angle)
        else:
            side = max(abs(bx - ax), abs(by - ay))
            bx, by = ax + math.copysign(side, bx - ax), ay + math.copysign(side, by - ay)
    if kind == "line":
        return [(ax, ay), (bx, by)]
    if kind == "arrow":
        angle = math.atan2(by - ay, bx - ax)
        head = min(12.0, max(5.0, math.hypot(bx - ax, by - ay) * 0.25))
        wings = [(bx - head * math.cos(angle + s), by - head * math.sin(angle + s)) for s in (0.45, -0.45)]
        tip = (bx, by)
        return [(ax, ay), tip, tip, wings[0], wings[0], tip, tip, wings[1]]
    if kind == "box":
        corners = [(bx, ay), (bx, by), (ax, by)]
        return [(ax, ay), *[c for c in corners for _ in range(2)], (ax, ay)]
    cx, cy, rx, ry = (ax + bx) / 2, (ay + by) / 2, abs(bx - ax) / 2, abs(by - ay) / 2
    return [(cx + rx * math.cos(t * math.pi / 24), cy + ry * math.sin(t * math.pi / 24)) for t in range(49)]


def cut_circle(points: list[Point], center: Point, radius: float) -> list[list[Point]] | None:
    """把折線落在圓裡的部分切掉，回傳剩下的幾段；完全沒碰到回傳 None。"""
    cx, cy = center
    if len(points) == 1:
        return [] if math.hypot(points[0][0] - cx, points[0][1] - cy) <= radius else None
    pieces: list[list[Point]] = []
    current: list[Point] = []
    touched = False
    for (ax, ay), (bx, by) in zip(points, points[1:], strict=False):
        dx, dy, fx, fy = bx - ax, by - ay, ax - cx, ay - cy
        qa, qb, qc = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - radius * radius
        disc = qb * qb - 4 * qa * qc
        if qa == 0:
            t0, t1 = (0.0, 1.0) if qc < 0 else (2.0, 2.0)
        elif disc <= 0:
            t0, t1 = 2.0, 2.0
        else:
            root = math.sqrt(disc)
            t0, t1 = (-qb - root) / (2 * qa), (-qb + root) / (2 * qa)
        if t1 <= 0 or t0 >= 1:  # 這一段整段在圓外
            current = current or [(ax, ay)]
            current.append((bx, by))
            continue
        touched = True
        if t0 > 0:
            current = current or [(ax, ay)]
            current.append((ax + dx * t0, ay + dy * t0))
        if current:
            pieces.append(current)
        current = [(ax + dx * t1, ay + dy * t1), (bx, by)] if t1 < 1 else []
    if not touched:
        return None
    if current:
        pieces.append(current)
    return [p for p in pieces if sum(math.dist(u, v) for u, v in zip(p, p[1:], strict=False)) > 0.5]


def in_polygon(p: Point, polygon: list[Point]) -> bool:
    x, y = p
    inside = False
    for (x0, y0), (x1, y1) in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def lasso_hits(stroke: Stroke, polygon: list[Point]) -> bool:
    """筆跡有六成以上的點在圈裡就算選到：不必圈得很準，也不會把只擦到邊的長線帶走。"""
    return sum(in_polygon(p, polygon) for p in stroke.points) >= 0.6 * len(stroke.points)


def transform_stroke(s: Stroke, anchor: Point, scale: float, dx: float, dy: float) -> Stroke:
    """以 anchor 為中心縮放再平移（id 不變）。"""
    ax, ay = anchor
    return replace(s, width=s.width * scale,
                   points=[(ax + (x - ax) * scale + dx, ay + (y - ay) * scale + dy) for x, y in s.points])


def transform_note(n: Note, anchor: Point, scale: float, dx: float, dy: float) -> Note:
    ax, ay = anchor
    return replace(n, x=ax + (n.x - ax) * scale + dx, y=ay + (n.y - ay) * scale + dy, w=n.w * scale,
                   font_pt=n.font_pt * scale)
