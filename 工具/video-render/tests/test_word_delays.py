"""word_delays.py：photo.json 里挂了词（word / nth）的字按粗剪的逐字时间定 delay；找不到词要报；重剪以后按新转写重新对到同一个词上；
check_ep.py 对挂词的字：找不到、delay 和词对不上都拦。
在 工具/video-render 下跑：python -m pytest tests/test_word_delays.py
"""
import copy
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import check_ep  # noqa: E402
import recut  # noqa: E402
import word_delays  # noqa: E402

FPS = 30


def words_json(tokens):
    """[(字, 起, 止)] → words.json 的样子（一个 Whisper 分段）"""
    return {"segments": [{"id": 0, "start": tokens[0][1], "end": tokens[-1][2], "text": "".join(t[0] for t in tokens),
                          "words": [{"word": w, "start": a, "end": b, "prob": 1.0} for w, a, b in tokens]}]}


# 一条要点（10.0 秒起）：「原价要抢，要抽签，抢到的人很少」；「抢」出现三次，「抽签」一次
TOKENS = [("原", 10.1, 10.3), ("价", 10.3, 10.5), ("要", 10.6, 10.8), ("抢,", 10.8, 11.1), ("要", 11.3, 11.5), ("抽", 11.5, 11.7), ("签,", 11.7, 11.9),
          ("抢", 12.2, 12.4), ("到", 12.4, 12.5), ("的", 12.5, 12.6), ("人", 12.6, 12.8), ("很", 12.9, 13.0), ("少", 13.0, 13.3)]
TL = {"fps": 30, "total": 600, "scenes": [{"scene": "a", "from": 300, "dur": 300, "steps": [0, 150]}], "points": {"2.1": 300, "2.2": 450}, "source": "starts"}
SPEC = {"photos": "x/photos", "chapterPhoto": "S01", "scenes": [{"id": "a", "photo": "S01", "items": [
    {"type": "h", "text": "要抢 · 要抽签", "at": 0, "delay": 5, "word": "抽签"},
    {"type": "h", "text": "抢到的人很少", "at": 0, "delay": 0, "word": "抢", "nth": 2},
    {"type": "h", "text": "没挂词的", "at": 0, "delay": 10},
]}]}


@pytest.fixture
def words(tmp_path):
    p = tmp_path / "x-粗剪.words.json"
    p.write_text(json.dumps(words_json(TOKENS), ensure_ascii=False), encoding="utf-8")
    return word_delays.load_words(str(p))


def test_resolve_writes_delay_on_word_onset_minus_lead(words):
    spec = copy.deepcopy(SPEC)
    changes, errors = word_delays.resolve(spec, TL, words)
    assert errors == []
    items = spec["scenes"][0]["items"]
    assert items[0]["delay"] == round(11.5 * FPS) - word_delays.LEAD_DEFAULT - 300     # 「抽」开口 11.5 秒，提前 LEAD 帧
    assert items[1]["delay"] == round(12.2 * FPS) - word_delays.LEAD_DEFAULT - 300     # nth=2：第二个「抢」（12.2 秒），不是第一个（10.8）
    assert items[2]["delay"] == 10                                                     # 没挂词的不动
    assert [c[:3] for c in changes] == [("a", "要抢 · 要抽签", "抽签"), ("a", "抢到的人很少", "抢")]
    assert word_delays.resolve(spec, TL, words) == ([], [])                            # 再跑一遍没有改动


def test_slam_lands_on_the_word(words):
    """砸入第 7 帧才撞上：提前 7 帧，撞上那一帧 = 词开口"""
    spec = {"scenes": [{"id": "a", "photo": "S01", "items": [{"type": "slam", "text": "抽签", "at": 0, "word": "抽签"}]}]}
    word_delays.resolve(spec, TL, words)
    assert 300 + spec["scenes"][0]["items"][0]["delay"] + 7 == round(11.5 * FPS)


def test_missing_word_and_bad_nth_are_reported(words):
    spec = {"scenes": [{"id": "a", "photo": "S01", "items": [
        {"type": "h", "text": "一", "at": 0, "word": "茅台"},
        {"type": "h", "text": "二", "at": 0, "word": "抢", "nth": 4},
        {"type": "h", "text": "三", "at": 1, "word": "抽签"},     # 第 2 条要点（15 秒起）里没有这个词
    ]}]}
    changes, errors = word_delays.resolve(spec, TL, words)
    assert changes == [] and [e[1] for e in errors] == ["一", "二", "三"]
    assert "没有「茅台」" in errors[0][3] and "只出现 2 次，nth 写的是 4" in errors[1][3] and "15.0–20.0 秒" in errors[2][3]
    assert all("delay" not in it for it in spec["scenes"][0]["items"])


