"""check_ep.py 三条：字不出（出来之前就收了、场景先结束了，录后拦、录前时间轴是估的只提醒）、停留太短（带字的元素露不到 1.5 秒，录后提醒）、
贴太近（同屏两组字的框没叠到要拦、但净距不到 12 px，提醒）。12 期当基准（录后、已完成；不用入库的图），13 期当反例。
在 工具/video-render 下跑：python -m pytest tests/test_item_timing_and_gap.py
"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import check_ep  # noqa: E402


@pytest.fixture(scope="module")
def ep12():
    return check_ep.load("ep12")


def found(b, level, kind, stage="final"):
    R, _ = check_ep.check(b, stage)
    return [f for f in R.items if f["level"] == level and f["kind"] == kind]


def scene(b, sid):
    return next(s for s in b["spec"]["scenes"] if s["id"] == sid)


# ---------- 字不出：markup 两条要点，第 2 条从场景内第 363 帧起，场景 591 帧 ----------
def test_text_cleared_before_it_appears(ep12):
    b = copy.deepcopy(ep12)
    scene(b, "markup")["items"].append({"type": "h", "text": "收早了", "at": 0, "delay": 400, "until": 1})
    hit = [f for f in found(b, "拦", "字不出") if "收早了" in f["msg"]]
    assert len(hit) == 1 and hit[0]["where"].startswith("markup")
    assert "第 400 帧才出、第 363 帧就收了（until 早于 delay）" in hit[0]["msg"]
    assert not any("收早了" in f["msg"] for f in found(b, "提醒", "停留太短"))   # 一帧都不出的不再报停留太短


def test_text_after_scene_end(ep12):
    b = copy.deepcopy(ep12)
    scene(b, "markup")["items"].append({"type": "t", "text": "出不来", "at": 1, "delay": 300})
    hit = [f for f in found(b, "拦", "字不出") if "出不来" in f["msg"]]
    assert len(hit) == 1 and "第 663 帧才出、第 591 帧场景就结束了（delay 超出场景时长）" in hit[0]["msg"]
    assert any("出不来" in f["msg"] for f in found(b, "提醒", "字不出", "draft"))   # 录前时间轴是估的：降成提醒
    assert not any("出不来" in f["msg"] for f in found(b, "拦", "字不出", "draft"))


def test_text_that_shows_is_not_blocked(ep12):
    b = copy.deepcopy(ep12)
    scene(b, "markup")["items"].append({"type": "h", "text": "收得及时", "at": 0, "delay": 300, "until": 1})
    assert found(b, "拦", "字不出") == []
    assert not any("收得及时" in f["msg"] for f in found(b, "提醒", "停留太短"))   # 露 63 帧


def test_finished_episodes_have_no_hidden_text(ep12):
    assert found(copy.deepcopy(ep12), "拦", "字不出") == []
    assert found(check_ep.load("ep13"), "拦", "字不出") == []


# ---------- 停留太短：now 的 slam 第 308 帧砸下来、场景 343 帧就结束 ----------
def test_short_hold_on_ep12(ep12):
    hits = found(copy.deepcopy(ep12), "提醒", "停留太短")
    assert any(f["where"].startswith("now") and "「只差 21 块」只露 1.2 秒（35 帧" in f["msg"] for f in hits)
    assert any(f["where"].startswith("law") and "「一价定律」只露 1.4 秒（41 帧" in f["msg"] for f in hits)
    assert found(copy.deepcopy(ep12), "提醒", "停留太短", "draft") == []   # 录前时间轴是估的，不报


def test_short_hold_threshold(ep12):
    for delay, short in ((298, False), (299, True)):   # 露 45 帧不报，44 帧报
        b = copy.deepcopy(ep12)
        next(i for i in scene(b, "now")["items"] if i["type"] == "slam")["delay"] = delay
        assert any("只差 21 块" in f["msg"] for f in found(b, "提醒", "停留太短")) == short, delay


# ---------- 贴太近：now 换成上下两组 h（88 号字一行高约 104 px，上面那组 y 200–304） ----------
def two_groups(ep12, y):
    b = copy.deepcopy(ep12)
    sc = scene(b, "now")
    sc["boxes"] = {"a": {"x": 90, "y": 200, "w": 900}, "b": {"x": 90, "y": y, "w": 900}}
    sc["items"] = [{"type": "h", "text": "上面一行", "at": 0, "delay": 0, "box": "a"},
                   {"type": "h", "text": "下面一行", "at": 0, "delay": 0, "box": "b"}]
    near = [f for f in found(b, "提醒", "贴太近") if f["where"].startswith("now")]
    stack = [f for f in found(b, "拦", "字叠字") if f["where"].startswith("now")]
    return near, stack


@pytest.mark.parametrize("y, near, stack", [
    (309, "只隔 5 px", False),   # 隔 5 px：提醒
    (301, "叠了 3 px", False),   # 叠 3 px：没到字叠字的 6 px，提醒
    (290, None, True),           # 叠 14 px：字叠字拦，不再提醒
    (330, None, False),          # 隔 26 px：不报
])
def test_groups_too_close(ep12, y, near, stack):
    got_near, got_stack = two_groups(ep12, y)
    assert bool(got_stack) == stack
    assert [near in f["msg"] for f in got_near] == ([True] if near else [])   # 一对一场只报一次


def test_rect_gap():
    a = (0, 0, 100, 100)
    assert check_ep.rect_gap(a, (0, 105, 100, 200)) == 5       # 上下隔开
    assert check_ep.rect_gap(a, (108, 0, 200, 100)) == 8       # 左右隔开
    assert check_ep.rect_gap(a, (0, 97, 100, 200)) == -3       # 上下叠了 3
    assert check_ep.rect_gap(a, (103, 104, 200, 200)) == 5     # 斜着隔开：按最近两点的距离
    assert check_ep.rect_gap(a, (20, 20, 50, 50)) < -6         # 整个包在里面：深深叠着


def test_finished_episodes_not_too_close(ep12):
    assert found(check_ep.load("ep13"), "提醒", "贴太近") == []
