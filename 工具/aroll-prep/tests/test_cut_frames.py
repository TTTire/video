"""P0-11：剪点对齐到整帧（离话音的余量尽量保住），剪辑映射的成片时间都是 1/fps 的整数倍，成片每一帧都来自对的源帧；
剪完清单状态行改成「已执行」。

用法: .venv/Scripts/python.exe -m unittest tests.test_cut_frames -v   （Mac 上 .venv/bin/python；在 工具/aroll-prep 下）
端到端那条用 ffmpeg 现造 6 秒小视频（每帧亮度编码帧号），libx264 编码，几秒跑完。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import numpy as np  # noqa: E402

import cut  # noqa: E402

FPS = 30
W, H = 64, 36


def on_grid(t: float) -> bool:
    return abs(t * FPS - round(t * FPS)) < 1e-6


def fake_db(duration: float, quiet: list[tuple[float, float]]) -> np.ndarray:
    """20ms 一帧的 RMS(dB)：说话 -20dB，quiet 区间里 -60dB。"""
    t = np.arange(int(duration / cut.FRAME)) * cut.FRAME
    db = np.full(len(t), -20.0)
    for a, b in quiet:
        db[(t >= a - 1e-9) & (t < b - 1e-9)] = -60.0
    return db


def row(n: int, a: float, b: float) -> dict:
    return {"n": n, "start": a, "end": b, "type": "停顿", "note": "", "delete": True}


class PlanTest(unittest.TestCase):
    def test_boundaries_on_frames_and_margin_kept(self):
        # 话音 0–1、2–3、3.5–5；静音 1–2、3–3.5
        db = fake_db(5.0, [(1.0, 2.0), (3.0, 3.5)])
        cuts = cut.plan_cuts([row(1, 1.05, 1.95), row(2, 3.1, 3.45)], db, 5.0, 0.3, 0.08, FPS)
        self.assertEqual([c["n"] for c in cuts], [[1], [2]])
        for c in cuts:
            self.assertTrue(on_grid(c["start"]) and on_grid(c["end"]), c)
        # 吸附值 1.08 / 1.92 最近的整帧是 32/30=1.067、58/30=1.933，都会吃进 80ms 余量 → 改取 33/30、57/30
        self.assertAlmostEqual(cuts[0]["start"], 33 / FPS)
        self.assertAlmostEqual(cuts[0]["end"], 57 / FPS)
        self.assertGreaterEqual(cuts[0]["start"], 1.0 + 0.08)
        self.assertLessEqual(cuts[0]["end"], 2.0 - 0.08)
        self.assertAlmostEqual(cuts[1]["start"], 93 / FPS)
        self.assertAlmostEqual(cuts[1]["end"], 102 / FPS)
        self.assertEqual(cuts[0]["orig"], [1.05, 1.95])

    def test_no_snap_still_rounds_to_frames(self):
        db = fake_db(5.0, [])
        cuts = cut.plan_cuts([row(1, 1.234, 2.345)], db, 5.0, 0.0, 0.0, FPS)
        self.assertAlmostEqual(cuts[0]["start"], round(1.234 * FPS) / FPS)
        self.assertAlmostEqual(cuts[0]["end"], round(2.345 * FPS) / FPS)

    def test_keeps_are_whole_frames(self):
        cuts = [{"n": [1], "orig": [0, 0], "start": 33 / FPS, "end": 57 / FPS},
                {"n": [2], "orig": [0, 0], "start": 93 / FPS, "end": 102 / FPS}]
        keeps = cut.keep_segments(cuts, 5.01, FPS)  # 源结尾不在整帧上 → 截到 150 帧
        frames = [(round(k["src_start"] * FPS), round(k["src_end"] * FPS), round(k["dst_start"] * FPS),
                   round(k["dst_end"] * FPS)) for k in keeps]
        self.assertEqual(frames, [(0, 33, 0, 33), (57, 93, 33, 69), (102, 150, 69, 117)])
        for k in keeps:
            self.assertTrue(all(on_grid(k[x]) for x in ("src_start", "src_end", "dst_start", "dst_end")), k)

    def test_cut_to_end_has_no_tail_keep(self):
        db = fake_db(5.0, [(4.0, 5.0)])
        cuts = cut.plan_cuts([row(1, 4.2, 4.98)], db, 5.0, 0.3, 0.08, FPS)
        self.assertEqual(cuts[0]["end"], 5.0)
        keeps = cut.keep_segments(cuts, 5.0, FPS)
        self.assertEqual(len(keeps), 1)
        self.assertTrue(on_grid(keeps[0]["dst_end"]))

    def test_retime_words_boundary_float_epsilon_no_stopiteration(self):
        """14 期实测回归：词中点落在保留段整帧边界且带约 1e-14 浮点误差时，retime_words 不报 StopIteration 且正确裁边。"""
        keeps = [
            {"src_start": 0.0, "src_end": 3912 / FPS, "dst_start": 0.0, "dst_end": 3912 / FPS},
            {"src_start": 4032 / FPS, "src_end": 4200 / FPS, "dst_start": 3912 / FPS, "dst_end": 4080 / FPS},
        ]
        # (134.26 + 134.54) / 2 == 134.39999999999998，比 4032/30 == 134.4 小 2.84e-14
        w_start_edge = {"word": "这", "start": 134.26, "end": 134.54, "prob": 0.96}
        self.assertLess((w_start_edge["start"] + w_start_edge["end"]) / 2, keeps[1]["src_start"])
        # 右边界 +2.84e-14 误差
        w_end_edge = {"word": "末", "start": 139.86, "end": 140.14000000000004, "prob": 1.0}
        self.assertGreater((w_end_edge["start"] + w_end_edge["end"]) / 2, keeps[1]["src_end"])
        # 两端都跨出保留段、中点在保留段内
        w_both = {"word": "跨", "start": 133.0, "end": 141.0, "prob": 1.0}
        data = {"media": "src.mp4", "segments": [{"id": 0, "start": 133.0, "end": 141.0, "text": "这末跨",
                                                  "words": [w_start_edge, w_end_edge, w_both]}]}
        retimed = cut.retime_words(data, keeps)
        ws = retimed["segments"][0]["words"]
        self.assertEqual([w["word"] for w in ws], ["这", "末", "跨"])
        self.assertEqual(ws[0]["start"], round(keeps[1]["dst_start"], 3))
        self.assertEqual(ws[0]["end"], round(keeps[1]["dst_start"] + 0.14, 3))
        self.assertEqual(ws[1]["start"], round(keeps[1]["dst_end"] - 0.14, 3))
        self.assertEqual(ws[1]["end"], round(keeps[1]["dst_end"], 3))
        self.assertEqual(ws[2]["start"], round(keeps[1]["dst_start"], 3))
        self.assertEqual(ws[2]["end"], round(keeps[1]["dst_end"], 3))
        # 容差内略小于 0 的源时间映射不产生负值
        self.assertEqual(cut.remap(-1e-14, keeps), 0.0)


def ff(*args) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


def decode_frame_ids(path: Path) -> list[int]:
    """每帧 Y 左半 = 16 + 13 × (帧号 % 16)，右半 = 16 + 13 × (帧号 // 16)，读回源帧号（取 yuv420p 的 Y 平面，不做色域换算）。"""
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-f", "rawvideo",
                          "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, W * H * 3 // 2)[:, :W * H].reshape(-1, H, W).astype(float)
    lo = np.rint((fr[:, 4:-4, 4:W // 2 - 4].mean(axis=(1, 2)) - 16) / 13)
    hi = np.rint((fr[:, 4:-4, W // 2 + 4:-4].mean(axis=(1, 2)) - 16) / 13)
    return [int(a + 16 * b) for a, b in zip(lo, hi)]


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aroll-cut-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_case(self, rate: str) -> None:
        src = self.tmp / "src.mp4"
        lum = f"if(lt(X,{W // 2}),16+13*mod(N,16),16+13*mod(floor(N/16),16))"
        ff("-f", "lavfi", "-i", f"nullsrc=s={W}x{H}:r={rate}:d=6,format=yuv420p,geq=lum='{lum}':cb=128:cr=128",
           "-f", "lavfi", "-i", "sine=f=440:r=48000:d=6",
           "-af", "volume='if(between(t,1,2)+between(t,3,3.5),0.001,1)':eval=frame",
           "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-c:a", "aac", "-shortest", src)
        md = self.tmp / "剪切清单.md"
        md.write_text("# 剪切清单 — src.mp4\n\n- 状态: 草稿\n- 来源: 手写\n\n"
                      "| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |\n|---|---|---|---|---|---|---|\n"
                      "| 1 | 00:01.050 | 00:01.950 | 0.90 | 停顿 | 第一处 | 删 |\n"
                      "| 2 | 3.1 | 3.45 | 0.35 | 停顿 | 第二处 | 删 |\n", encoding="utf-8")
        out = self.tmp / "成片.mp4"
        subprocess.run([sys.executable, str(SCRIPTS / "cut.py"), str(src), str(md), "--out", str(out),
                        "--height", str(H), "--encoder", "libx264"], check=True, capture_output=True)
        m = json.loads((self.tmp / "剪辑映射.json").read_text(encoding="utf-8"))
        self.assertEqual(m["fps"], FPS)
        for k in m["keeps"]:
            self.assertTrue(all(on_grid(k[x]) for x in ("src_start", "src_end", "dst_start", "dst_end")), k)
        for c in m["cuts"]:
            self.assertTrue({"n", "orig", "start", "end"} <= set(c))
        self.assertTrue(on_grid(m["output_duration"]))
        self.assertEqual(m["output_frames"], round(m["output_duration"] * FPS))

        ids = decode_frame_ids(out)
        self.assertEqual(len(ids), m["output_frames"])
        want = []
        for k in m["keeps"]:
            a, b = round(k["src_start"] * FPS), round(k["src_end"] * FPS)
            want += list(range(a, b))
        self.assertEqual(ids, want)  # 每个保留段的第一帧就是剪点那一帧，没有多一帧少一帧
        durs = {s["codec_type"]: float(s["duration"]) for s in cut.ffprobe_json(out)["streams"]}
        self.assertAlmostEqual(durs["audio"], m["output_duration"], delta=0.5 / FPS)  # 声音和画面一样长，接缝没有累积错位
        self.assertIn(f"- 状态: 已执行（成片 {cut.fmt_time(m['output_duration'])}）",
                      md.read_text(encoding="utf-8").splitlines())

    def test_30fps_source(self):
        self.run_case("30")

    def test_29_97fps_source(self):
        self.run_case("30000/1001")


if __name__ == "__main__":
    unittest.main()
