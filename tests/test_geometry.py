"""筆跡幾何：圖形的點、局部擦除、套索命中。"""

import math

import pytest

from notex.core.annotations import Stroke
from notex.core.geometry import cut_circle, in_polygon, lasso_hits, shape_points, transform_stroke


def length(points):
    return sum(math.dist(a, b) for a, b in zip(points, points[1:], strict=False))


def test_cut_middle_of_two_point_line():
    """Shift 畫的直線只有兩個點，擦中間要斷成兩段，切口在圓周上。"""
    a, b = cut_circle([(0, 0), (100, 0)], (50, 0), 10)
    assert a == [(0, 0), (40, 0)] and b == [(60, 0), (100, 0)]


def test_cut_ends_miss_and_swallow():
    assert cut_circle([(0, 0), (100, 0)], (50, 30), 10) is None
    assert cut_circle([(0, 0), (100, 0)], (50, 10), 10) is None  # 剛好切到不算
    assert cut_circle([(0, 0), (100, 0)], (0, 0), 10) == [[(10, 0), (100, 0)]]
    assert cut_circle([(0, 0), (100, 0)], (100, 0), 10) == [[(0, 0), (90, 0)]]
    assert cut_circle([(0, 0), (3, 0)], (1, 0), 10) == []
    assert cut_circle([(5, 5)], (6, 5), 3) == [] and cut_circle([(50, 5)], (6, 5), 3) is None


def test_cut_polyline_with_repeated_points_loses_only_the_circle():
    box = shape_points("box", (0, 0), (100, 60))
    pieces = cut_circle(box, (100, 30), 10)
    assert len(pieces) == 2
    assert sum(map(length, pieces)) == pytest.approx(length(box) - 20)
    for p in pieces:
        assert all(math.dist(q, (100, 30)) >= 10 - 1e-6 for q in p)


def test_shapes_regular():
    assert shape_points("line", (0, 0), (100, 8), regular=True)[1][1] == pytest.approx(0)
    xs, ys = zip(*shape_points("box", (10, 10), (110, 40), regular=True), strict=True)
    assert max(xs) - min(xs) == max(ys) - min(ys) == 100
    xs, ys = zip(*shape_points("ellipse", (0, 0), (-50, 20), regular=True), strict=True)
    assert max(xs) - min(xs) == pytest.approx(max(ys) - min(ys)) and min(xs) == pytest.approx(-50)


@pytest.mark.parametrize("kind", ["line", "arrow", "box", "ellipse"])
def test_shape_without_drag_does_not_crash(kind):
    assert shape_points(kind, (5, 5), (5, 5)) and shape_points(kind, (5, 5), (5, 5), regular=True)


def test_lasso_and_transform():
    square = [(0, 0), (100, 0), (100, 100), (0, 100)]
    assert in_polygon((50, 50), square) and not in_polygon((150, 50), square)
    assert lasso_hits(Stroke.new("p0", "pen", "#000000", 1, [(10, 10), (50, 50), (120, 50)]), square)
    assert not lasso_hits(Stroke.new("p0", "pen", "#000000", 1, [(90, 10), (150, 50), (190, 50)]), square)
    s = transform_stroke(Stroke.new("p0", "pen", "#000000", 2, [(10, 10), (20, 10)]), (10, 10), 2, 5, 0)
    assert s.points == [(15, 10), (35, 10)] and s.width == 4
