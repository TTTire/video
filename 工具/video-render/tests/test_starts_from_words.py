"""starts_from_words.py 回放：拿 6 期手填的要点起点表（tests/fixtures/starts/）对自动对齐，量误差和置信度。
在 工具/video-render 下跑：python -m pytest tests/test_starts_from_words.py -q
讲稿卡和 words.json 在选题文件夹里（路径见 fixtures/starts/index.json，相对工作区根目录），本机没有的那期跳过。
"""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import starts_from_words as sfw  # noqa: E402
from card import parse_card  # noqa: E402
from common import ROOT, WORKSPACE  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "starts")
INDEX = json.load(open(os.path.join(FIX, "index.json"), encoding="utf-8"))["episodes"]
EPS = {e["ep"]: e for e in INDEX if all(os.path.exists(os.path.join(WORKSPACE, e[k])) for k in ("card", "words"))}
pytestmark = pytest.mark.skipif(not EPS, reason="本机没有选题文件夹里的讲稿卡 / words.json")

# ep9、ai05 的手填表和 words.json 不在同一条时间线上：手填的每个起点都正好是成片中文字幕某一条的开头，填的是成片用的 A-roll
# （ep9 349.14 s、ai05 362.65 s）；words.json 是更早的 A-roll粗剪（352.80 s / 365.60 s），两版之间剪短过几处停顿。
# 按字幕文字对到 words 上，手填表比 words 早：ep9 从 2.1 起 1.17 s、3.1 起 2.64 s、3.2 起 3.67 s；
# ai05 从 2.4 起 1.33 s、2.10 起 2.07 s、3.1 起 2.23 s。扣掉这些偏移，自动对齐的起点每条都差 −0.10 s（就是提前的 0.1 秒）。
# 这两期只拿第一处偏移之前的要点算误差（手填的 end 也不是最后一个字说完，不算）。
SAME_TIMELINE_UNTIL = {"ep9": "2.0", "ai05": "2.3"}


def load(e):
    points = parse_card(os.path.join(WORKSPACE, e["card"]))
    words = json.load(open(os.path.join(WORKSPACE, e["words"]), encoding="utf-8"))
    gold = {k: sfw.seconds(v) for k, v in json.load(open(os.path.join(FIX, e["ep"], "starts.json"), encoding="utf-8")).items()}
    if e["ep"] in SAME_TIMELINE_UNTIL:
        ids = list(gold)
        gold = {k: gold[k] for k in ids[:ids.index(SAME_TIMELINE_UNTIL[e["ep"]]) + 1]}
    return points, words, gold


def errors(points, words, gold):
    """→ [(id, 自动 − 手填, 置信度)]"""
    starts, conf, _ = sfw.align(points, words)
    return [(i, starts[i] - gold[i], conf[i]) for i in gold if i in starts]


def flagged(rows):
    return sum(c < sfw.LOW for _, _, c in rows)


@pytest.fixture(scope="module")
def data():
    return {ep: load(e) for ep, e in EPS.items()}


@pytest.fixture(scope="module")
def results(data):
    return {ep: errors(*d) for ep, d in data.items()}


@pytest.mark.parametrize("ep", [e["ep"] for e in INDEX])
def test_episode_error(results, ep):
    if ep not in results: pytest.skip(f"本机没有 {ep} 的讲稿卡 / words.json")
    a = [abs(e) for _, e, _ in results[ep]]
    assert sfw.pct(a, .5) <= 0.5 and sfw.pct(a, .95) <= 1.5, f"{ep}：中位数 {sfw.pct(a, .5):.2f} s，95 分位 {sfw.pct(a, .95):.2f} s"


def test_overall_error(results):
    """目标（计划 4.1）：中位数 ≤ 0.5 s、95 分位 ≤ 1.5 s，达到了，按目标卡。
    现在 152 条：中位数 0.10 s、95 分位 0.10 s（ep9–AI06 手填的起点没提前 0.1 秒，所以都差 −0.10），
    最大 0.49 s（ep10 手填的 end 比最后一个字说完早 0.49 s）；另加一道回归线：没有哪条差过 1 秒"""
    a = [abs(e) for rows in results.values() for _, e, _ in rows]
    worst = max((abs(e), ep, i) for ep, rows in results.items() for i, e, _ in rows)
    assert sfw.pct(a, .5) <= 0.5 and sfw.pct(a, .95) <= 1.5, f"中位数 {sfw.pct(a, .5):.2f} s，95 分位 {sfw.pct(a, .95):.2f} s"
    assert worst[0] <= 1.0, f"{worst[1]} {worst[2]} 差了 {worst[0]:.2f} s"


def test_confidence_real(results):
    """真实数据：误差 > 1.5 s 的大多标了低置信（现在一条都没有），标低的不超过两成（现在 10 / 152）"""
    rows = [r for rs in results.values() for r in rs]
    big = [r for r in rows if abs(r[1]) > 1.5]
    assert flagged(big) >= 2 / 3 * len(big)
    assert flagged(rows) <= 0.2 * len(rows), f"{flagged(rows)} / {len(rows)} 条标了低置信"


