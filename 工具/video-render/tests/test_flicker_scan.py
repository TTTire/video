"""flicker_scan.py：合成帧流里的局部字块 A-B-A / A-B-B-A 要抓出来（1080p 上跳 1–2 px），正常硬切、渐显入场、匀速平移、一直开合的嘴不报。
帧按 1920×1080 画（暗底 + 一行 8 个方块字），box 缩到 480×270 再喂给 detect，和 ffmpeg 解出来的一样；最后用 ffmpeg 合一段无损小视频走一遍命令行。
在 工具/video-render 下跑：python -m pytest tests/test_flicker_scan.py
"""
import functools
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import flicker_scan  # noqa: E402

STROKES = [(0, 0, 80, 12), (0, 38, 80, 12), (0, 76, 80, 12), (0, 0, 12, 88), (68, 0, 12, 88)]   # 一个方块字：三横两竖 (x, y, 宽, 高)


@functools.lru_cache(maxsize=2)
def backdrop(seed):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:1080, 0:1920].astype(np.float32)
    return (60 + 30 * np.sin(x / 210 + seed) * np.cos(y / 170) + rng.normal(0, 4, (1080, 1920))).clip(0, 255).astype(np.float32)


def frame(x=300, y=400, dy=0, alpha=1.0, seed=1, mouth=0):
    """一帧 480×270 灰度：一行 8 个字，左上角在 1080p 的 (x, y + dy)，不透明度 alpha；mouth > 0 时右下角加一张开合 mouth px 的「嘴」"""
    img = backdrop(seed).copy()
    for i in range(8):
        for sx, sy, w, h in STROKES:
            r = img[y + dy + sy:y + dy + sy + h, x + i * 96 + sx:x + i * 96 + sx + w]
            r *= 1 - alpha
            r += 240 * alpha
    if mouth:
        img[700 - mouth:700 + mouth, 1500:1620] = 20
    return img.reshape(270, 4, 480, 4).mean(axis=(1, 3)).round().astype(np.uint8)


def scan(frames):
    segs, n = flicker_scan.scan(iter(frames))
    assert n == len(frames)
    return segs


def text_blocks(seg):
    """闪的那块在字那一行上：1080p 的 x 300–1068、y 400–490 → 块 列 6–22、行 8–10"""
    x0, y0, x1, y1 = seg["box"]
    return 6 <= x0 and x1 <= 22 and 8 <= y0 and y1 <= 10


@pytest.mark.parametrize("shift", [1, 2])
def test_one_frame_jump(shift):
    segs = scan([frame(dy=shift if i == 15 else 0) for i in range(30)])
    assert len(segs) == 1 and segs[0]["frames"] == {15} and segs[0]["kinds"] == {1} and text_blocks(segs[0])
    assert segs[0]["amp"] > flicker_scan.THR


def test_two_frame_jump():
    segs = scan([frame(dy=2 if i in (15, 16) else 0) for i in range(30)])
    assert len(segs) == 1 and segs[0]["frames"] == {15} and segs[0]["kinds"] == {2} and text_blocks(segs[0])


def test_repeated_jumps_are_one_place():
    """隔几帧跳一下又跳回来：同一个地方并成一处，记 4 次"""
    segs = scan([frame(dy=2 if i in (8, 12, 16, 20) else 0) for i in range(30)])
    assert len(segs) == 1 and segs[0]["frames"] == {8, 12, 16, 20} and (segs[0]["from"], segs[0]["to"]) == (8, 20)


@pytest.mark.parametrize("name, frames", [
    ("硬切", lambda: [frame() if i < 15 else frame(x=700, y=600, seed=2) for i in range(30)]),
    ("渐显入场", lambda: [frame(alpha=min(1, max(0, (i - 10) / 8)) ** 0.6) for i in range(30)]),
    ("匀速平移", lambda: [frame(x=200 + 6 * i) for i in range(30)]),
    ("一直开合的嘴", lambda: [frame(mouth=(4, 14, 26, 14)[i % 4]) for i in range(30)]),
])
def test_normal_motion_not_flagged(name, frames):
    assert scan(frames()) == [], name


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="没有 ffmpeg / ffprobe")
def test_command_line(tmp_path):
    def video(path, frames):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "480x270", "-r", "30", "-i", "-",
                        "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)], input=b"".join(f.tobytes() for f in frames), check=True)
        return str(path)

    def run(path, *flags):
        return subprocess.run([sys.executable, "scripts/flicker_scan.py", path, *flags], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")

    bad = video(tmp_path / "bad.mp4", [frame(dy=2 if i == 15 else 0) for i in range(30)])
    r = run(bad)
    assert r.returncode == 0 and "疑似局部闪动 1 处" in r.stdout and "帧 15 " in r.stdout and "1 次（闪一帧）" in r.stdout
    assert run(bad, "--strict").returncode == 1
    clean = video(tmp_path / "clean.mp4", [frame(x=200 + 6 * i) for i in range(30)])
    r = run(clean, "--strict")
    assert r.returncode == 0 and "没有疑似局部闪动" in r.stdout
