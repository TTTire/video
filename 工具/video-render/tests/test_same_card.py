"""check_ep.py 两场重样：相邻两个非章节场景同一种卡、字在同一个区域要提醒；换区域或换卡就不报。12 期当基准（不用入库的图）。
在 工具/video-render 下跑：python -m pytest tests/test_same_card.py
"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import check_ep  # noqa: E402


@pytest.fixture(scope="module")
def ep12():
    b = check_ep.load("ep12")
    assert b["subs"], "12 期的中文字幕没读到"
    return b


def reminders(b, kind):
    R, _ = check_ep.check(b, "final")
    return [f for f in R.items if f["level"] == "提醒" and f["kind"] == kind]


def scene(b, sid):
    return next(s for s in b["spec"]["scenes"] if s["id"] == sid)


# ---------- 相邻两场同卡同区域 ----------
def test_same_card_adjacent_scenes(ep12):
    found = reminders(copy.deepcopy(ep12), "两场重样")
    assert any(f["where"].startswith("now") and "then" in f["msg"] and "tab" in f["msg"] and "TL" in f["msg"] for f in found)
    assert not any(f["where"].startswith("puzzle") for f in found)   # chase（没卡）→ 章节卡 → puzzle：不报


def test_same_card_cleared_by_region_or_kind(ep12):
    b = copy.deepcopy(ep12)
    scene(b, "now")["box"] = "ML"
    assert not any(f["where"].startswith("now") for f in reminders(b, "两场重样"))
    b = copy.deepcopy(ep12)
    scene(b, "now")["card"] = "notch"
    assert not any(f["where"].startswith("now") for f in reminders(b, "两场重样"))