def test_confidence_rewritten_points(data):
    """真实数据里没有大错，造一些：每期每 6 条要点换 1 条成下一期卡上的要点（这条录的时候完全没照卡讲）。
    误差 > 1.5 s 的至少四分之三要标低置信（现在 16 / 16），对得准的被标低不超过三成（现在 18%）"""
    eps = sorted(data)
    rows = []
    for n, ep in enumerate(eps):
        points, words, gold = data[ep]
        other = [p["text"] for p in data[eps[(n + 1) % len(eps)]][0] if p["n"]]
        pts = [dict(p, text=other[j % len(other)]) if p["n"] and p["id"] != "0.1" and j % 6 == 3 else p
               for j, p in enumerate(points)]
        rows += errors(pts, words, gold)
    big = [r for r in rows if abs(r[1]) > 1.5]
    good = [r for r in rows if abs(r[1]) <= 0.5]
    assert len(big) >= 5, "换了要点也没对错，这个测试没测到东西"
    assert flagged(big) >= 0.75 * len(big), f"误差 > 1.5 s 的 {len(big)} 条只标了 {flagged(big)} 条"
    assert flagged(good) <= 0.3 * len(good), f"对得准的 {len(good)} 条标了 {flagged(good)} 条"


def test_wrong_card_is_low(data):
    """讲稿卡拿错（用下一期的卡）：除了固定的 0.1，至少四分之三标低置信（现在每期 85%–100%）"""
    eps = sorted(data)
    for n, ep in enumerate(eps):
        points = data[eps[(n + 1) % len(eps)]][0]
        _, conf, _ = sfw.align(points, data[ep][1])
        ids = [p["id"] for p in points if p["id"] != "0.1" and not sfw.skipped(p)]
        low = sum(conf[i] < sfw.LOW for i in ids)
        assert low >= 0.75 * len(ids), f"{ep} 配 {eps[(n + 1) % len(eps)]} 的卡：{len(ids)} 条只有 {low} 条低置信"


def test_skipped_point(data):
    """ep10 的 3.4 录的时候跳过了：标了 ⊘跳过 直接取下一条的时间；没标也要认出来（和 3.5 同一时间、低置信）"""
    if "ep10" not in data: pytest.skip("本机没有 ep10")
    points, words, _ = data["ep10"]
    starts, conf, snippet = sfw.align(points, words)
    assert starts["3.4"] == starts["3.5"] and snippet["3.4"] == "（⊘跳过）"
    starts, conf, _ = sfw.align([dict(p, text=p["text"].replace("⊘跳过", "")) for p in points], words)
    assert starts["3.4"] == starts["3.5"] and conf["3.4"] < sfw.LOW


def test_table_valid_for_make_timeline(data):
    """id 和讲稿卡一致、时间不往回走、end 晚于最后一条（make_timeline.py 查的那几条）"""
    for ep, (points, words, _) in data.items():
        starts, conf, snippet = sfw.align(points, words)
        ids = [p["id"] for p in points]
        assert list(starts) == ids + ["end"] == list(conf) == list(snippet), ep
        assert all(starts[a] <= starts[b] for a, b in zip(ids, ids[1:])), ep
        assert starts["end"] > starts[ids[-1]], ep
        assert all(isinstance(t, float) for t in starts.values()) and all(0 <= c <= 1 for c in conf.values()), ep


def test_cli_keeps_hand_edited_table(tmp_path):
    """已有一张手改过的表：不加 --force 不覆盖；make_timeline 生成的空表照写"""
    if "ai07" not in EPS: pytest.skip("本机没有 AI07")
    e = EPS["ai07"]
    out = tmp_path / "starts.json"
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "starts_from_words.py"),
           os.path.join(WORKSPACE, e["card"]), os.path.join(WORKSPACE, e["words"]), "ai07", "--out", str(out)]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    run = lambda *extra: subprocess.run(cmd + list(extra), capture_output=True, text=True, encoding="utf-8", env=env, cwd=ROOT)

    out.write_text(json.dumps({"0.1": None, "end": None}), encoding="utf-8")
    r = run("--eval", os.path.join(FIX, "ai07", "starts.json"))
    assert r.returncode == 0, r.stderr
    assert "要手对" in r.stdout and "95 分位" in r.stdout
    table = json.loads(out.read_text(encoding="utf-8"))
    assert list(table) == [p["id"] for p in parse_card(os.path.join(WORKSPACE, e["card"]))] + ["end"]
    auto = table["2.8"]

    table["2.8"] = "04:30.00"          # 手改一条
    out.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    r = run()
    assert r.returncode != 0 and "--force" in r.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["2.8"] == "04:30.00"

    assert run("--force").returncode == 0
    assert json.loads(out.read_text(encoding="utf-8"))["2.8"] == auto
