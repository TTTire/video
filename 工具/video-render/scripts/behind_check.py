"""「字压在主体后面」（试验，photo.json 元素写 "behind": true）的检查，check_ep.py 的 check() 末尾一行调用：behind_check.check(b, R)。
  拦    这一场底图没有主体遮罩（public/<期号>/masks/<图>.png，scripts/subject_masks.py 生成）
  提醒  主体挡住这条字的面积超过 LIMIT（18%，参考「人后大字」的做法：头最多挡字的 18%）；主体完全没碰到字（behind 白写）；卡里的字写了 behind（卡不拆）
挡住的比例 = 字的估算框（check_ep 的字宽字高）里落在遮罩内的像素占比，按这条字出现、中途、收走三个时刻的推拉各算一次取最大。
单独跑：python scripts/behind_check.py <期号> [--props <覆盖参数 json>]   打印每条 behind 字的比例（样张报告用；--props 同 stills.mjs 的 {"fx": …}）
"""
import json, math, os, sys

import numpy as np
from PIL import Image

from common import ROOT

LIMIT = 0.18
KB_SPEED = 0.006
# 区域中心（kit.tsx REGION_CENTER）：列 L 540 / C 960 / R 1190 / W 960，行 T 280 / M 540 / B 760
CENTER_X, CENTER_Y = {"L": 540, "C": 960, "R": 1190, "W": 960}, {"T": 280, "M": 540, "B": 760}


def zoom_of(sc, dur):
    """和 engine.tsx 的 zoomOf 一样：zoom 直接给；still 1.04→1.06；按速度 0.6%/秒定幅度，夹在 4%–12%"""
    if sc.get("zoom"): return sc["zoom"]
    if sc.get("move") == "still": return [1.04, 1.06]
    amp = min(0.12, max(0.04, KB_SPEED * dur / 30))
    return [1 + amp, 1] if sc.get("move") == "out" else [1, 1 + amp]


def origin_px(s):
    """origin → 画面像素点：区域名按区域中心；"x% y%" 按百分比；别的写法当画面中心"""
    if not s: return 960, 540
    u = s.strip().upper()
    if len(u) == 2 and u[0] in CENTER_Y and u[1] in CENTER_X: return CENTER_X[u[1]], CENTER_Y[u[0]]
    parts = s.replace("%", " ").split()
    try:
        if len(parts) == 2: return float(parts[0]) * 19.2, float(parts[1]) * 10.8
    except ValueError: pass
    return 960, 540


def covered(mask, rect, z, origin):
    """字的框 rect（画面像素）在推拉 z、原点 origin 下，有多少落在遮罩里（0–1）。mask 是 0–1 的二维数组（任意尺寸，按 16:9 铺满画面）"""
    x0, y0, x1, y1 = rect
    ox, oy = origin
    mh, mw = mask.shape
    xs = np.arange(x0 + 2, x1, 4.0)
    ys = np.arange(y0 + 2, y1, 4.0)
    if not len(xs) or not len(ys): return 0.0
    # 画面点 P = O + (I − O)·z → 图上的点 I = O + (P − O) / z
    ix = ((ox + (xs - ox) / z) * mw / 1920).round().astype(int).clip(0, mw - 1)
    iy = ((oy + (ys - oy) / z) * mh / 1080).round().astype(int).clip(0, mh - 1)
    return float((mask[np.ix_(iy, ix)] >= 0.5).mean())


