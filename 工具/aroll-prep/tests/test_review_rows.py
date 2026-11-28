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


if __name__ == "__main__":
    unittest.main()
