"""behind_check.py（试验「字压在主体后面」）：缺遮罩拦；主体挡字超过 18% 提醒、完全没碰到提醒、卡里的字提醒。
在 工具/video-render 下跑：python -m pytest tests/test_behind_check.py
拿 AI07 的 switch 场景（一条要点、tab 卡）改成不带卡的两行字，遮罩是临时目录里画的一块矩形。"""
import copy
import os
import sys

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import behind_check  # noqa: E402
import check_ep  # noqa: E402
from common import ROOT  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.isdir(f"{ROOT}/public/ai07/photos"), reason="没有 AI07 的入库图")


@pytest.fixture(scope="module")
def ai07():
    return check_ep.load("ai07")


def found(b, level):
    R, _ = check_ep.check(b, "final")
    return [f for f in R.items if f["level"] == level and f["kind"] in ("缺遮罩", "主体挡字")]


def plain_switch(b):
    """switch 改成不套卡、字放 TL 的两行：第一行 behind，第二行照常"""
    sc = next(s for s in b["spec"]["scenes"] if s["id"] == "switch")
    sc.pop("box", None); sc.pop("card", None)
    sc["box"] = "TL"
    sc["items"] = [{"type": "h", "text": "压在主体后面", "at": 0, "delay": 10, "behind": True}, {"type": "h", "text": "照常的一行", "at": 0, "delay": 60}]
    return sc


def write_mask(tmp_path, monkeypatch, photo, rect):
    """临时 ROOT 下的 public/ai07/masks/<photo>.png：rect = (x0, y0, x1, y1) 画面像素里 alpha = 255 的一块"""
    d = tmp_path / "public" / "ai07" / "masks"
    d.mkdir(parents=True, exist_ok=True)
    a = np.zeros((1080, 1920), np.uint8)
    x0, y0, x1, y1 = rect
    a[y0:y1, x0:x1] = 255
    im = Image.new("RGBA", (1920, 1080), (255, 255, 255, 0))
    im.putalpha(Image.fromarray(a, "L"))
    im.save(d / f"{photo}.png")
    monkeypatch.setattr(behind_check, "ROOT", str(tmp_path))


def test_missing_mask_blocks(ai07, tmp_path, monkeypatch):
    b = copy.deepcopy(ai07)
    plain_switch(b)
    monkeypatch.setattr(behind_check, "ROOT", str(tmp_path))
    assert any(f["kind"] == "缺遮罩" and f["where"].startswith("switch") for f in found(b, "拦"))


def test_cover_ratio(ai07, tmp_path, monkeypatch):
    """遮罩盖住第一行字的右半 → 约 50%，超过 18% 提醒；遮罩在画面右下、碰不到字 → 「没碰到」提醒；只对 behind 的那一行报"""
    b = copy.deepcopy(ai07)
    sc = plain_switch(b)
    write_mask(tmp_path, monkeypatch, sc["photo"], (400, 0, 1920, 400))
    rows = found(b, "提醒")
    assert len(rows) == 1 and "压在主体后面" in rows[0]["msg"] and "上限" in rows[0]["msg"]
    assert not found(b, "拦")
    write_mask(tmp_path, monkeypatch, sc["photo"], (1500, 800, 1920, 1080))
    rows = found(b, "提醒")
    assert len(rows) == 1 and "没碰到" in rows[0]["msg"]


def test_card_items_not_split(ai07, tmp_path, monkeypatch):
    b = copy.deepcopy(ai07)
    sc = next(s for s in b["spec"]["scenes"] if s["id"] == "switch")
    sc["items"][1]["behind"] = True   # switch 本来就是 tab 卡
    write_mask(tmp_path, monkeypatch, sc["photo"], (0, 0, 1920, 1080))
    rows = found(b, "提醒")
    assert len(rows) == 1 and "卡里" in rows[0]["msg"]
