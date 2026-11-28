"""P0-12：多段相机 + 多条录音笔自动配对、拿不准就停、逐窗核对抓录音笔丢样。

用法: .venv/Scripts/python.exe -m unittest tests.test_sync_pairing -v   （Mac 上 .venv/bin/python；在 工具/aroll-prep 下）
素材全用 numpy 现造（8kHz「音节」噪声块），不读文件。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import numpy as np  # noqa: E402

import sync  # noqa: E402

SR = sync.SR
WIN = 20.0  # 测试素材短，用 20s 窗省时间


def speechlike(rng: np.random.Generator, seconds: float) -> np.ndarray:
    """噪声按音节开关：响 80–350ms、停 50–600ms，每个音节音量不同。"""
    n = int(seconds * SR)
    env = np.zeros(n)
    t = 0
    while t < n:
        on, off = int(rng.uniform(0.08, 0.35) * SR), int(rng.uniform(0.05, 0.6) * SR)
        env[t:t + on] = rng.uniform(0.3, 1.0)
        t += on + off
    return rng.standard_normal(n) * env


def part(x: np.ndarray, a: float, b: float) -> np.ndarray:
    return x[int(a * SR): int(b * SR)]


def degrade(x: np.ndarray, rng: np.random.Generator, noise: float) -> np.ndarray:
    return sync.preprocess(x + noise * rng.standard_normal(len(x)), SR)


class PairingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(7)
        session = speechlike(rng, 200)
        cls.cam_a = degrade(part(session, 20, 80), rng, 0.05)      # 相机 A = 会话 20–80s
        cls.cam_b = degrade(part(session, 115, 175), rng, 0.05)    # 相机 B = 会话 115–175s
        cls.r0_raw = part(session, 10, 90)                          # 录音笔 0 从会话 10s 开始 → A 偏移 +10
        cls.r0 = degrade(cls.r0_raw, rng, 0.02)
        cls.r1 = degrade(part(session, 100, 180), rng, 0.02)        # 录音笔 1 从 100s 开始 → B 偏移 +15
        cls.rng = rng

    def test_each_camera_finds_its_recorder(self):
        recs = {"r0.wav": self.r0, "r1.wav": self.r1}
        for cam, want, off in ((self.cam_a, "r0.wav", 10.0), (self.cam_b, "r1.wav", 15.0)):
            cands = sync.rank_recorders(cam, recs, SR, WIN)
            self.assertEqual(cands[0]["rec"], want)
            self.assertAlmostEqual(cands[0]["offset0"], off, delta=0.002)
            self.assertIsNone(sync.pairing_problem(cands))
            self.assertLess(cands[1]["conf"], sync.MIN_CONF)  # 另一条不像

    def test_unrelated_camera_stops(self):
        other = degrade(speechlike(np.random.default_rng(99), 60), self.rng, 0.05)
        cands = sync.rank_recorders(other, {"r0.wav": self.r0, "r1.wav": self.r1}, SR, WIN)
        problem = sync.pairing_problem(cands)
        self.assertIsNotNone(problem)
        self.assertIn("不像同一场录音", problem)

    def test_two_recorders_with_same_audio_stop(self):
        dup = degrade(self.r0_raw, self.rng, 0.02)  # 同一场的第二条录音（备份录音笔）
        cands = sync.rank_recorders(self.cam_a, {"r0.wav": self.r0, "r0-备份.wav": dup, "r1.wav": self.r1}, SR, WIN)
        problem = sync.pairing_problem(cands)
        self.assertIsNotNone(problem)
        self.assertIn("一样像", problem)

    def test_scan_clean_on_good_pair_with_drift(self):
        k = 1.0002  # 录音笔快 200ppm
        fast = np.interp(np.arange(0, len(self.r0_raw) / k) * k, np.arange(len(self.r0_raw)), self.r0_raw)
        rec = degrade(fast, self.rng, 0.02)
        res = sync.align(self.cam_a, rec, SR, WIN)
        self.assertAlmostEqual(res["ppm"], -200, delta=5)
        scan = sync.scan_windows(self.cam_a, rec, SR, res["offset0"], res["ppm"])
        self.assertGreaterEqual(scan["n_ok"], 5)
        self.assertFalse(scan["flagged"])
        self.assertLess(scan["spread_ms"], 1.0)

    def test_scan_flags_dropped_samples(self):
        # 录音笔在 50s、52s 各丢 56 个采样（7ms），对应相机 A 的 40s、42s
        x = self.r0_raw
        cut = [int(50 * SR), int(52 * SR)]
        dropped = np.concatenate([x[:cut[0]], x[cut[0] + 56:cut[1]], x[cut[1] + 56:]])
        rec = degrade(dropped, self.rng, 0.02)
        res = sync.align(self.cam_a, rec, SR, WIN)
        scan = sync.scan_windows(self.cam_a, rec, SR, res["offset0"], res["ppm"])
        self.assertTrue(scan["flagged"], scan)
        self.assertGreater(scan["spread_ms"], sync.JUMP_MS)
        self.assertLess(scan["step_ms"], -5.0)                       # 丢样 → 后面的录音笔提前
        self.assertLessEqual(scan["step_at"][0], 42.0 + 5)
        self.assertGreaterEqual(scan["step_at"][1], 40.0 - 5)


class ParsePairsTest(unittest.TestCase):
    videos = [Path("原片/MVI_9131.MOV"), Path("原片/MVI_9132.MOV")]
    audios = [Path("原片/0.wav"), Path("原片/1.wav")]

    def test_names_with_or_without_extension(self):
        pairs = sync.parse_pairs(["MVI_9131.MOV=0.wav", "mvi_9132=1"], self.videos, self.audios)
        self.assertEqual(pairs, {self.videos[0]: self.audios[0], self.videos[1]: self.audios[1]})

    def test_bad_specs_exit(self):
        for spec in ("MVI_9131.MOV", "MVI_9999=0.wav", "MVI_9131=没有.wav"):
            with self.assertRaises(SystemExit):
                sync.parse_pairs([spec], self.videos, self.audios)


if __name__ == "__main__":
    unittest.main()
