"""P0-10：重跑剪点提议不覆盖手改过的剪切清单；--merge 只把新提议插进去，手改的处理 / 时间 / 手加的行 / 表头说明一字不动；
状态行：提议写「草稿」，cut.py 剪完写「已执行（成片 …）」。

用法: .venv/Scripts/python.exe -m unittest tests.test_propose_merge -v   （在 工具/aroll-prep 下）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
from _common import cutlist_cells, parse_time, set_status  # noqa: E402
from propose_cuts import already_listed, table_rows  # noqa: E402


def words_json(path: Path, sentences: list[tuple[float, str]]) -> None:
    """每句从给定时间开始，一个字 0.2s。"""
    segs = []
    for i, (t, text) in enumerate(sentences):
        words = []
        for ch in text:
            if ch in "，。":
                words[-1]["word"] += ch
                continue
            words.append({"word": ch, "start": round(t, 3), "end": round(t + 0.2, 3), "prob": 1.0})
            t += 0.2
        segs.append({"id": i, "start": words[0]["start"], "end": words[-1]["end"], "text": text, "words": words})
    path.write_text(json.dumps({"media": "talk-同步.mp4", "duration": 20.0, "segments": segs}, ensure_ascii=False),
                    encoding="utf-8")


# 两个停顿、一个句首「呃」（具体提议几处、类型怎么叫，由 propose 的规则定，这里不写死）
FIRST = [(0.0, "今天我们聊一个问题。"), (4.0, "答案其实很简单。"), (5.6, "呃，"), (6.0, "就是这样。"), (9.5, "下期再见。")]
# 第二次转写：最后一句中间多了一个 2.1s 的停顿 → 至少多出一条新提议
SECOND = [(0.0, "今天我们聊一个问题。"), (4.0, "答案其实很简单。"), (5.6, "呃，"), (6.0, "就是这样。"), (9.5, "下期"),
          (12.0, "再见。")]


class ProposeMergeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aroll-propose-"))
        self.words = self.tmp / "talk-同步.words.json"
        self.md = self.tmp / "剪切清单.md"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def propose(self, *extra: str) -> str:
        r = subprocess.run([sys.executable, str(SCRIPTS / "propose_cuts.py"), str(self.words), *extra],
                           capture_output=True, text=True, encoding="utf-8", check=True,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        return r.stdout

    def test_rerun_keeps_hand_edits(self):
        words_json(self.words, FIRST)
        self.propose()
        text = self.md.read_text(encoding="utf-8")
        self.assertIn("- 状态: 草稿", text.splitlines())
        rows = [ln for ln in text.splitlines() if cutlist_cells(ln)]
        self.assertGreaterEqual(len(rows), 3, rows)
        self.assertIn("停顿", [cutlist_cells(ln)[4] for ln in rows])

        # 人工改：第 1 行改「留」，第 3 行起止都改，手加一行，表头加一句说明
        lines = text.splitlines()
        i1 = lines.index(rows[0])
        lines[i1] = lines[i1].rsplit("|", 2)[0] + "| 留 |"
        i3 = lines.index(rows[2])
        cells = lines[i3].split("|")
        cells[2], cells[3] = " 00:06.850 ", " 00:09.450 "
        lines[i3] = "|".join(cells)
        lines.append("| 50 | 00:00.000 | 00:00.150 | 0.15 | 片头 | 手加的一行 | 删 |")
        lines.insert(3, "- 手写备注：这句不能丢")
        edited = "\n".join(lines) + "\n"
        self.md.write_text(edited, encoding="utf-8")
        n_max = max(int(cutlist_cells(ln)[0]) for ln in edited.splitlines() if cutlist_cells(ln))

        # 不带 --merge：原清单不动，新提议写到 .new.md（不再写 json）
        words_json(self.words, SECOND)
        out = self.propose()
        self.assertIn("剪切清单.new.md", out)
        self.assertIn("--merge", out)
        self.assertEqual(self.md.read_text(encoding="utf-8"), edited)
        new_md = self.tmp / "剪切清单.new.md"
        self.assertTrue(new_md.exists())
        self.assertFalse((self.tmp / "剪切清单.json").exists())
        self.assertFalse((self.tmp / "剪切清单.new.json").exists())
        # 按 propose 自己的输出算：.new.md 里哪些行是手改清单里没有的，--merge 就该且只该加这些
        fresh_rows = [r for r in table_rows(new_md.read_text(encoding="utf-8").splitlines())
                      if r["start"] is not None and not already_listed(r, table_rows(edited.splitlines()))]
        self.assertGreaterEqual(len(fresh_rows), 1, "第二次转写多了一个停顿，该有新提议")

        # --merge：原有每一行都在、顺序不变，新行接着最大号往后编，状态改回草稿
        out = self.propose("--merge")
        merged = self.md.read_text(encoding="utf-8").splitlines()
        old = [ln for ln in edited.splitlines() if not ln.startswith("- 状态")]
        kept = [ln for ln in merged if ln in old]
        self.assertEqual(kept, old)
        added = [ln for ln in merged if ln not in old and not ln.startswith("- 状态")]
        self.assertEqual(len(added), len(fresh_rows), added)
        added_rows = [cutlist_cells(ln) for ln in added]
        self.assertEqual([int(c[0]) for c in added_rows], list(range(n_max + 1, n_max + 1 + len(fresh_rows))))
        for c, r in zip(added_rows, sorted(fresh_rows, key=lambda r: r["start"])):
            self.assertEqual(parse_time(c[1]), r["start"])
            self.assertEqual(c[4], r["type"])
        span = f"#{n_max + 1}" if len(fresh_rows) == 1 else f"#{n_max + 1}–#{n_max + len(fresh_rows)}"
        self.assertIn(f"- 状态: 草稿（--merge 新增 {len(fresh_rows)} 处：{span}）", merged)
        self.assertIn(f"#{n_max + 1}", out)
        kept_rows = {int(c[0]): c for c in map(cutlist_cells, merged) if c}
        self.assertEqual(kept_rows[1][6], "留")
        self.assertEqual(parse_time(kept_rows[3][1]), 6.85)
        self.assertEqual(kept_rows[50][5], "手加的一行")

        # 再 --merge 一次：没有新东西，文件不动
        before = self.md.read_text(encoding="utf-8")
        out = self.propose("--merge")
        self.assertIn("清单没动", out)
        self.assertEqual(self.md.read_text(encoding="utf-8"), before)

    def test_status_line(self):
        head = "# 剪切清单 — x.mp4\n\n- 状态: 草稿\n- 来源: y\n\n| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |\n"
        done = set_status(head, "已执行（成片 06:00.093）")
        self.assertEqual(done.splitlines()[2], "- 状态: 已执行（成片 06:00.093）")
        self.assertEqual(done.count("状态"), 1)
        # 老清单没有状态行：插在标题下第一条
        old = "# 剪切清单 — x.mp4\n\n- 来源: y\n\n| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |\n| 1 | 0 | 1 | 1 | 状态: 不算 | z | 删 |\n"
        lines = set_status(old, "已执行（成片 00:10.000）").splitlines()
        self.assertEqual(lines[:4], ["# 剪切清单 — x.mp4", "", "- 状态: 已执行（成片 00:10.000）", "- 来源: y"])
        self.assertEqual(lines[-1], "| 1 | 0 | 1 | 1 | 状态: 不算 | z | 删 |")


if __name__ == "__main__":
    unittest.main()
