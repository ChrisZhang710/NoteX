"""形狀校正（core/shape_fit.py）：畫歪的直線、圓、橢圓、方形換成標準圖形，其他筆跡不動。"""

import math
import random

import pytest

from notex.core.shape_fit import KINDS, correct

ALL = set(KINDS)


def wobble(pts, amp, seed=0):
    rnd = random.Random(seed)
    ph = [rnd.uniform(0, 6.28) for _ in range(2)]
    n = len(pts)
    return [(x + amp * math.sin(3 * i / n * 6.28 + ph[0]) + rnd.gauss(0, amp * 0.2),
             y + amp * math.cos(2 * i / n * 6.28 + ph[1]) + rnd.gauss(0, amp * 0.2)) for i, (x, y) in enumerate(pts)]


def ellipse(rx, ry, rot=0.0, close=1.0, n=80):
    c, s = math.cos(rot), math.sin(rot)
    out = []
    for i in range(n + 1):
        t = 2 * math.pi * close * i / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((100 + x * c - y * s, 100 + x * s + y * c))
    return out


def box(w, h, rot=0.0, n=20):
    corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2), (-w / 2, -h / 2)]
    pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
           for a, b in zip(corners, corners[1:], strict=False) for i in range(n)] + [corners[-1]]
    c, s = math.cos(rot), math.sin(rot)
    return [(100 + x * c - y * s, 100 + x * s + y * c) for x, y in pts]


def line(length, rot, n=30):
    return [(100 + length * i / n * math.cos(rot), 100 + length * i / n * math.sin(rot)) for i in range(n + 1)]


@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("pts, kind", [
    (lambda s: wobble(ellipse(50, 50), 3, s), "circle"),
    (lambda s: wobble(ellipse(50, 50, close=1.08), 2, s), "circle"),      # 畫超過一圈
    (lambda s: wobble(ellipse(50, 50, close=0.92), 2, s), "circle"),      # 沒畫滿一圈
    (lambda s: wobble(ellipse(60, 30), 2, s), "ellipse"),
    (lambda s: wobble(ellipse(60, 32, rot=0.5), 2, s), "ellipse"),
    (lambda s: wobble(box(100, 100), 2, s), "rect"),
    (lambda s: wobble(box(120, 60, rot=0.35), 2, s), "rect"),
    (lambda s: wobble(line(150, 0.03), 2, s), "line"),
    (lambda s: wobble(line(150, 0.8), 2, s), "line"),
])
def test_recognized(pts, kind, seed):
    got = correct(pts(seed), ALL)
    assert got is not None and got[0] == kind


@pytest.mark.parametrize("pts", [
    [(i * 5, (i % 2) * 20) for i in range(12)],                               # 鋸齒
    [(50 + 30 * math.sin(t / 10 * math.pi), 50 + t * 6) for t in range(21)],  # S
    ellipse(50, 50, close=0.5),                                               # 半圓
    [(100, 0), (150, 90), (50, 90), (100, 0)],                                # 三角形
])
def test_other_strokes_untouched(pts):
    assert correct(pts, ALL) is None


def test_switches_and_results():
    circle = wobble(ellipse(50, 50), 2)
    assert correct(circle, {"line"}) is None                  # 圓的開關關著
    assert correct(circle, {"ellipse"})[0] == "ellipse"       # 只開橢圓：圓也當橢圓
    assert correct(wobble(ellipse(60, 30), 2), {"circle"}) is None
    assert correct(wobble(box(100, 100), 2), {"circle", "ellipse"}) is None
    assert correct(circle, set()) is None
    assert correct(circle, ALL, min_size=500) is None         # 太小（寫字的 o）不校正
    # 正圓：所有點到中心距離一樣
    _, pts = correct(circle, ALL)
    cx = sum(p[0] for p in pts[:-1]) / (len(pts) - 1)
    cy = sum(p[1] for p in pts[:-1]) / (len(pts) - 1)
    r = [math.dist(p, (cx, cy)) for p in pts]
    assert max(r) - min(r) < 1e-6 and abs(cx - 100) < 4 and abs(cy - 100) < 4
    # 接近水平的線擺正；接近正方形的變正方形（轉角點重複兩次）
    _, pts = correct(wobble(line(150, 0.05), 1), ALL)
    assert pts[0][1] == pytest.approx(pts[1][1])
    _, pts = correct(wobble(box(100, 95), 1), ALL)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    assert max(xs) - min(xs) == pytest.approx(max(ys) - min(ys)) and len(pts) == 8
