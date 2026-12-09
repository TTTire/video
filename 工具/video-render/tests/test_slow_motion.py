"""check_ep.py 慢速缩放：custom.tsx 里对字拖过 60 帧的 scale / rotate 要提醒（写在变量里再用也认），短的不报。12 期当基准。
在 工具/video-render 下跑：python -m pytest tests/test_slow_motion.py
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


# ---------- custom.tsx 里字的慢速缩放 ----------
def test_slow_scale_in_custom(ep12):
    b = copy.deepcopy(ep12)
    b["custom"] += "\nconst s = interpolate(f, [0, 240], [1, 1.08], {...clamp, easing: easeInOut});\n<div style={{transform: `scale(${s})`}}>字</div>\n"
    found = reminders(b, "慢速缩放")
    assert len(found) == 1 and "240 帧" in found[0]["msg"]
    b["custom"] = b["custom"].replace("[0, 240]", "[0, 12]")
    assert reminders(b, "慢速缩放") == []
