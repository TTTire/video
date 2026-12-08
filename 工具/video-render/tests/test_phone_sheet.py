"""phone_sheet.py：抽帧规则和 src/photo/sheet.tsx 的 pickThumbs 一样；按 1080/376 倍渲出的拼图裁成 1080 px 宽的格、三列排开。
在 工具/video-render 下跑：python -m pytest tests/test_phone_sheet.py
"""
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import phone_sheet  # noqa: E402


def test_pick_thumbs_matches_sheet_rules():
    tl = {"fps": 30, "scenes": [
        {"scene": "a", "from": 0, "dur": 500, "steps": [0, 60, 200, 300, 400]},        # 60 离 0 不到 90 帧丢掉；最多 4 张
        {"scene": "chapter", "from": 500, "dur": 66, "steps": [0], "chapter": 2},
        {"scene": "b", "from": 566, "dur": 20, "steps": [0]},                            # 开头 +36 超过时长：取最后一帧
    ]}
    thumbs = phone_sheet.pick_thumbs(tl, {"a": "甲场景"})
    assert [f for f, _ in thumbs] == [36, 236, 336, 436, 536, 585]
    assert thumbs[0][1] == "01 甲场景 ·1  1s" and thumbs[4][1] == "02 第2章  18s" and thumbs[5][1].startswith("03 b")


def test_build_crops_cells_at_phone_width(tmp_path):
    s = phone_sheet.SCALE
    raw = Image.new("RGB", (round(1920 * s), round((phone_sheet.THUMB_H + phone_sheet.LABEL_H + phone_sheet.PAD) * 2 * s)), "black")
    for n, color in enumerate(["red", "green", "blue", "white", "yellow", "cyan", "magenta"]):   # 7 格：第二行 2 格
        r, c = divmod(n, phone_sheet.COLS)
        x, y = round((3 + c * 382) * s), round((3 + r * 251) * s)
        raw.paste(color, (x, y, x + 1080, y + round(211 * s)))
    p = tmp_path / "raw.jpg"
    raw.save(p)
    out = tmp_path / "phone.jpg"
    w, h = phone_sheet.build(str(p), str(out), [(0, f"{i:02d} x  0s") for i in range(7)])
    assert w == 3 * 1080 + 4 * phone_sheet.OUT_GAP and h == 3 * (round(211 * s) + phone_sheet.OUT_LABEL + phone_sheet.OUT_GAP) + phone_sheet.OUT_GAP
    im = Image.open(out)
    px = lambda col, row: im.getpixel((phone_sheet.OUT_GAP + col * (1080 + phone_sheet.OUT_GAP) + 540, phone_sheet.OUT_GAP + row * (round(211 * s) + phone_sheet.OUT_LABEL + phone_sheet.OUT_GAP) + 300))
    assert px(0, 0)[0] > 200 and px(0, 0)[1] < 60            # 第 1 格红
    assert px(2, 1)[2] > 200 and px(2, 1)[0] < 60            # 第 6 格（原拼图第二行第 1 格）青 → 第 2 行第 3 列