def test_check_ep_blocks_unresolved_or_stale_word(words):
    b = {"ep": "x", "spec": copy.deepcopy(SPEC), "tl": TL, "smap": None, "starts": None, "folder": None, "card": None, "checklist": None,
         "points": None, "manifest": {}, "custom": "", "subs": None, "words": words, "concepts": []}
    b["spec"]["scenes"][0]["items"][0]["delay"] = 999                       # 挂了词、delay 还是手填的
    b["spec"]["scenes"][0]["items"][1]["word"] = "茅台"                     # 词不在这条要点里
    R, _ = check_ep.check(b, "draft")
    found = [f for f in R.items if f["kind"] == "挂词"]
    assert [f["level"] for f in found] == ["拦", "拦"]
    assert "delay 该是 42、现在是 999" in found[0]["msg"] and "没有「茅台」" in found[1]["msg"]
    word_delays.resolve(b["spec"], TL, words)
    b["spec"]["scenes"][0]["items"][1]["word"] = "抢"
    word_delays.resolve(b["spec"], TL, words)
    R, _ = check_ep.check(b, "draft")
    assert not any(f["kind"] == "挂词" for f in R.items)


def keeps_of(cuts, dur):
    keeps, pos, t = [], 0.0, 0.0
    for a, b in cuts:
        keeps.append({"src_start": pos, "src_end": a, "dst_start": t, "dst_end": t + a - pos})
        t += a - pos
        pos = b
    keeps.append({"src_start": pos, "src_end": dur, "dst_start": t, "dst_end": t + dur - pos})
    return keeps


def test_recut_keeps_word_anchor(tmp_path):
    """旧粗剪上「抽签」在 11.5 秒；重剪新剪掉粗剪 11.0–11.3 秒（「抢，」后面的气口）。cut.py 会按映射重定时 words.json，
    make_timeline 按挪过的起点表重写时间轴；再 resolve 一遍，字还落在「抽」开口那一帧（新粗剪上 11.2 秒）"""
    old, new = keeps_of([], 100), keeps_of([(11.0, 11.3)], 100)
    f = recut.mover(old, new)
    moved = [(w, f(a), f(b, "end")) for w, a, b in TOKENS]            # cut.py 重定时逐字时间
    p = tmp_path / "y-粗剪.words.json"
    p.write_text(json.dumps(words_json(moved), ensure_ascii=False), encoding="utf-8")
    new_words = word_delays.load_words(str(p))
    spec = copy.deepcopy(SPEC)
    word_delays.resolve(spec, TL, word_delays.load_words(str(_dump(tmp_path, TOKENS))))   # 旧粗剪上先对一遍
    assert spec["scenes"][0]["items"][0]["delay"] == 42
    new_tl = copy.deepcopy(TL)                                          # 要点起点（10 秒）在剪点之前，不动；场景时长短了 9 帧
    new_tl["scenes"][0]["dur"] -= 9
    recut.move_delays(spec, TL, new_tl, f)                              # 没挂词的字按映射挪
    changes, errors = word_delays.resolve(spec, new_tl, new_words)     # 挂了词的字按新转写重新对
    assert errors == []
    it = spec["scenes"][0]["items"][0]
    assert 300 + it["delay"] + word_delays.LEAD_DEFAULT == round(f(11.5) * FPS) == round(11.2 * FPS)
    assert spec["scenes"][0]["items"][2]["delay"] == 10                 # 剪点在它后面（10.33 秒 < 11.0），不动


def test_lost_word_after_recut_is_an_error(tmp_path):
    """新剪掉的那段正好是「抽签」：词没了，resolve 报错、delay 不动，让人换个词"""
    old, new = keeps_of([], 100), keeps_of([(11.4, 12.0)], 100)
    f = recut.mover(old, new)
    kept = [(w, f(a), f(b, "end")) for w, a, b in TOKENS if not (11.4 <= a < 12.0)]
    spec = copy.deepcopy(SPEC)
    changes, errors = word_delays.resolve(spec, TL, word_delays.load_words(str(_dump(tmp_path, kept))))
    assert [e[1] for e in errors] == ["要抢 · 要抽签"] and spec["scenes"][0]["items"][0]["delay"] == 5


def _dump(tmp_path, tokens):
    p = tmp_path / f"w{len(tokens)}.words.json"
    p.write_text(json.dumps(words_json(tokens), ensure_ascii=False), encoding="utf-8")
    return p
