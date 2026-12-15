"""用户看粗剪改剪点（edit_cuts.py → cut.py）：审看行按写的范围删、不吸附；「看」列出的静音和字对得上。
在 工具/aroll-prep 下跑：.venv/Scripts/python.exe -m unittest tests.test_review_rows -v（Mac：.venv/bin/python）
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import cut  # noqa: E402
import edit_cuts  # noqa: E402
from _common import ffmpeg_bin  # noqa: E402

FPS = 30


def db_track(spans, dur):
    """[(起, 止, dB)] → cut.rms_db 那样的 20 ms 一帧的电平"""
    db = np.full(int(dur / cut.FRAME), -20.0)
    for a, b, v in spans:
        db[int(a / cut.FRAME):int(b / cut.FRAME)] = v
    return db


class ReviewRows(unittest.TestCase):
    def test_review_row_is_not_snapped(self):
        """话音 0–2 秒、静音 2–3 秒、话音 3–5 秒；终点都写在下一句里（3.1 秒）：普通行吸回静音里，审看行照写的删"""
        db = db_track([(2.0, 3.0, -70.0)], 5.0)
        row = {"n": 1, "start": 2.2, "end": 3.1, "type": "停顿", "note": "", "delete": True}
        snapped = cut.plan_cuts([row], db, 5.0, 0.3, 0.08, FPS)[0]
        exact = cut.plan_cuts([{**row, "n": 2, "type": "审看"}], db, 5.0, 0.3, 0.08, FPS)[0]
        self.assertLess(snapped["end"], 3.0)
        self.assertAlmostEqual(exact["start"], 2.2, places=6)
        self.assertAlmostEqual(exact["end"], 3.1, places=6)
        odd = cut.plan_cuts([{**row, "type": "审看", "start": 2.217, "end": 2.71}], db, 5.0, 0.3, 0.08, FPS)[0]
        self.assertEqual((round(odd["start"] * FPS, 6), round(odd["end"] * FPS, 6)), (67.0, 81.0))   # 只取到整帧

    def test_look_lists_silence_and_phrases(self):
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "粗剪.wav"
            subprocess.run([ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i",
                            "aevalsrc='if(between(t,1,1.6),0,0.5*sin(2*PI*440*t))':s=16000:d=2.6", str(wav)], check=True)
            (s, e), = edit_cuts.silences(wav, 0.0, 2.6)
            self.assertAlmostEqual(s, 1.0, delta=0.05)
            self.assertAlmostEqual(e, 1.6, delta=0.05)
        words = [{"word": "数", "start": 0.1, "end": 0.3}, {"word": "字。", "start": 0.35, "end": 0.9}, {"word": "总", "start": 1.65, "end": 1.9}]
        self.assertEqual(edit_cuts.phrases(words, 0.0, 2.6), [(0.1, 0.9, "数字。"), (1.65, 1.9, "总")])

    def test_unsure_lines_get_rough_cut_positions(self):
        """拿不准一节的时间是同步素材的：剪完注上粗剪上的位置（剪掉的写剪点），重剪再注一遍是替换不是叠加"""
        keeps = [{"src_start": 0.0, "src_end": 10.0, "dst_start": 0.0, "dst_end": 10.0},
                 {"src_start": 12.0, "src_end": 30.0, "dst_start": 10.0, "dst_end": 28.0}]
        cuts = [{"n": [3], "orig": [10.0, 12.0], "start": 10.0, "end": 12.0}]
        md = ("# 剪切清单\n\n| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |\n|---|---|---|---|---|---|---|\n\n## 拿不准\n\n"
              "- U2 00:09.950（第 3 行）：两遍数字不一样\n- U1 00:20.000（第 7 行）：像排比，留了\n- U6 00:25.000（没有剪点）：拖长\n")
        out, n = cut.mark_unsure(md, cuts, keeps)
        self.assertEqual(n, 3)
        self.assertIn("- U2 00:09.950（第 3 行，粗剪 00:10.0 处剪掉了）：两遍数字不一样", out)
        self.assertIn("- U1 00:20.000（第 7 行，粗剪 00:18.0）：像排比，留了", out)
        self.assertIn("- U6 00:25.000（没有剪点，粗剪 00:23.0）：拖长", out)
        self.assertEqual(cut.mark_unsure(out, cuts, keeps), (out, 3))

    def test_look_groups_smack_and_suggests_cut(self):
        """AI07 1:47：「硬。」后静音 0.64 秒，接一下没字的咂嘴，再隔 0.06 秒开口「总」（Whisper 把「总」标在咂嘴上）。
        要连成一个停顿；建议的删法整下删掉咂嘴、留约 0.35 秒，终点不过「总」的中点（不然重定时会去掉这个字）"""
        words = [{"word": "硬。", "start": 107.30, "end": 107.58}, {"word": "总", "start": 108.26, "end": 108.77}]
        (g,) = edit_cuts.pause_groups([(107.62, 108.26), (108.45, 108.51)], words)
        self.assertEqual(len(g), 2)
        x, y, keep, sent = edit_cuts.suggest(g, words, 30)
        self.assertTrue(sent)
        self.assertGreater(y, 108.45 - 1 / 30, "咂嘴整下删掉（取整帧最多差 1 帧）")
        self.assertLess(y, (108.26 + 108.77) / 2, "不过「总」的中点")
        self.assertAlmostEqual((x - 107.62) + (108.51 - y), keep, delta=1 / 30 + 0.01)
        self.assertEqual(edit_cuts.dropped(words, x, y), [])
        self.assertEqual([w["word"] for w in edit_cuts.dropped(words, 108.12, 108.52)], ["总"])   # 剪映里那 0.4 秒：会把「总」从字幕里去掉
        self.assertIsNone(edit_cuts.suggest([(107.62, 107.95)], words, 30), "0.33 秒本来就不长")

    def test_pause_groups_does_not_swallow_voiceless_consonant_vowel_tail(self):
        """清辅音成阻间隙（0.08s）+ 韵母字尾（0.16s）+ 随后静音（0.60s）：不把字尾当没字的短响并进停顿；
        但长停顿内部连续多下杂音仍并成同一组停顿。"""
        words = [{"word": "服,", "start": 10.00, "end": 10.22}, {"word": "下", "start": 11.10, "end": 11.30}]
        # 10.14-10.22 是 f 成阻间隙(0.08s)，10.22-10.38 是韵母 u(0.16s)，10.38-10.98 是真停顿(0.60s)
        groups = edit_cuts.pause_groups([(10.14, 10.22), (10.38, 10.98)], words)
        self.assertEqual(groups, [[(10.38, 10.98)]])
        # 长停顿（前段已有 0.60s 静音）里连续两下杂音：照常并成同一停顿
        cough_groups = edit_cuts.pause_groups([(20.00, 20.60), (20.68, 20.80), (20.86, 21.40)], [])
        self.assertEqual(cough_groups, [[(20.00, 20.60), (20.68, 20.80), (20.86, 21.40)]])


if __name__ == "__main__":
    unittest.main()
