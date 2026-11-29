"""阶段 5 剪点规则的小测试：现造 words.json + 合成音频（numpy 写 wav，ffmpeg 读），每条规则一个用例。

用法: .venv/Scripts/python.exe -m unittest tests.test_propose_rules -v   （在 工具/aroll-prep 下）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import propose_cuts as pc  # noqa: E402

SR = 16000
CHAR = 0.2          # 每个字 0.2s
SPEECH_DB = -20.0
FLOOR_DB = -70.0


def amp(db: float) -> float:
    return 10 ** (db / 20)


class Talk:
    """一段合成口播：sentence() 按字排时间，render() 出 words.json + wav。"""

    def __init__(self, tmp: Path, duration: float):
        self.tmp, self.duration = tmp, duration
        self.segments: list[dict] = []
        self.spans: list[tuple[float, float, float]] = []   # (起, 止, dB)
        self.rng = np.random.default_rng(7)

    def sentence(self, start: float, text: str, char: float = CHAR, seg: int | None = None, voiced: bool = True,
                 hold: dict | None = None) -> float:
        """从 start 起一字 char 秒连着说；hold = {字: 时长} 把某个字拖长。返回说完的时刻。"""
        words, t = [], start
        for ch in text:
            if ch in "，。？！,.?!、；;":
                words[-1]["word"] += ch
                continue
            d = (hold or {}).get(ch, char)
            words.append({"word": ch, "start": round(t, 3), "end": round(t + d, 3), "prob": 1.0})
            t += d
        sid = len(self.segments) if seg is None else seg
        self.segments.append({"id": sid, "start": words[0]["start"], "end": words[-1]["end"], "text": text, "words": words})
        if voiced:
            self.spans.append((start, t, SPEECH_DB))
        return t

    def sound(self, start: float, end: float, db: float) -> None:
        """没有字的声音：杂音、气口。"""
        self.spans.append((start, end, db))

    def render(self, name: str = "talk") -> tuple[Path, Path]:
        n = int(self.duration * SR)
        x = self.rng.standard_normal(n) * amp(FLOOR_DB)
        for a, b, db in self.spans:
            i, j = int(a * SR), int(b * SR)
            x[i:j] = self.rng.standard_normal(j - i) * amp(db)
        wav = self.tmp / f"{name}.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        words = self.tmp / f"{name}.words.json"
        words.write_text(json.dumps({"media": f"{name}.wav", "duration": self.duration, "segments": self.segments},
                                    ensure_ascii=False), encoding="utf-8")
        return words, wav


def propose(talk: Talk, seams=(), **kw):
    words_json, wav = talk.render()
    data = json.loads(words_json.read_text(encoding="utf-8"))
    words, dropped = pc.flat_words(data)
    sil = pc.Silence.from_media(wav)
    items, extras = pc.propose(words, sil=sil, duration=talk.duration, seams=list(seams), **kw)
    return items, extras, words, dropped


def of_type(items, t):
    return [it for it in items if it["type"] == t]


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aroll-rules-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def near(self, a, b, tol=0.035, msg=""):
        self.assertLess(abs(a - b), tol, f"{msg} {a:.3f} vs {b:.3f}")

    # ---------------------------------------------------------------- 停顿
    def test_pause_compression_sentence_and_clause(self):
        t = Talk(self.tmp, 20.0)
        e1 = t.sentence(0.5, "今天我们聊一个问题。")          # 句末停顿 1.5s → 压到 0.35
        e2 = t.sentence(e1 + 1.5, "答案其实很简单，")          # 逗号停顿 0.6s → 压到 0.25
        e3 = t.sentence(e2 + 0.6, "就是这样做。")              # 句末停顿 0.5s → 不动
        e4 = t.sentence(e3 + 0.5, "下一句话还在，")            # 逗号停顿 0.5s → 不动（< 0.55）
        t.sentence(e4 + 0.5, "最后一句。")
        items, _, _, _ = propose(t)
        pauses = of_type(items, "停顿")
        self.assertEqual(len(pauses), 2, [it["note"] for it in pauses])
        self.near(pauses[0]["start"], e1 + pc.PAUSE_KEEP / 2, msg="句末停顿起")
        self.near(pauses[0]["end"], e1 + 1.5 - pc.PAUSE_KEEP / 2, msg="句末停顿止")
        self.near(pauses[1]["start"], e2 + pc.CLAUSE_KEEP / 2, msg="逗号停顿起")
        self.near(pauses[1]["end"], e2 + 0.6 - pc.CLAUSE_KEEP / 2, msg="逗号停顿止")
        self.assertIn("留 0.25s", pauses[1]["note"])

    def test_burst_inside_pause_is_bridged(self):
        t = Talk(self.tmp, 12.0)
        e1 = t.sentence(0.5, "这句说完了。")
        t.sound(e1 + 0.5, e1 + 0.65, -25.0)                  # 0.15s 咂嘴声，没有字
        t.sentence(e1 + 1.0, "下一句开始。")                  # 静音 0.5 + 短响 0.15 + 静音 0.35 = 1.0s
        items, _, _, _ = propose(t)
        pauses = of_type(items, "停顿")
        self.assertEqual(len(pauses), 1, [it["note"] for it in pauses])
        self.near(pauses[0]["start"], e1 + pc.PAUSE_KEEP / 2)
        self.near(pauses[0]["end"], e1 + 1.0 - pc.PAUSE_KEEP / 2)
        self.assertIn("短响", pauses[0]["note"])

    def test_burst_right_before_next_sentence_is_cut_whole(self):
        """AI07 1:47 那种：停顿 0.55s，紧接一下 0.2s 咂嘴，再隔 0.1s 就开口。两边各留一半会留下半下咂嘴；要整下删掉，总共还是留 0.35s"""
        t = Talk(self.tmp, 12.0)
        e1 = t.sentence(0.5, "这句说完了。")
        t.sound(e1 + 0.55, e1 + 0.75, -25.0)
        t.sentence(e1 + 0.85, "下一句开始。")
        items, _, _, _ = propose(t)
        pauses = of_type(items, "停顿")
        self.assertEqual(len(pauses), 1, [it["note"] for it in pauses])
        self.assertGreaterEqual(pauses[0]["end"], e1 + 0.75 - 0.02, "咂嘴要整下删掉")
        self.assertLess(pauses[0]["end"], e1 + 0.85, "不碰下一句")
        kept = (pauses[0]["start"] - e1) + (e1 + 0.85 - pauses[0]["end"])
        self.near(kept, pc.PAUSE_KEEP, tol=0.05, msg="留下的停顿")

    def test_breath_inside_sentence_is_U4(self):
        t = Talk(self.tmp, 12.0)
        e1 = t.sentence(0.5, "数据中心一个季度")
        t.sound(e1, e1 + 0.5, -38.0)                          # 0.5s 气口：有声但不到 -45
        t.sentence(e1 + 0.5, "的营收也达到了一千亿。")
        items, extras, _, _ = propose(t)
        breath = of_type(items, "气口")
        self.assertEqual(len(breath), 1, [it["type"] + it["note"] for it in items])
        self.assertIn("U4", breath[0]["flags"])
        self.near(breath[0]["start"], e1 + 0.05)
        self.near(breath[0]["end"], e1 + 0.5 - 0.05)
        self.assertEqual(of_type(items, "停顿"), [])

    # ---------------------------------------------------------------- 片头 / 片尾 / 章间
    def test_head_tail_and_chapter_margins(self):
        t = Talk(self.tmp, 40.0)
        t.sentence(1.0, "喂喂喂")                              # 试音
        e1 = t.sentence(3.0, "第一章的最后一句话。")
        t.sentence(e1 + 2.5, "喂喂")                           # 接缝后的试音
        s2 = e1 + 6.0
        e2 = t.sentence(s2, "第二章从这里开始。")
        items, extras, _, _ = propose(t, seams=[e1 + 3.0])
        head, tail, ch = of_type(items, "片头"), of_type(items, "片尾"), of_type(items, "章间")
        self.assertEqual((len(head), len(tail), len(ch)), (1, 1, 1), [it["type"] for it in items])
        self.assertEqual(head[0]["start"], 0.0)
        self.near(head[0]["end"], 3.0 - pc.HEAD_LEAD, msg="片头")
        self.near(tail[0]["start"], e2 + pc.TAIL_KEEP, msg="片尾")
        self.assertEqual(tail[0]["end"], 40.0)
        self.near(ch[0]["start"], e1 + pc.CH_BEFORE, msg="章间起")
        self.near(ch[0]["end"], s2 - pc.CH_AFTER, msg="章间止")
        self.assertIn("喂喂", ch[0]["note"])
        self.assertEqual(of_type(items, "闲话"), [], "试音该并进片头 / 章间")

    # ---------------------------------------------------------------- 重说
    def test_retake_chain_keeps_last_take(self):
        t = Talk(self.tmp, 24.0)
        e0 = t.sentence(1.0, "这里是像素呼吸。")
        t.sentence(e0 + 1.0, "我们先把时间线摆齐。")
        t.sentence(e0 + 4.0, "我们先把时间线理齐，")
        s3 = e0 + 7.0
        t.sentence(s3, "我们先把时间线理齐，然后再看数字。")
        items, _, words, _ = propose(t)
        rt = of_type(items, "重说")
        self.assertEqual(len(rt), 1, [it["type"] + it["note"] for it in items])
        self.assertIn("3遍留最后一遍", rt[0]["note"])
        self.near(rt[0]["start"], e0 + pc.JOIN_BEFORE, msg="前一句说完后留 0.17s")
        self.near(rt[0]["end"], s3 - pc.JOIN_AFTER, msg="留下那遍开口前")
        kept = [w["word"] for w in words if w["start"] >= rt[0]["end"]]
        self.assertEqual("".join(kept)[:9], "我们先把时间线理齐")
        self.assertEqual(rt[0].get("flags"), None)

    def test_fragment_restart_and_content_between(self):
        t = Talk(self.tmp, 20.0)
        e0 = t.sentence(1.0, "这里是像素呼吸。")
        t.sentence(e0 + 1.0, "第一反应")                       # 起头卡住
        e2 = t.sentence(e0 + 2.5, "正常人看到这则新闻，")       # 正文的前半句
        t.sentence(e2 + 0.3, "第一反应是回收商在炒作。")        # 完整的一句
        items, _, _, _ = propose(t)
        cuts = [it for it in items if it["type"] in ("重说", "残句")]
        self.assertEqual(len(cuts), 1, [it["type"] + it["note"] for it in items])
        self.near(cuts[0]["end"], e0 + 2.5 - pc.JOIN_AFTER, msg="只删起头，正文留着")
        self.assertIn("U1", cuts[0]["flags"])

    def test_parallel_phrasing_not_cut(self):
        t = Talk(self.tmp, 20.0)
        e1 = t.sentence(1.0, "买的人少了，")
        t.sentence(e1 + 0.4, "那卖的人呢？")                  # 相似度低：不是重说
        e3 = t.sentence(6.0, "因为能力强的人拿到它便宜，")
        t.sentence(e3 + 0.05, "而能力弱的人拿到它很贵。")       # 边缘相似度 + 接点没有停顿 → 留
        items, _, _, _ = propose(t)
        rt = [it for it in items if it["type"] in ("重说", "残句")]
        self.assertEqual([it["action"] for it in rt], ["留"], [it["note"] for it in rt])
        self.assertIn("U1", rt[0]["flags"])
        self.assertIn("U5", rt[0]["flags"])

    def test_edge_similarity_is_flagged_U1(self):
        t = Talk(self.tmp, 20.0)
        e0 = t.sentence(1.0, "这里是像素呼吸。")
        t.sentence(e0 + 1.0, "可公司那边，")
        t.sentence(e0 + 3.0, "可面试公司那边却在往回走，")
        items, _, _, _ = propose(t)
        rt = [it for it in items if it["type"] in ("重说", "残句")]
        self.assertEqual(len(rt), 1, [it["type"] + it["note"] for it in items])
        self.assertEqual(rt[0]["action"], "删")
        self.assertIn("U1", rt[0]["flags"])
        self.assertTrue(pc.SIM_BAND <= rt[0]["rp"] < pc.SIM_AUTO, rt[0]["rp"])

    def test_numbers_differ_is_U2(self):
        t = Talk(self.tmp, 20.0)
        e0 = t.sentence(1.0, "这里是像素呼吸。")
        t.sentence(e0 + 1.0, "1966年一年就亏了15亿美元。")
        t.sentence(e0 + 5.5, "1996年一年就亏了15亿美元。")
        items, _, _, _ = propose(t)
        rt = of_type(items, "重说")
        self.assertEqual(len(rt), 1)
        self.assertIn("U2", rt[0]["flags"])
        self.assertIn("1966", rt[0]["note"] + "".join(txt for _, txt in rt[0]["unc"]))

    def test_hard_splice_is_U5(self):
        t = Talk(self.tmp, 20.0)
        e0 = t.sentence(1.0, "这里是像素呼吸。")
        e1 = t.sentence(e0 + 1.0, "订单也一个没少。")
        t.sentence(e1 + 0.05, "订单一个都没少，董事会却说不。")   # 重说，但两遍之间没有停顿
        items, _, _, _ = propose(t)
        rt = of_type(items, "重说")
        self.assertEqual(len(rt), 1, [it["type"] + it["note"] for it in items])
        self.assertEqual(rt[0]["action"], "删")
        self.assertIn("U5", rt[0]["flags"])

    def test_long_char_is_U6(self):
        t = Talk(self.tmp, 12.0)
        t.sentence(1.0, "一年就亏掉了十五亿美元。", hold={"亿": 0.9})
        items, extras, _, _ = propose(t)
        self.assertEqual([u["code"] for u in extras["uncertain"]], ["U6"])
        self.assertIn("亿", extras["uncertain"][0]["text"])

    def test_orphan_fragment_is_U7(self):
        t = Talk(self.tmp, 20.0)
        e0 = t.sentence(1.0, "这里是像素呼吸。")
        e1 = t.sentence(e0 + 1.0, "但名字是")                  # 起头没说下去
        t.sentence(e1 + 3.0, "但这笔账你是不是算错了呢？")
        items, _, _, _ = propose(t)
        frag = [it for it in items if it["type"] == "残句"]
        self.assertEqual(len(frag), 1, [it["type"] + it["note"] for it in items])
        self.assertEqual(frag[0]["action"], "删")
        self.assertIn("U7", frag[0]["flags"])
        self.near(frag[0]["end"], e1 + 3.0 - pc.JOIN_AFTER)

    # ---------------------------------------------------------------- 闲话 / 垫字 / 幻觉
    def test_aside_filler_and_hallucination(self):
        t = Talk(self.tmp, 30.0)
        e1 = t.sentence(1.0, "这里是像素呼吸。")
        t.sentence(e1 + 0.8, "别笑别笑")                       # 对镜头外说的
        e3 = t.sentence(e1 + 3.0, "我们接着讲。")
        t.sentence(e3 + 0.5, "嗯，")                            # 垫字
        e5 = t.sentence(e3 + 1.2, "额度确实用掉了。")           # 「额」不再当垫字
        t.sentence(e5 + 2.0, "请不吝点赞订阅转发打赏支持明镜与点点栏目", voiced=False)   # 静音里的幻觉句
        t.sentence(e5 + 6.0, "最后一句。")
        items, _, words, dropped = propose(t)
        self.assertEqual(dropped, ["请不吝点赞订阅转发打赏支持明镜与点点栏目"])
        self.assertEqual([it["note"][:6] for it in of_type(items, "闲话")], ["「别笑别笑」"])
        self.assertEqual([it["note"] for it in of_type(items, "垫字")], ["「嗯」"])
        long_pause = [it for it in of_type(items, "停顿") if it["start"] > e5]
        self.assertEqual(len(long_pause), 1, "幻觉句不该把 6s 的静音切成两段")
        self.near(long_pause[0]["start"], e5 + pc.PAUSE_KEEP / 2)
        self.near(long_pause[0]["end"], e5 + 6.0 - pc.PAUSE_KEEP / 2)

    def test_script_label_is_U7(self):
        t = Talk(self.tmp, 12.0)
        e1 = t.sentence(1.0, "排队的人是谁呢？")
        e2 = t.sentence(e1 + 0.3, "最后的落点是，")
        t.sentence(e2 + 0.3, "价格不在场就有人要排队。")
        items, _, _, _ = propose(t)
        meta = of_type(items, "提示词")
        self.assertEqual(len(meta), 1, [it["type"] + it["note"] for it in items])
        self.assertIn("U7", meta[0]["flags"])
        self.assertEqual(meta[0]["action"], "删")

    # ---------------------------------------------------------------- 输入 / 输出
    def test_media_resolution(self):
        words_json = self.tmp / "talk.words.json"
        (self.tmp / "talk.mp4").write_bytes(b"x")
        self.assertEqual(pc.resolve_media(words_json, {"media": "talk.mp4"}, None), self.tmp / "talk.mp4")
        self.assertEqual(pc.resolve_media(words_json, {"media": r"E:\别的机器\同步\talk.mp4"}, None), self.tmp / "talk.mp4")
        self.assertIsNone(pc.resolve_media(self.tmp / "other.words.json", {"media": "nope.mp4"}, None))
        self.assertEqual(pc.basename(r"E:\视频脚本\同步\A-roll-同步-全部.mp4"), "A-roll-同步-全部.mp4")
        self.assertEqual(pc.basename("同步/A-roll-同步-全部.mp4"), "A-roll-同步-全部.mp4")

    def test_cli_without_audio_and_no_json(self):
        t = Talk(self.tmp, 20.0)
        e1 = t.sentence(0.5, "今天我们聊一个问题。")
        t.sentence(e1 + 2.0, "答案其实很简单。")
        words_json, wav = t.render()
        wav.unlink()                                           # 找不到音频 → 退回逐字空隙
        r = subprocess.run([sys.executable, str(SCRIPTS / "propose_cuts.py"), str(words_json)],
                           capture_output=True, text=True, encoding="utf-8", check=True,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertIn("找不到源音频", r.stdout)
        md = (self.tmp / "剪切清单.md").read_text(encoding="utf-8")
        self.assertIn("未用音频", md)
        self.assertIn("| 停顿 |", md)
        self.assertIn("- 状态: 草稿", md)
        self.assertFalse((self.tmp / "剪切清单.json").exists(), "不再写 json")


if __name__ == "__main__":
    unittest.main()
