"""check_ep.py 回归：AI07 现在「拦」为 0；往 AI07 里种 6 类问题（缺图、要点 id 漂移、起点表倒退、区域没收字、8 秒无变化、小圆放右下），每类都要拦下；
再把 AI07 的一场换成文档页，种文档页的问题（高亮太小、高亮被裁、字压文档页、小圆压文档页），也要拦下。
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


def reminders(b):
    R, _ = check_ep.check(b, "final")
    return [f for f in R.items if f["level"] == "提醒"]


def scene(b, sid):
    return next(s for s in b["spec"]["scenes"] if s["id"] == sid)


def doc_scene(b, beats, items=(), side="right"):
    """把 AI07 的 switch（22 秒、一条要点、全程小圆）换成一场文档页：页 2600×1000、没入库（会多报一条缺图，这里不看）"""
    sc = scene(b, "switch")
    sc.update(doc={"pages": [{"src": "ai07/docs/D01.png", "w": 2600, "h": 1000}], "beats": beats}, arollSide=side,
              items=[{"type": "custom", "name": "doc"}, *items])
    return sc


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


def test_doc_highlight_must_be_readable(ai07):
    """一拍亮一整行（页宽 95%）：镜头只能按宽放满，高亮框在画面上只有约 23 px 高 → 拦；只亮这一行的三成就推得够近"""
    b = copy.deepcopy(ai07)
    doc_scene(b, [{"page": 0}, {"page": 0, "delay": 60, "hl": [[0.02, 0.5, 0.95, 0.04]]}])
    assert any(f["kind"] == "文档字太小" and f["where"].startswith("switch") for f in blocks(b))
    b = copy.deepcopy(ai07)
    doc_scene(b, [{"page": 0}, {"page": 0, "delay": 60, "hl": [[0.02, 0.5, 0.3, 0.04]]}])
    assert not any(f["kind"] in ("文档字太小", "高亮被裁") for f in blocks(b))


def test_doc_focus_must_hold_whole_highlight(ai07):
    """老窗口为了放大只框半句的 focus：高亮的前半句出了窗口 → 拦"""
    b = copy.deepcopy(ai07)
    doc_scene(b, [{"page": 0, "hl": [[0.05, 0.5, 0.5, 0.04]], "focus": [0.4, 0.5, 0.15, 0.04]}])
    assert any(f["kind"] == "高亮被裁" for f in blocks(b))


def test_text_must_clear_before_doc(ai07):
    """文档页第 120 帧滑入：先出的字第 120 帧收掉不拦，拖到第 200 帧 → 压文档页"""
    b = copy.deepcopy(ai07)
    txt = {"type": "h", "text": "1866 · 电报", "at": 0, "delay": 0, "until": 0, "untilDelay": 120}
    doc_scene(b, [{"page": 0, "delay": 120}, {"page": 0, "delay": 180, "hl": [[0.05, 0.5, 0.3, 0.04]]}], items=[txt])
    assert not any(f["kind"] == "压文档页" for f in blocks(b))
    txt["untilDelay"] = 200
    assert any(f["kind"] == "压文档页" and f["where"].startswith("switch") for f in blocks(b))


def test_bubble_must_clear_doc(ai07):
    """AI07 是 right 母版，小圆默认在左下，正好压在文档页窗口里"""
    b = copy.deepcopy(ai07)
    doc_scene(b, [{"page": 0}], side=None)
    assert any(f["kind"] == "小圆压文档页" for f in blocks(b))


def test_text_length_ignores_digits(ai07):
    """叠字每条 ≤ 8 字、数字不算：「原箱批发价 3000+」不报，「以前靠轮船带消息：十来天」报"""
    b = copy.deepcopy(ai07)
    scene(b, "switch")["items"] = [{"type": "h", "text": "原箱批发价 3000+", "at": 0, "delay": 0, "until": 0, "untilDelay": 200},
                                   {"type": "h", "text": "以前靠轮船带消息：十来天", "at": 0, "delay": 220}]
    long = [f for f in reminders(b) if f["kind"] == "字太多" and f["where"].startswith("switch")]
    assert len(long) == 1 and "十来天" in long[0]["msg"]


def test_diagram_counts_as_one(ai07):
    """因果链 stack 三张整组算 1 条字：再加一条 h 也只有 2 条，不报同屏超 2；卡上的词超 8 字照样报"""
    b = copy.deepcopy(ai07)
    scene(b, "switch")["items"] = [{"type": "h", "text": "油价一涨", "at": 0, "delay": 0},
                                   {"type": "stack", "at": 0, "delay": 60, "items": [{"big": "油价涨"}, {"big": "运费涨"}, {"big": "菜价涨", "small": "最后摊到每一顿饭的菜钱上"}]}]
    found = [f for f in reminders(b) if f["where"].startswith("switch")]
    assert not any(f["kind"] == "同屏超2" for f in found)
    long = [f for f in found if f["kind"] == "字太多"]
    assert len(long) == 1 and "最后摊到" in long[0]["msg"]
