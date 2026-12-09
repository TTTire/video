"""手机拼图：把拼图的每一帧按抖音竖屏里横屏视频的实际比例（0.5625 倍，1920 → 1080 px 宽）排成一张图，
看字在手机上到底多大。render.py <期号> phonesheet 调它：先让 Remotion 把拼图合成按 1080/376 倍渲一张大图（每格正好 1080 px 宽），
再用 PIL 把各格裁出来、三列排开、下面标场景和时间 → out/<期号>-phone-sheet.jpg。引擎不动。
抽帧规则抄 src/photo/sheet.tsx 的 pickThumbs：每场开头 +36 帧，之后每隔 ≥ 90 帧的要点起点 +36，一场最多 4 张。
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

from common import FPS, ROOT

THUMB_W, THUMB_H, LABEL_H, PAD, COLS = 376, 211, 34, 6, 5   # sheet.tsx 的常数：格宽高、标签高、间距、列数
PHONE_W = 1080                                            # 手机屏宽 = 画面在抖音里的实际宽度（1920 × 0.5625）
SCALE = PHONE_W / THUMB_W
OUT_COLS, OUT_GAP, OUT_LABEL = 3, 16, 40
FONT = f"{ROOT}/assets/fonts/NotoSansSC-Regular.woff2"


def pick_thumbs(tl, names):
    """→ [(全片帧, 标签)]，和 sheet.tsx 的 pickThumbs 一样"""
    out = []
    for i, sc in enumerate(tl["scenes"]):
        label = f"第{sc.get('chapter')}章" if sc["scene"] == "chapter" else names.get(sc["scene"], sc["scene"])
        cands = [min(s + 36, sc["dur"] - 1) for s in sc["steps"]]
        picked = []
        for c in cands:
            if not picked or c - picked[-1] >= 90: picked.append(c)
        for j, c in enumerate(picked[:4]):
            out.append((sc["from"] + c, f"{i + 1:02d} {label}{f' ·{j + 1}' if len(picked) > 1 else ''}  {round((sc['from'] + c) / tl['fps'])}s"))
    return out


def build(raw_path, out_path, thumbs):
    """raw_path：按 SCALE 倍渲出来的拼图 → out_path：每格 1080 px 宽、三列"""
    raw = Image.open(raw_path)
    cell_h = round(THUMB_H * SCALE)
    rows = -(-len(thumbs) // OUT_COLS)
    sheet = Image.new("RGB", (OUT_COLS * PHONE_W + (OUT_COLS + 1) * OUT_GAP, rows * (cell_h + OUT_LABEL + OUT_GAP) + OUT_GAP), "#111")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(FONT, 26)
    for n, (frame, label) in enumerate(thumbs):
        r, c = divmod(n, COLS)
        x0, y0 = (PAD / 2 + c * (THUMB_W + PAD)) * SCALE, (PAD / 2 + r * (THUMB_H + LABEL_H + PAD)) * SCALE
        cell = raw.crop((round(x0), round(y0), round(x0) + PHONE_W, round(y0) + cell_h))
        orow, ocol = divmod(n, OUT_COLS)
        ox, oy = OUT_GAP + ocol * (PHONE_W + OUT_GAP), OUT_GAP + orow * (cell_h + OUT_LABEL + OUT_GAP)
        sheet.paste(cell, (ox, oy))
        draw.text((ox + 6, oy + cell_h + 6), label, fill="#CFC4B6", font=font)
    draw.text((OUT_GAP, sheet.height - OUT_GAP - 30), f"每格 {PHONE_W} px 宽 = 抖音竖屏里横屏画面的实际像素（0.5625 倍）：100% 看就是手机上的大小", fill="#8FBFB0", font=font)
    sheet.save(out_path, quality=82)
    return sheet.size


def thumbs_of(ep):
    src = f"{ROOT}/src/{ep}"
    tl = json.load(open(f"{src}/timeline.json", encoding="utf-8"))
    names_path = f"{src}/scene-names.json"
    names = json.load(open(names_path, encoding="utf-8")) if os.path.exists(names_path) else {}
    return pick_thumbs(tl, names)


if __name__ == "__main__":
    if len(sys.argv) < 3: sys.exit("用法：python scripts/phone_sheet.py <期号> <按 SCALE 倍渲出的拼图.jpg>（一般走 render.py <期号> phonesheet）")
    ep, raw = sys.argv[1], sys.argv[2]
    print(build(raw, f"{ROOT}/out/{ep}-phone-sheet.jpg", thumbs_of(ep)))