def item_rects(sc, style, ce):
    """这一场每条 behind 的字 → [(元素, 组名, 出现帧, 收走帧, 几个时刻的框)]。框按 check_ep 的度量和分组算：同组里比它早的、那一刻还在屏上的字把它往下推"""
    boxes, groups = ce.scene_layout(sc, style)
    out = []
    for k, items in groups.items():
        box = boxes.get(k, boxes["main"])
        kind = box.get("card") or (sc.get("card") if k == "main" else None)
        avail = box.get("w", ce.CARD_W)
        timed = [(ce.item_times(it, sc["_steps"], 0), ce.measure(it, avail), it) for it in items]
        for tm, (hgt, wid, _, _), it in timed:
            if not it.get("behind") or tm is None: continue
            if kind: out.append((it, k, tm[1], tm[2], None)); continue
            rects = []
            for t in {tm[1], (tm[1] + min(tm[2], sc["_dur"])) // 2, min(tm[2], sc["_dur"]) - 1}:
                occ = [(h, w) for (o, a, e), (h, w, _, _), _ in timed if o <= t < e]
                before = [(h, w) for (o, a, e), (h, w, _, _), o_it in timed if o <= t < e and items.index(o_it) < items.index(it)]
                total = sum(h for h, _ in occ) + ce.GAP * (len(occ) - 1)
                top = (ce.H - box["bottom"] - total) if "bottom" in box else box.get("y", 120)
                y0 = top + sum(h for h, _ in before) + ce.GAP * len(before)
                bx, bw, align = box.get("x", 0), box.get("w", ce.CARD_W), box.get("align", "left")
                x0 = bx if align == "left" else bx + bw - wid if align == "right" else bx + (bw - wid) / 2
                rects.append((t, (x0, y0, x0 + wid, y0 + hgt)))
            out.append((it, k, tm[1], tm[2], rects))
    return out


def load_mask(path):
    im = Image.open(path)
    a = im.getchannel("A") if im.mode in ("RGBA", "LA") else im.convert("L")
    return np.asarray(a.resize((960, 540), Image.BILINEAR), np.float32) / 255.0


def ratios(b):
    """→ [(场景 id, 要点处的时间, 元素, 最大挡住比例 | None=缺遮罩 | 'card'=卡里)]"""
    import check_ep as ce
    spec, tl, ep = b["spec"], b["tl"], b["ep"]
    style = spec.get("style") or {}
    by_id = {sc["id"]: sc for sc in spec.get("scenes", [])}
    out, masks = [], {}
    for sc_t in tl["scenes"]:
        sc = by_id.get(sc_t["scene"])
        if not sc or not any(it.get("behind") for it in sc.get("items") or []): continue
        sc = {**sc, "_steps": sc_t["steps"], "_dur": sc_t["dur"]}
        path = f"{ROOT}/public/{ep}/masks/{sc.get('photo')}.png"
        if path not in masks: masks[path] = load_mask(path) if os.path.exists(path) else None
        mask = masks[path]
        z0, z1 = zoom_of(sc, sc_t["dur"])
        origin = origin_px(sc.get("origin"))
        for it, k, a, e, rects in item_rects(sc, style, ce):
            where = f"{sc['id']} {ce.ts(sc_t['from'] + a)}"
            if mask is None: out.append((sc["id"], where, it, None)); continue
            if rects is None: out.append((sc["id"], where, it, "card")); continue
            r = max(covered(mask, rect, z0 + (z1 - z0) * min(1, t / sc_t["dur"]), origin) for t, rect in rects)
            out.append((sc["id"], where, it, r))
    return out


def check(b, R):
    for sid, where, it, r in ratios(b):
        text = (it.get("text") or it.get("type"))[:12]
        if r is None: R.add("拦", "缺遮罩", where, f"「{text}」写了 behind，这一场的底图还没有主体遮罩：python scripts/subject_masks.py {b['ep']} <图编号> --preview")
        elif r == "card": R.add("提醒", "主体挡字", where, f"「{text}」在卡里，behind 不生效：卡不拆成两层，要压在主体后面就别套卡")
        elif r > LIMIT: R.add("提醒", "主体挡字", where, f"主体挡住「{text}」约 {r:.0%}（上限 {LIMIT:.0%}）：挪 box、换 origin，或者换一张主体不这么靠字的图")
        elif r == 0: R.add("提醒", "主体挡字", where, f"主体完全没碰到「{text}」，behind 看不出来：字挪到主体边上，或者去掉 behind")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args: sys.exit(__doc__)
    import check_ep as ce
    b = ce.load(args[0])
    if "--props" in sys.argv:   # 样张的覆盖参数（和 src/photo/register.tsx 的 applyFx 同一套合法）
        fx = json.load(open(sys.argv[sys.argv.index("--props") + 1], encoding="utf-8")).get("fx") or {}
        b["spec"] = {**b["spec"], "style": {**(b["spec"].get("style") or {}), **(fx.get("style") or {})}}
        for sc in b["spec"]["scenes"]:
            o = (fx.get("scenes") or {}).get(sc["id"])
            if not o: continue
            for i, patch in (o.get("items") or {}).items(): sc["items"][int(i)].update(patch)
            sc.update({k: v for k, v in o.items() if k != "items"})
    for sid, where, it, r in ratios(b):
        print(f"  {where}  「{(it.get('text') or it.get('type'))[:14]}」  " + ("缺遮罩" if r is None else "卡里，不生效" if r == "card" else f"挡住 {r:.1%}" + ("  ⚠ 超过上限" if r > LIMIT else "")))
