"""recut.py / edit_cuts.py：改剪点以后，旧粗剪上的时间（起点、字的出现时间、字幕）换到新粗剪上还对着同一句话。
在 工具/video-render 下跑：python -m pytest tests/test_recut.py
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "aroll-prep", "scripts"))
import edit_cuts  # noqa: E402
import recut  # noqa: E402

FPS = 30


def keeps_of(cuts, dur):
    """同步素材 0–dur 秒，剪掉 cuts → cut.py 那样的 keeps"""
    keeps, pos, t = [], 0.0, 0.0
    for a, b in cuts:
        keeps.append({"src_start": pos, "src_end": a, "dst_start": t, "dst_end": t + a - pos})
        t += a - pos
        pos = b
    keeps.append({"src_start": pos, "src_end": dur, "dst_start": t, "dst_end": t + dur - pos})
    return keeps


OLD = keeps_of([(10, 12), (50, 51)], 100)          # 粗剪 0–97 秒
CUT_MORE = keeps_of([(10, 12), (30, 30.5), (50, 51)], 100)
RESTORE = keeps_of([(10, 12)], 100)


def test_new_cut_moves_later_times_and_snaps_inside():
    f = recut.mover(OLD, CUT_MORE)
    assert f(25) == pytest.approx(25)               # 新剪点（同步素材 30 秒）之前不动
    assert f(29) == pytest.approx(28.5)             # 之后整体提前 0.5 秒
    assert f(28.2) == pytest.approx(28)             # 落在新剪掉那段里 → 挪到剪点
    assert f(10, "start") == pytest.approx(10) and f(10, "end") == pytest.approx(10)


def test_restored_cut_separates_start_and_end_sides():
    f = recut.mover(OLD, RESTORE)
    assert f(48, "end") == pytest.approx(48)        # 「上一句说完」留在放回来那段前面
    assert f(48, "start") == pytest.approx(49)      # 「开口」跟着后面那句，放回来的 1 秒排在它前面
    back, gone = recut.changed_regions(OLD, RESTORE)
    assert back == [pytest.approx((48, 49))] and gone == []


def test_changed_regions_ignores_frame_rounding():
    jitter = [{**k, "src_start": k["src_start"] + 0.01, "dst_end": k["dst_end"] - 0.01} for k in OLD]
    assert recut.changed_regions(OLD, jitter) == ([], [])
    back, gone = recut.changed_regions(OLD, CUT_MORE)
    assert back == [] and gone == [pytest.approx((28, 28.5))]


def test_starts_chapter_and_end_use_end_side():
    f = recut.mover(OLD, RESTORE)
    moved = recut.move_starts({"0.1": "00:00.00", "1.0": "00:48.00", "1.1": "00:48.00", "end": "01:30.00"}, f)
    assert moved == {"0.1": "00:00.00", "1.0": "00:48.00", "1.1": "00:49.00", "end": "01:31.00"}


def test_cue_inside_new_cut_is_dropped():
    f = recut.mover(OLD, CUT_MORE)
    moved, dropped = recut.move_cues([(20.0, 27.0, "前一句"), (28.1, 28.4, "嗯"), (28.6, 33.0, "后一句")], f)
    assert dropped == [2]
    assert moved[0][:2] == pytest.approx((20.0, 27.0)) and moved[2][:2] == pytest.approx((28.1, 32.5))


def test_delays_follow_the_speech():
    """场景 a 三条要点（0 / 10 / 20 秒）；新剪掉粗剪 28–28.5 秒（在第 3 条要点里）。每个 delay 换完，
    字出现的绝对时间 = 旧时间换到新粗剪上的时间"""
    f = recut.mover(OLD, CUT_MORE)
    old_tl = {"scenes": [{"scene": "a", "from": 0, "dur": 900, "steps": [0, 300, 600]}]}
    pts = [0.0, 10.0, 20.0]
    new_from = round(f(pts[0]) * FPS)
    new_tl = {"scenes": [{"scene": "a", "from": new_from, "dur": 885, "steps": [round(f(p) * FPS) - new_from for p in pts]}]}
    spec = {"scenes": [{"id": "a", "swap": {"at": 2, "delay": 280}, "doc": {"beats": [{"at": 2, "delay": 290}]}, "items": [
        {"type": "h", "at": 2, "delay": 270, "until": 2, "untilDelay": 285},
        {"type": "h", "at": 1, "delay": 100, "strikeAt": 2, "strikeDelay": 295},
        {"type": "graph", "at": 1, "nodes": [{"at": 1, "delay": 300}, {"at": 0}], "edges": [{"at": 1, "delay": 260}]},
    ]}]}
    old_abs = {  # (对象, delay 字段, 要点下标) → 旧绝对帧
        "swap": 600 + 280, "beat": 600 + 290, "h": 600 + 270, "until": 600 + 285, "early": 300 + 100,
        "strike": 600 + 295, "node": 600 + 300, "edge": 600 + 260}
    n = recut.move_delays(spec, old_tl, new_tl, f)
    sc, w = spec["scenes"][0], new_tl["scenes"][0]
    got = {"swap": w["steps"][2] + sc["swap"]["delay"], "beat": w["steps"][2] + sc["doc"]["beats"][0]["delay"],
           "h": w["steps"][2] + sc["items"][0]["delay"], "until": w["steps"][2] + sc["items"][0]["untilDelay"],
           "early": w["steps"][1] + sc["items"][1]["delay"], "strike": w["steps"][2] + sc["items"][1]["strikeDelay"],
           "node": w["steps"][2] + sc["items"][2]["nodes"][0]["delay"], "edge": w["steps"][2] + sc["items"][2]["edges"][0]["delay"]}
    for k, fr in old_abs.items():
        assert w["from"] + got[k] == pytest.approx(round(f(fr / FPS) * FPS), abs=1), k
    assert sc["items"][1]["delay"] == 100                      # 第 2 条要点里没剪，不动
    assert "delay" not in sc["items"][2]["nodes"][1]            # 没写 delay 的节点跟着元素走，不加字段
    assert n == 7


MD = """# 剪切清单
- 状态: 已执行（成片 01:37.000）

| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |
|---|---|---|---|---|---|---|
| 1 | 00:10.000 | 00:12.000 | 2.00 | 停顿 | 静音 2.0s | 删 |
| 2 | 00:50.000 | 00:50.600 | 0.60 | 重说 | 前一遍 | 删 |
| 3 | 00:50.500 | 00:51.000 | 0.50 | 垫字 | 「呃」 | 删 |
"""
MAPPING = {"source": "src.mp4", "keeps": OLD, "cuts": [
    {"n": [1], "orig": [10, 12], "start": 10, "end": 12}, {"n": [2, 3], "orig": [50, 51], "start": 50, "end": 51}]}


def test_edit_cuts_delete_appends_row_in_source_time():
    text, notes = edit_cuts.edit(MD, MAPPING, [(28.0, 28.5)], [])
    assert "| 4 | 00:30.000 | 00:30.500 | 0.50 | 审看 | 粗剪 00:28.00–00:28.50 删 | 删 |" in text
    assert "状态: 草稿（审看改过，待重剪）" in text
    assert text.index("| 3 |") < text.index("| 4 |")


def test_edit_cuts_keep_restores_all_merged_rows():
    text, notes = edit_cuts.edit(MD, MAPPING, [], [48.3])
    assert "| 2 | 00:50.000 | 00:50.600 | 0.60 | 重说 | 前一遍 | 留 |" in text
    assert "| 3 | 00:50.500 | 00:51.000 | 0.50 | 垫字 | 「呃」 | 留 |" in text
    assert "| 1 | 00:10.000 | 00:12.000 | 2.00 | 停顿 | 静音 2.0s | 删 |" in text


def test_edit_cuts_keep_far_from_any_cut_fails():
    with pytest.raises(ValueError, match="没有剪点"):
        edit_cuts.edit(MD, MAPPING, [], [30.0])


def test_snapshot_restores_before_rerun(tmp_path):
    """recut 跑到一半出错：起点表、字幕已经挪过、剪辑映射已经换成新的。重跑时必须先拷回改前的，不然新映射被当成旧映射，字全挪错"""
    files = {n: tmp_path / n for n in ("剪辑映射.json", "starts.json", "x-中文字幕.srt")}
    for n, p in files.items():
        p.write_text(f"改前 {n}", encoding="utf-8")
    bak = tmp_path / "recut-改前"
    assert recut.snapshot(str(bak), [str(p) for p in files.values()]) is False
    for n, p in files.items():
        p.write_text(f"挪了一半 {n}", encoding="utf-8")
    assert recut.snapshot(str(bak), [str(p) for p in files.values()]) is True
    assert all(p.read_text(encoding="utf-8") == f"改前 {n}" for n, p in files.items())
