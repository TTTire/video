"""check_ep.py 手机看不清：字号换到手机上（0.5625 倍）不到下限的叠字、卡里的字、custom.tsx 图表标注要提醒；默认字号的 t / h 不报。12 期当基准。
在 工具/video-render 下跑：python -m pytest tests/test_phone_size.py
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


# ---------- 手机上看不清 ----------
def test_small_text_on_phone(ep12):
    found = reminders(copy.deepcopy(ep12), "手机看不清")
    assert not any(not f["where"].startswith("src/") for f in found)   # 12 期 photo.json 里的字都是默认字号：一条不报
    assert any(f["where"].startswith("src/ep12/custom.tsx") and "字号 22" in f["msg"] for f in found)   # 折线图里 22 px 的「示意」
    b = copy.deepcopy(ep12)
    scene(b, "friend")["items"].append({"type": "t", "text": "小注", "at": 0, "delay": 0, "size": 30})
    assert any(f["where"].startswith("friend") and "字号 30" in f["msg"] for f in reminders(b, "手机看不清"))
