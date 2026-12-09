"""check_ep.py 画面字查重：画面字和同时段字幕重复的（纯文字清单、整句转述）要提醒，数字、概念名、对比、结论、下期预告放过。
用 12 期（已完成/12-100-…，成片中文字幕在 git 里）当基准：只看 photo.json、时间轴、字幕和讲稿卡，不用入库的图。
在 工具/video-render 下跑：python -m pytest tests/test_dup_text.py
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


# ---------- 画面字查重 ----------
MUST = ["不怎么收茅台了", "要抢 · 要抽签", "限量", "抢购", "只有某个渠道能买", "只有某些人拿得到券"]
MUST_NOT = ["官方价 1639", "只差 21 块", "他不造差价，", "他找差价", "防得住转卖", "防不住转卖", "一价定律", "1866 · 跨大西洋电报",
            "= 倒手本身的成本", "差价归堵路的人", "下期 · 第 13 个 · 恩格尔定律"]


def test_dup_text_on_ep12(ep12):
    msgs = "\n".join(f["msg"] for f in reminders(copy.deepcopy(ep12), "画面字查重"))
    for t in MUST: assert f"「{t}」" in msgs, t
    for t in MUST_NOT: assert f"「{t}」" not in msgs, t


def test_dup_text_lists_and_sentences(ep12):
    found = reminders(copy.deepcopy(ep12), "画面字查重")
    lst = [f for f in found if f["where"].startswith("words") and f["msg"].startswith("纯文字清单")]
    assert len(lst) == 1 and all(f"「{t}」" in lst[0]["msg"] for t in MUST[2:])   # 四个词报成一条清单
    assert any(f["where"].startswith("blocked") and f["msg"].startswith("纯文字清单") for f in found)   # 「·」隔开的几项也算清单
    one = [f for f in found if f["where"].startswith("friend")]
    assert len(one) == 1 and "整条是同时段字幕「最近我确实发现 他们不怎么收茅台了」" in one[0]["msg"]


def test_dup_text_skips_without_subtitles(ep12):
    b = copy.deepcopy(ep12)
    b["subs"] = None
    assert reminders(b, "画面字查重") == []


def test_dup_text_exemptions(ep12):
    """同一条字：改成金色 / 宋体定义词 / 加数字，就不再报"""
    for patch in ({"color": "gold"}, {"font": "song"}, {"text": "不怎么收茅台了 · 11 月"}):
        b = copy.deepcopy(ep12)
        it = next(i for i in scene(b, "friend")["items"] if i.get("text") == "不怎么收茅台了")
        it.update(patch)
        assert not any(f["where"].startswith("friend") for f in reminders(b, "画面字查重")), patch
