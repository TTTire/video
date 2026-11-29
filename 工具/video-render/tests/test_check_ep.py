"""check_ep.py 回归：AI07 现在「拦」为 0；往 AI07 里种 6 类问题（缺图、要点 id 漂移、起点表倒退、区域没收字、8 秒无变化、小圆放右下），每类都要拦下。
在 工具/video-render 下跑：python -m pytest tests/test_check_ep.py
AI07 的入库图在 public/ 下、不进 git，没有就跳过（先用 工具/媒体打包/restore.py 恢复）。
"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import check_ep  # noqa: E402
from common import ROOT  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.isdir(f"{ROOT}/public/ai07/photos"), reason="没有 AI07 的入库图")


@pytest.fixture(scope="module")
def ai07():
    return check_ep.load("ai07")


def blocks(b):
    R, _ = check_ep.check(b, "final")
    return [f for f in R.items if f["level"] == "拦"]


def scene(b, sid):
    return next(s for s in b["spec"]["scenes"] if s["id"] == sid)


def test_ai07_has_no_blocks(ai07):
    assert blocks(copy.deepcopy(ai07)) == []


def test_missing_photo(ai07):
    b = copy.deepcopy(ai07)
    scene(b, "resign")["photo"] = "S99"
    assert any(f["kind"] == "缺图" and "S99" in f["msg"] for f in blocks(b))


def test_point_ids_drift(ai07):
    """讲稿卡第 1 章中间插了一条要点，后面的 id 都往后挪一位；时间轴、起点表还是旧的"""
    b = copy.deepcopy(ai07)
    pts = b["points"]
    k = next(i for i, p in enumerate(pts) if p["id"] == "1.2")
    pts.insert(k + 1, dict(pts[k], text="新插的一条"))
    n = 0
    for p in pts:
        if p["chapter"] == 1:
            p["n"], p["id"] = n, f"1.{n}"
            n += 1
    found = blocks(b)
    assert any(f["kind"] == "要点id" and f["where"] == "timeline.json" for f in found)
    assert any(f["kind"] == "起点表" and "没填" in f["msg"] for f in found)


def test_starts_go_backwards(ai07):
    b = copy.deepcopy(ai07)
    st = b["starts"]
    st["0.3"], st["0.4"] = st["0.4"], st["0.3"]
    assert any(f["kind"] == "起点表" and "往回走" in f["msg"] for f in blocks(b))


def test_region_not_cleared(ai07):
    """keyrisk 右下那组字（tr）原本在 aside 出来时用 until 收掉；去掉 until，两组叠在同一块"""
    b = copy.deepcopy(ai07)
    for it in scene(b, "keyrisk")["items"]:
        if it.get("box") == "tr":
            it["until"] = it["untilDelay"] = None
    assert any(f["kind"] == "字叠字" and f["where"].startswith("keyrisk") for f in blocks(b))


def test_eight_seconds_without_change(ai07):
    """switch 有 22 秒、全程小圆出镜；字全挪到开头一起出，后面就再没有变化"""
    b = copy.deepcopy(ai07)
    for it in scene(b, "switch")["items"]:
        it["delay"], it["until"], it["untilDelay"] = 0, None, None
        it.pop("strikeAt", None)
    assert any(f["kind"] == "8秒无变化" and f["where"].startswith("switch") for f in blocks(b))


def test_bubble_bottom_right(ai07):
    b = copy.deepcopy(ai07)
    scene(b, "resign")["arollPos"] = [1700, 850]
    assert any(f["kind"] == "小圆位置" and f["where"].startswith("resign") for f in blocks(b))


def test_series_scene_items_count_as_changes(ai07):
    """栏目卡场景里另写的字（引擎照常渲）也算变化；只有序号、tagline 那两下的话，switch 这 22 秒要报 8 秒无变化"""
    b = copy.deepcopy(ai07)
    sc = scene(b, "switch")
    sc.update(type="series", num=7, title="关键人风险", tagline="离不开一个人")
    sc["items"] = [{"type": "t", "text": "KEY-PERSON RISK", "at": 0, "delay": d} for d in (200, 400, 600)]
    assert not any(f["kind"] == "8秒无变化" and f["where"].startswith("switch") for f in blocks(b))
    sc["items"] = []
    assert any(f["kind"] == "8秒无变化" and f["where"].startswith("switch") for f in blocks(b))
