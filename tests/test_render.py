"""渲染行程測試：開檔資訊、印刷頁碼、渲染尺寸、搜尋、取消、錯誤處理。"""

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from notex.render.client import RenderClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def sample_pdf(tmp_path_factory):
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    from make_sample_pdf import build

    return build(tmp_path_factory.mktemp("pdf") / "sample.pdf", pages=20)


@pytest.fixture(scope="module")
def client():
    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    c = RenderClient()
    yield c
    c.shutdown()


def test_open_info(client, sample_pdf):
    info = client.open(sample_pdf).result(timeout=30)
    assert info["page_count"] == 20
    assert info["labels"][:6] == ["i", "ii", "iii", "iv", "1", "2"]
    assert info["toc"][0][1].startswith("第 1 章")
    w, h = info["sizes"][0]
    assert 590 < w < 600 and 838 < h < 845  # A4


def test_render_size_matches_scale(client, sample_pdf):
    info = client.open(sample_pdf).result(timeout=30)
    res = client.render(info["doc"], page=4, scale=2.0).result(timeout=30)
    w, h = info["sizes"][4]
    assert abs(res.image.width() - round(w * 2)) <= 1
    assert abs(res.image.height() - round(h * 2)) <= 1
    assert not res.image.isNull()


def test_render_clip(client, sample_pdf):
    info = client.open(sample_pdf).result(timeout=30)
    res = client.render(info["doc"], page=4, scale=3.0, clip=(0, 0, 100, 50)).result(timeout=30)
    assert (res.image.width(), res.image.height()) == (300, 150)


def test_search(client, sample_pdf):
    info = client.open(sample_pdf).result(timeout=30)
    rects = client.search(info["doc"], page=4, text="初值定理").result(timeout=30)["rects"]
    assert len(rects) >= 1


def test_bad_page_reports_error(client, sample_pdf):
    info = client.open(sample_pdf).result(timeout=30)
    with pytest.raises(RuntimeError):
        client.render(info["doc"], page=999, scale=1.0).result(timeout=30)


def test_many_renders_then_cancel(client, sample_pdf):
    info = client.open(sample_pdf).result(timeout=30)
    futs = [client.render(info["doc"], page=p, scale=1.0, priority=5) for p in range(20)]
    client.cancel(f.req_id for f in futs[10:])
    done = [f.result(timeout=30) for f in futs[:10]]
    assert len(done) == 10
    assert all(f.cancelled() for f in futs[10:])
