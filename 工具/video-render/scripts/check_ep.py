"""渲染前把本期查一遍：禁用清单 + 视觉语言 v2 + 12 原则视频版，能用代码查的都在这里。
用法（在 工具/video-render 下）：python scripts/check_ep.py <期号> [--stage draft|final]
  拦    不改不能渲。render.py 渲拼图、小样、全片前自动跑，有拦就停（render.py … --skip-check 跳过，只在排查时用）
  提醒  看一眼，有理由可以不改
  stage：draft = 录前（时间轴按字数估）：允许占位图、不查起点表，跟时间有关的规则只提醒；final = 录后。不写时按 timeline.json 的 source 定。
字宽、字高是按字体度量估的（得意黑汉字 0.8 em、思源黑 / 文楷 / 宋体 1 em），和真实排版差几个像素；拼图照样要人看一遍。
版式常数抄自 src/photo/kit.tsx、engine.tsx、cards.tsx、aroll.tsx、docpage.tsx，改那边要同步这里。
"""
import glob, json, math, os, re, sys

from common import FPS, ROOT, comp_of, package_dir, package_file
from card import parse_card

# ---------- 版式常数 ----------
W, H = 1920, 1080
SAFE_RIGHT_X, SUBTITLE_Y = 1620, 820
COLS = {"L": {"x": 90, "w": 900}, "C": {"x": 510, "w": 900, "align": "center"},
        "R": {"x": SAFE_RIGHT_X - 860, "w": 860, "align": "right"}, "W": {"x": 90, "w": 1740, "align": "center"}}
ROWS = {"T": {"y": 120}, "M": {"y": 400}, "B": {"bottom": 270}}
REGIONS = {r + c: {**COLS[c], **ROWS[r]} for r in ROWS for c in COLS}
DEFAULT_BOX = {"x": 90, "y": 120, "w": 900}
CENTER_BOX = {"x": 90, "y": 110, "w": 1740, "align": "center"}
LAYOUTS = {"topleft": DEFAULT_BOX, "bottom": {"x": 160, "w": 1600, "bottom": 150, "align": "center"},
           "right": {"x": SAFE_RIGHT_X - 860, "y": 120, "w": 860, "align": "right"},
           "center": {"x": 90, "y": 300, "w": 1740, "align": "center"}}
SPLIT_BOX = {"L": {"x": 70, "y": 100, "w": 820}, "R": {"x": 1030, "y": 100, "w": 820}}
CARD = {"tab": (120, 82, 75), "notch": (144, 90, 63), "solid": (120, 98, 53), "paper": (120, 88, 55)}   # 横向内边距、纵向内边距、签多占的高
CARD_W, GAP = 900, 22
SIZE = {"h": 88, "t": 44, "big": 180, "quote": 48}
CROSS, EXIT = 8, 8                        # motion.ts 的 DUR.cross / DUR.exit
NO_CHANGE, BREATH = 8 * FPS, 3 * FPS      # 8 秒无变化；呼吸段至少 3 秒
DOC_WIN = (1020, 60, 1620, 820)
BUBBLE_AT = {"left": (220, 650), "right": (1770, 290)}
BUBBLE_SIZE = {"m": 1.3, "l": 1.6}
HALF = (60, 90, 700, 810)                 # 半屏出镜卡
TEXT_TYPES = {"h", "t", "tag", "big", "stamp", "count", "nums", "stagger", "compare", "odometer", "flap", "slam", "rank", "units", "fill"}
MARK = re.compile(r"\*\*|\[\[|\]\]|\(\(|\)\)|~~")
CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef\u3000-\u303f“”‘’]")
TIME = re.compile(r"^\d+(\.\d+)?$|^\d{1,3}:\d{1,2}(\.\d+)?$|^\d+:\d{1,2}:\d{1,2}(\.\d+)?$")
CODE = {"S": re.compile(r"(?<![A-Za-z0-9])S(\d{1,2})([A-Za-z])?(?![0-9])", re.I), "D": re.compile(r"(?<![A-Za-z0-9])D(\d{1,2})(?![0-9])", re.I),
        "C": re.compile(r"(?<![A-Za-z0-9#])C(\d{1,2})(?![0-9A-Fa-f])", re.I)}


# ---------- 字宽 / 字高估算 ----------
def em(ch, font):
    if CJK.match(ch): return 0.8 if font == "title" else 1.0
    if ch == " ": return 0.19 if font == "title" else 0.25
    return {"title": 0.45, "num": 0.6}.get(font, 0.56)


def text_block(text, size, font, ls, avail):
    """→ (总行数, 最宽一行, [(会自动折行的那一行, 估算宽)])"""
    n, widest, over = 0, 0, []
    for ln in re.split(r"\\n|\n", MARK.sub("", text)):
        w = sum(em(c, font) for c in ln) * size + ls * len(ln)
        k = max(1, math.ceil(w / avail - 0.02)) if avail > 0 else 1   # 2% 余量
        if k > 1: over.append((ln, round(w)))
        n, widest = n + k, max(widest, min(w, avail))
    return n, widest, over


FONT = {"song": "song", "kai": "kai", "num": "num", "sans": "sans", "title": "title"}


def measure(it, avail):
    """一个元素 → (高, 宽, 会折行的行, 折行算拦还是提醒)"""
    t = it["type"]
    if t in ("h", "stagger"):
        if it.get("quote"): size, font, lh, ls = it.get("size", 52), "kai", 1.4, 1
        else:
            size, font = it.get("size", SIZE["h"]), FONT.get(it.get("font"), "title")
            lh, ls = (1.16, 2) if t == "stagger" or it.get("stagger") else (1.18, 1)
        n, w, over = text_block(it["text"], size, font, ls, avail)
        return n * size * lh, w, over, "拦"
    if t == "t":
        size, font, ls = (it.get("size", SIZE["quote"]), "kai", 1) if it.get("quote") else (it.get("size", SIZE["t"]), FONT.get(it.get("font"), "sans"), 3)
        n, w, over = text_block(it["text"], size, font, ls, avail)
        return n * size * 1.4, w, over, "提醒"
    if t == "tag":
        size = it.get("size", 42)
        _, w, over = text_block(it["text"], size, "sans", 0, avail - 56)
        return size * 1.45 + 20, w + 56, over, "拦"
    if t == "big":
        size = it.get("size", SIZE["big"])
        numeric = not it.get("font") and re.fullmatch(r"[\d\s.,%+\-≈×÷→¥$€亿万千百倍]+", MARK.sub("", it["text"]))
        n, w, over = text_block(it["text"], size, "num" if numeric else FONT.get(it.get("font"), "title"), 1, avail)
        return n * size, w, over, "拦"
    if t == "stamp": size = it.get("size", 60); return size * 1.45 + 28, min(avail, len(it["text"]) * size + 88), [], "拦"
    if t == "count": return it.get("size", 150), avail, [], "拦"
    if t == "nums": return it.get("size", 120) + 42, avail, [], "拦"
    if t == "stack": n = len(it["items"]); return n * 122, it.get("w", 820) + (n - 1) * 44, [], "拦"
    if t == "compare": return it.get("size", 72) * 1.77, avail, [], "拦"
    if t == "photocard": w = it.get("w", 420); return it.get("imgH", w * 0.72) + 100, w, [], "拦"
    if t == "photorow": w, n = it.get("w", 380), len(it["cards"]); return w * 0.72 + 100, n * w + (n - 1) * it.get("gap", 28), [], "拦"
    if t == "odometer": return it.get("size", SIZE["big"] * 0.7) * 1.05, avail, [], "拦"
    if t == "flap": return it.get("size", 88) * 1.3, avail, [], "拦"
    if t == "slam": return it.get("size", SIZE["big"]) + (58 if it.get("label") else 0), avail, [], "拦"
    if t == "rank": return len(it["rows"]) * it.get("rowH", 92), it.get("w", avail), [], "拦"
    if t == "units":
        n, cols, size = min(it["n"], it.get("max", 50)), it.get("cols", 10), it.get("size", 48)
        return math.ceil(n / cols) * (size + 6) + (42 if it.get("label") else 0), cols * (size + 6), [], "拦"
    if t == "fill": return it.get("h", 320) + 56 + (36 if it.get("label") else 0), it.get("w", 160), [], "拦"
    if t == "graph": return it.get("h", 600), it.get("w", avail), [], "拦"
    return 0, 0, [], "拦"


def region_box(b, dflt):
    if not b: return dict(dflt)
    if isinstance(b, str): return dict(REGIONS.get(b.upper(), dflt))
    return {**dflt, **b}


def ts(fr):
    s = max(0, fr) / FPS
    return f"{int(s // 60):02d}:{s % 60:04.1f}"


# ---------- 读本期 ----------
def load(ep):
    """→ 本期所有检查要用的东西（dict），读不到的文件为 None"""
    src = f"{ROOT}/src/{ep}"
    rd = lambda p: json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None
    spec, tl = rd(f"{src}/photo.json"), rd(f"{src}/timeline.json")
    if spec is None or tl is None: sys.exit(f"没有 {src}/photo.json 或 timeline.json：先跑 new_episode.py / scenes_from_checklist.py / make_timeline.py")
    folder = package_dir(ep, spec)
    card = folder and package_file(folder, "讲稿卡")
    checklist = folder and package_file(folder, "发布清单")
    custom = f"{src}/custom.tsx"
    return {"ep": ep, "spec": spec, "tl": tl, "smap": rd(f"{src}/scenemap.json"), "starts": rd(f"{src}/starts.json"),
            "folder": folder, "card": card, "checklist": checklist, "points": parse_card(card) if card else None,
            "manifest": rd(f"{ROOT}/src/sfx-manifest.json") or {}, "custom": open(custom, encoding="utf-8").read() if os.path.exists(custom) else ""}


# ---------- 检查 ----------
class Report:
    def __init__(self): self.items = []
    def add(self, level, kind, where, msg): self.items.append({"level": level, "kind": kind, "where": where, "msg": msg})
    def count(self, level): return sum(1 for f in self.items if f["level"] == level)


def item_times(it, steps, hold):
    """场景内帧号：(占位起, 出现, 收走)。at 超出这场的要点数返回 None（永远不出）"""
    n, s = len(steps), it.get("at") or 0
    if s > n - 1: return None
    a0 = steps[s] + (it.get("delay") or 0)
    end = math.inf
    u = it.get("until")
    if u is not None:   # 和 engine.tsx 的 endOf 一样：until 超出要点数时按最后一条算
        end = steps[min(u, n - 1)] + (it.get("untilDelay") or 0)
        if u + 1 < n: end = min(end, steps[u + 1])
    return steps[s], (max(hold, a0) if hold else a0), end


def graph_node_beats(it):
    """graph 每个节点什么时候出 → [(要点下标, delay)]，和 engine.tsx 的 graph 一样：节点 at 相对元素的 at，没写 at 的节点跟元素的 delay"""
    s0 = it.get("at") or 0
    return [(s0 + (nd.get("at") or 0), nd["delay"] if nd.get("delay") is not None else 0 if nd.get("at") else it.get("delay") or 0) for nd in it["nodes"]]


def sub_beats(it):
    """元素里各自到点的部件 → [(要点下标, delay)]：graph 的节点和连线、rank 的每次换序"""
    s0 = it.get("at") or 0
    if it["type"] == "graph":
        return graph_node_beats(it) + [(s0 + e["at"], e.get("delay") or 0) for e in it.get("edges") or [] if e.get("at") is not None]
    if it["type"] == "rank":
        return [(s, 0) for s in (it.get("orderAt") or [s0 + i for i in range(len(it["orders"]))])[1:]]
    return []


def scene_layout(sc, style):
    """场景 → ({组名: 框}, {组名: [元素]})，和 engine.tsx 的 makeScene 一样分组"""
    lb = lambda b: {**b, "y": b["y"] + 40} if style.get("letterbox") and "y" in b and "bottom" not in b and b["y"] < 170 else b
    L = LAYOUTS.get(style.get("layout", "topleft"), DEFAULT_BOX)
    boxes = {"main": lb(region_box(sc.get("box"), CENTER_BOX if sc.get("center") else L))}
    for k, v in (sc.get("boxes") or {}).items(): boxes[k] = lb(region_box(v, DEFAULT_BOX))
    if sc.get("split"):
        boxes.setdefault("L", lb(SPLIT_BOX["L"])); boxes.setdefault("R", lb(SPLIT_BOX["R"]))
    groups = {}
    for it in sc.get("items") or []:
        if it["type"] in ("sfx", "custom"): continue
        groups.setdefault(it.get("box") or "main", []).append(it)
    return boxes, groups


def group_rect(box, kind, card_w, label, measured):
    """一组字在画面上的框 (x0, y0, x1, y1)；measured = [(高, 宽)]"""
    if kind:
        hp, vp, lab = CARD[kind]
        w, h = card_w, vp + (lab if label else 0) + sum(m[0] for m in measured)
    else:
        w, h = max(m[1] for m in measured), sum(m[0] for m in measured) + GAP * (len(measured) - 1)
    bx, bw, align = box.get("x", 0), box.get("w", CARD_W), box.get("align", "left")
    x0 = bx if align == "left" else bx + bw - w if align == "right" else bx + (bw - w) / 2
    if "bottom" in box: y1 = H - box["bottom"]; y0 = y1 - h
    else: y0 = box.get("y", 120); y1 = y0 + h
    return (x0, y0, x0 + w, y1)


def overlap(a, b, tol=6):
    return a[0] < b[2] - tol and b[0] < a[2] - tol and a[1] < b[3] - tol and b[1] < a[3] - tol


def aroll_frames(spec, tl):
    """→ 每帧的出镜模式（没有出镜层返回 None），和 aroll.tsx 的 buildArollSegs 一样铺"""
    ar, total, points = spec.get("aroll"), tl["total"], tl.get("points") or {}
    if not ar: return None
    F = lambda at: 0 if at == "0.1" else total if at == "end" else points.get(at)
    frames = [ar.get("idle", "bubble")] * total
    cues = [c for c in ar.get("cues", []) if F(c["at"][0]) is not None and F(c["at"][1]) is not None]
    for c in sorted(cues, key=lambda c: F(c["at"][0])):
        a = F(c["at"][0]); b = min(total, F(c["at"][1]), a + round(c["max"] * FPS) if c.get("max") else total)
        frames[a:b] = [c["mode"]] * max(0, b - a)
    hide = set(ar.get("hideOn", ["chapter", "series"]))
    for sc in tl["scenes"]:
        if sc["scene"] in hide: frames[sc["from"]:sc["from"] + sc["dur"]] = ["hide"] * sc["dur"]
    return frames[:total]


def bubble_rect(spec, sc, layout):
    ar = spec.get("aroll") or {}
    side = sc.get("arollSide") or ("left" if (ar.get("layout") or layout) == "right" else "right")
    bx, by = BUBBLE_AT[side]
    b = {"d": 260, "x": bx, "y": by, **(ar.get("bubble") or {})}
    d = round(b["d"] * BUBBLE_SIZE[sc["arollSize"]]) if sc.get("arollSize") in BUBBLE_SIZE else b["d"]
    if sc.get("arollPos"): cx, cy = sc["arollPos"]
    else:
        g = (d - b["d"]) / 2
        cx, cy = b["x"] + (-g if side == "right" else g), b["y"] + (g if side == "right" else -g)
    return (cx - d / 2, cy - d / 2, cx + d / 2, cy + d / 2)


def check(b, stage=None):
    """→ (Report, stage)"""
    R = Report()
    spec, tl, ep = b["spec"], b["tl"], b["ep"]
    style, total = spec.get("style") or {}, tl["total"]
    stage = stage or ("draft" if tl.get("source") == "estimate" else "final")
    timing = "拦" if stage == "final" else "提醒"
    points = b["points"]
    pts = sorted((f, k) for k, f in (tl.get("points") or {}).items())
    def point_at(fr):
        k = None
        for f, i in pts:
            if f > fr: break
            k = i
        return k or "—"
    by_id = {sc["id"]: sc for sc in spec.get("scenes", [])}
    layout = style.get("layout", "topleft")

    # ---- 讲稿卡、场景表、时间轴、出镜 cue 对不对得上 ----
    if not b["folder"]: R.add("拦", "选题文件夹", "photo.json", "找不到本期的选题文件夹：photo.json 写上 \"folder\": \"<选题文件夹名>\"（scenes_from_checklist.py 会写）")
    elif not points: R.add("拦", "讲稿卡", b["folder"], "选题文件夹里没有 *-讲稿卡.md")
    if points:
        ids = [p["id"] for p in points]
        if b["smap"] is not None:
            bad = [k for k in b["smap"] if k not in ids]
            if bad: R.add("拦", "要点id", "scenemap.json", "讲稿卡里没有这些起始要点：" + "、".join(bad) + "（讲稿卡改过要点：改场景表，重跑 scenes_from_checklist.py）")
            if b["checklist"]:
                import scenes_from_checklist as sfc
                try:
                    marks, _ = sfc.scene_marks(open(b["checklist"], encoding="utf-8").read(), points)
                    fresh = {points[k]["id"]: r[1].strip("`") for k, r in marks}
                    if fresh != b["smap"]:
                        diff = sorted(set(fresh.items()) ^ set(b["smap"].items()), key=lambda x: ids.index(x[0]) if x[0] in ids else 0)
                        R.add("拦", "场景表", "发布清单", "分场景表改过、还没同步：" + "、".join(f"{k}→{v}" for k, v in diff[:6]) + "（重跑 scenes_from_checklist.py）")
                except SystemExit as e:
                    R.add("拦", "场景表", "发布清单", str(e))
        tp = tl.get("points") or {}
        if tp and set(tp) != set(ids):
            R.add("拦", "要点id", "timeline.json", "时间轴的要点和讲稿卡对不上（多 " + ("、".join(sorted(set(tp) - set(ids))) or "—") + "，少 " + ("、".join(sorted(set(ids) - set(tp), key=ids.index)) or "—") + "）：重跑 make_timeline.py")
    for c in (spec.get("aroll") or {}).get("cues", []):
        for at in c["at"]:
            if at not in ("0.1", "end") and at not in (tl.get("points") or {}):
                R.add("拦", "要点id", "aroll.cues", f"出镜 cue 的要点 id「{at}」时间轴里没有（讲稿卡改过要点就改 cue）")
    in_tl = {sc["scene"] for sc in tl["scenes"]}
    for sc in tl["scenes"]:
        if sc["scene"] != "chapter" and sc["scene"] not in by_id:
            R.add("拦", "场景", sc["scene"], "时间轴里有这个场景，photo.json 里没有：补上场景，或重跑 scenes_from_checklist.py")
    for sid in by_id:
        if sid not in in_tl: R.add("提醒", "场景", sid, "photo.json 里有、时间轴里没有：录的时候跳过了，或者场景表删了")

    # ---- 起点表（录后）----
    if stage == "final":
        if tl.get("source") != "starts": R.add("拦", "起点表", "timeline.json", "时间轴还是按字数估的：填 starts.json 后跑 make_timeline.py --starts")
        st = b["starts"]
        if st is None: R.add("拦", "起点表", f"src/{ep}/starts.json", "没有要点起点表")
        elif points:
            ids = [p["id"] for p in points]
            miss = [i for i in ids if st.get(i) in (None, "")]
            extra = [k for k in st if k not in ids and k != "end"]
            if miss: R.add("拦", "起点表", "starts.json", "没填：" + "、".join(miss))
            if extra: R.add("拦", "起点表", "starts.json", "讲稿卡里没有：" + "、".join(extra))
            sec = {}
            for k, v in st.items():
                if v in (None, ""): continue
                if not (isinstance(v, (int, float)) or TIME.match(str(v).strip())): R.add("拦", "起点表", f"starts.json {k}", f"时间「{v}」格式不对：写秒数或 mm:ss.s"); continue
                s = 0.0
                for part in str(v).strip().split(":"): s = s * 60 + float(part)
                sec[k] = s
            end = sec.get("end")
            seq = [(i, sec[i]) for i in ids if i in sec]
            for (i, a), (j, c) in zip(seq, seq[1:]):
                if c < a: R.add("拦", "起点表", f"starts.json {j}", f"{j}（{c:.1f} 秒）比上一条 {i}（{a:.1f} 秒）早：时间往回走了")
                elif 0 < c - a < 0.5: R.add("提醒", "起点表", f"starts.json {j}", f"{i} 和 {j} 只差 {c - a:.2f} 秒：没讲的要点要填得和下一条完全一样，不然那一场会闪一下")
            for i, s in seq:
                if s < 0 or (end is not None and s > end): R.add("拦", "起点表", f"starts.json {i}", f"{s:.1f} 秒不在 0 到 end（{end}）之间")
        if spec.get("aroll") and not os.path.exists(f"{ROOT}/public/{spec['aroll']['src']}"):
            R.add("拦", "出镜代理", f"public/{spec['aroll']['src']}", "没有 A-roll 代理：按 SKILL 的 ffmpeg 一行转 1080p 静音代理")

    # ---- 图 ----
    used = {}
    for sc in spec.get("scenes", []):
        for code in [sc.get("photo"), (sc.get("swap") or {}).get("photo"), *((sc.get("split") or {}).get("photos") or [])]:
            if code: used.setdefault(("S", code), sc["id"])
        for it in sc.get("items") or []:
            imgs = [it.get("img")] + [c.get("img") for c in it.get("cards") or []] + [n.get("img") for n in it.get("nodes") or []]
            for img in imgs:
                if img: used.setdefault(("C", img), sc["id"])
        for pg in (sc.get("doc") or {}).get("pages") or []: used.setdefault(("D", pg["src"]), sc["id"])
    if any(sc["scene"] == "chapter" for sc in tl["scenes"]): used.setdefault(("S", spec.get("chapterPhoto")), "chapter")
    from PIL import Image
    pics = {}
    if b["folder"] and os.path.isdir(f"{b['folder']}/图片素材"):
        for f in os.listdir(f"{b['folder']}/图片素材"):
            for kind, rx in CODE.items():
                m = rx.search(f)
                if m: pics.setdefault(f"{kind}{int(m.group(1)):02d}" + ((m.group(2) or "").upper() if kind == "S" else ""), f"{b['folder']}/图片素材/{f}")
    for (kind, code), sid in sorted(used.items(), key=lambda x: x[0]):
        path = {"S": f"{ROOT}/public/{spec['photos']}/{code}.jpg", "C": f"{ROOT}/public/{ep}/cards/{code}.jpg", "D": f"{ROOT}/public/{code}"}[kind]
        name = os.path.splitext(os.path.basename(code))[0] if kind == "D" else code
        if not os.path.exists(path): R.add("拦", "缺图", sid, f"{name} 还没入库（{os.path.relpath(path, ROOT)}）"); continue
        if kind == "S" and Image.open(path).info.get("comment") == b"placeholder":
            R.add("拦" if stage == "final" else "提醒", "占位图", sid, f"{name} 还是占位图"); continue
        raw = pics.get(name)
        if not raw: R.add("提醒", "原图", sid, f"图片素材/ 里没有 {name} 的原图：换机器重新入库会缺"); continue
        if kind in ("S", "D") and Image.open(raw).width < 2560:
            R.add("拦", "图太小", sid, f"{name} 原图宽 {Image.open(raw).width}，要 ≥ 2560（{'重出' if kind == 'S' else '按 2 倍像素比重截'}）")

    # ---- 环境声 ----
    have = [x.get("variant") for x in b["manifest"].get("ambience", []) if x.get("variant")]
    for sc in spec.get("scenes", []):
        v = sc.get("ambience")
        if isinstance(v, str) and not any(h in v or v in h for h in have):
            R.add("拦", "环境声", sc["id"], f"环境声「{v}」库里没有（只有 {'、'.join(have) or '—'}）：改成现有的，或按 工具/音效库/补充音效清单.md 补")

    # ---- 逐场景：下标、字号折行、出界、叠字、小圆 ----
    frames_mode = aroll_frames(spec, tl)
    active = bytearray(total)          # 这一帧画面有变化（或者是出镜全屏 / 模版片子：一直在动）
    text_on = [0] * total              # 这一帧屏上有几条字（按 v2 的数法）
    gold_scene, prev_shot, counts = {}, [], {"slam": 0, "solid": 0, "paper": 0, "gradient": 0, "stagger": 0}
    for sc_t in tl["scenes"]:
        f0, dur, steps = sc_t["from"], sc_t["dur"], sc_t["steps"]
        sid = sc_t["scene"]
        if f0 < total: active[f0] = 1      # 换场景算变化；要点起点本身不算（那一条没出字、没收字，画面就没变）
        sc = by_id.get(sid)
        if sc is None: continue
        if sc.get("type") == "chapter": continue
        if sc.get("type") == "series":   # 栏目卡：1 条要点 → 1.5 秒滚序号、再 1.5 秒出 tagline；多条 → 跟第 2、3 条
            for off in (45, 90) if len(steps) == 1 else steps[1:3]:
                if off < dur: active[min(total - 1, f0 + off)] = 1
            continue
        enter = "flip" if sid == "chapter" else style.get("enter", "blur")
        hold = CROSS if enter != "cut" else 0
        n = len(steps)
        where = lambda off=0: f"{sid} {ts(f0 + off)}（{point_at(f0 + off)}）"
        # 下标越界
        for it in sc.get("items") or []:
            for key in ("at", "until", "strikeAt"):
                if it.get(key) is not None and it[key] > n - 1:
                    R.add("拦", "要点下标", where(), f"{it['type']}「{(it.get('text') or it.get('name') or '')[:12]}」的 {key}={it[key]}，这场只有 {n} 条要点（讲稿卡增删过要点就挪下标）")
        for key, val in (("swap.at", (sc.get("swap") or {}).get("at")), ("split.at", max((sc.get("split") or {}).get("at") or [0]))):
            if val is not None and val > n - 1: R.add("拦", "要点下标", where(), f"{key}={val}，这场只有 {n} 条要点")
        # 变化：换图、分屏、划线、文档页每一拍、出字收字
        if sc.get("swap") and sc["swap"]["at"] <= n - 1: active[min(total - 1, f0 + steps[sc["swap"]["at"]] + (sc["swap"].get("delay") or 0))] = 1
        for s in (sc.get("split") or {}).get("at") or []:
            if s <= n - 1: active[min(total - 1, f0 + steps[s])] = 1
        customs = [it for it in sc.get("items") or [] if it["type"] == "custom"]
        for it in customs:
            if it.get("name") == "doc": continue
            end = min(total, f0 + dur)                   # 模版片子、自画图表：自己在动，整场算有变化；整张图算 1 条字
            active[f0:end] = b"\x01" * (end - f0)
            tm = item_times(it, steps, hold)
            if tm and tm[1] < dur:
                for q in range(f0 + tm[1], min(end, f0 + min(dur, tm[2]))): text_on[q] += 1
        for beat in (sc.get("doc") or {}).get("beats") or []:
            at = beat.get("at") or 0
            if at <= n - 1: active[min(total - 1, f0 + steps[at] + (beat.get("delay") or 0))] = 1
        if any(it.get("name") == "doc" for it in customs):
            for k in range(f0, min(total, f0 + dur)): text_on[k] += 1   # 文档页整页算 1 条字
        # 分组：框、卡、元素的时间
        boxes, groups = scene_layout(sc, style)
        states, bubble = [], bubble_rect(spec, sc, layout) if spec.get("aroll") else None
        for k, items in groups.items():
            box = boxes.get(k, boxes["main"])
            kind = box.get("card") or (sc.get("card") if k == "main" else None)
            label = box.get("label") or (sc.get("cardLabel") if k == "main" else None)
            card_w = (box.get("cardW") or sc.get("cardW") or CARD_W) if kind else None
            avail = card_w - CARD[kind][0] if kind else box.get("w", CARD_W)
            if kind in ("solid", "paper"): counts[kind] += 1
            tab_color = box.get("tabColor") or (sc.get("cardColor") if k == "main" else None)
            if kind and tab_color in ("teal", "coral"):
                R.add("提醒", "正负色", where(), f"分类签用了 {tab_color}：只在正负对比（涨跌、赚亏）时用，中性信息不写颜色")
            timed = []
            for it in items:
                tm = item_times(it, steps, hold)
                if tm is None: continue
                hgt, wid, over, lvl = measure(it, avail)
                for ln, w in over:
                    R.add(lvl, "会折行", where(tm[1]), f"「{ln[:16]}」约 {w} px，{'卡里' if kind else '这一栏'}只有 {avail} px 宽，会自动折行：拆成两句或砍字（别缩字号）")
                timed.append((tm, hgt, wid, it))
                # v2 数法：stack 每张卡、photorow 每张卡各算 1；graph 每个节点算 1，从节点自己出来算起
                if it["type"] == "graph":
                    spans = [(max(tm[1], steps[min(n - 1, s)] + d), tm[2]) for s, d in graph_node_beats(it)]
                else:
                    weight = len(it["items"]) if it["type"] == "stack" else len(it["cards"]) if it["type"] == "photorow" else 1 if it["type"] in TEXT_TYPES | {"photocard"} else 0
                    spans = [(tm[1], tm[2])] * weight
                for a, e in spans:
                    for q in range(f0 + int(a), min(total, f0 + min(dur, e))): text_on[q] += 1
                if tm[1] < dur: active[min(total - 1, f0 + tm[1])] = 1
                if tm[2] < dur: active[min(total - 1, f0 + int(tm[2]))] = 1
                for s, d in sub_beats(it):
                    if s <= n - 1 and steps[s] + d < dur: active[min(total - 1, f0 + steps[s] + d)] = 1
                if it["type"] == "tag" and it.get("color") in ("teal", "coral"):
                    R.add("提醒", "正负色", where(tm[1]), f"标签「{it['text'][:8]}」用了 {it['color']}：teal / coral 只表示正负，中性标签不写颜色")
                if it["type"] == "slam": counts["slam"] += 1
                if it.get("textfx") == "gradient": counts["gradient"] += 1
                if it.get("stagger") or it["type"] == "stagger": counts["stagger"] += 1
                gold = (it["type"] in ("h", "big", "stagger") and (it.get("color") == "gold" or "**" in (it.get("text") or "") or it.get("textfx") == "gradient")) \
                    or (it["type"] in ("slam", "count", "odometer") and it.get("color") in (None, "gold"))
                if gold and (it.get("size") or SIZE.get(it["type"], 88)) >= 88: gold_scene.setdefault(sid, []).append(it)
                if it.get("strikeAt") is not None and it["strikeAt"] <= n - 1: active[min(total - 1, f0 + steps[it["strikeAt"]] + (it.get("strikeDelay") or 0))] = 1
            states.append((k, box, kind, card_w, label, timed))
        # 每个变化时刻各组字的框：一组还没收、另一组就来，要在同一时刻比
        rects_by_time = {}
        for t in sorted({int(x) for *_, timed in states for tm, *_ in timed for x in tm if x < dur}):
            for k, box, kind, card_w, label, timed in states:
                occ = [(h, w) for (o, a, e), h, w, _ in timed if o <= t < e]
                if occ and any(a <= t < e for (o, a, e), *_ in timed):
                    rects_by_time.setdefault(t, []).append((k, group_rect(box, kind, card_w, label, occ)))
        # 出界、字幕区、抖音图标列、两组叠在一起、小圆压字、压到文档页
        seen = set()
        for t, rects in sorted(rects_by_time.items()):
            live = [(k, r) for k, r in rects]
            for k, r in live:
                if r[3] > SUBTITLE_Y + 4 and not (layout == "bottom" and k == "main") and ("sub", k) not in seen:
                    seen.add(("sub", k)); R.add("拦", "进字幕区", where(t), f"{k} 那组字估算底边 y≈{r[3]:.0f}，过了字幕线 {SUBTITLE_Y}：收掉前面的字（until）、拆场景，或者往上挪")
                if r[2] > SAFE_RIGHT_X + 4 and ("right", k) not in seen:
                    seen.add(("right", k)); R.add("拦", "压图标列", where(t), f"{k} 那组字右边到 x≈{r[2]:.0f}，压到抖音右侧图标列（x > {SAFE_RIGHT_X}）")
                if r[1] < 0 and ("top", k) not in seen:
                    seen.add(("top", k)); R.add("拦", "出画", where(t), f"{k} 那组字顶到 y≈{r[1]:.0f}，出画了")
                if any(it.get("name") == "doc" for it in customs) and overlap(r, DOC_WIN) and ("doc", k) not in seen:
                    seen.add(("doc", k)); R.add("拦", "压文档页", where(t), f"{k} 那组字压到右边的文档页窗口：字放 box \"left\"（x 90–990）")
                fm = frames_mode[min(total - 1, f0 + t)] if frames_mode else None
                if bubble and fm == "bubble" and overlap(r, bubble) and ("bub", k) not in seen:
                    seen.add(("bub", k)); R.add("拦", "小圆压字", where(t), f"出镜小圆（{bubble[0]:.0f}–{bubble[2]:.0f}, {bubble[1]:.0f}–{bubble[3]:.0f}）压到 {k} 那组字：换 arollSide 或给场景 arollPos")
                if fm == "half" and overlap(r, HALF) and ("half", k) not in seen:
                    seen.add(("half", k)); R.add("拦", "小圆压字", where(t), f"半屏出镜卡（x 60–700）压到 {k} 那组字：half 只配 right 母版，字放右边")
            for i in range(len(live)):
                for j in range(i + 1, len(live)):
                    if overlap(live[i][1], live[j][1]) and ("pair", live[i][0], live[j][0]) not in seen:
                        seen.add(("pair", live[i][0], live[j][0]))
                        R.add("拦", "字叠字", where(t), f"{live[i][0]} 和 {live[j][0]} 两组字叠在一起：前一组加 until 收掉，或者换个区域")
        # 同屏超 4
        on = [text_on[q] for q in range(f0, min(total, f0 + dur))]
        peak = max(on, default=0)
        if peak > 4: R.add("提醒", "同屏超4", where(on.index(peak)), f"同屏最多 {peak} 条字（v2 上限 4）：讲述性的字删掉让口播说、前面的字用 until 收掉，或者拆成两场")
        numfx = sorted({it["type"] for it in sc.get("items") or [] if it["type"] in ("odometer", "flap", "slam")})
        if len(numfx) >= 2: R.add("提醒", "数值动效", where(), f"一场里同时用了 {'、'.join(numfx)}：数值动效一场一种")
        # 小圆放右下（这场出镜是小圆时）
        if bubble and "bubble" in frames_mode[f0:f0 + dur]:
            cx, cy = (bubble[0] + bubble[2]) / 2, (bubble[1] + bubble[3]) / 2
            if cx > 1500 and cy > 600: R.add("拦", "小圆位置", where(), f"出镜小圆中心在右下（{cx:.0f}, {cy:.0f}）：抖音的点赞列和「全屏观看」按钮压在那里，改右上或左下")
        # 连续三场同图同推拉
        shot = (sc.get("photo"), sc.get("move", "in"))
        prev_shot = (prev_shot + [shot])[-3:]
        if len(prev_shot) == 3 and len(set(prev_shot)) == 1: R.add("提醒", "同图同推拉", where(), f"连续三场都是 {shot[0]}、{shot[1]}：换 move 或 origin")

    # ---- 一个场景两处金色大字；一期里的次数上限 ----
    for sid, its in gold_scene.items():
        if len(its) >= 2: R.add("提醒", "金色大字", sid, f"一场里 {len(its)} 处金色大字（强调色只给一处）")
    for kind, cap in (("slam", 2), ("solid", 2), ("paper", 1), ("gradient", 1), ("stagger", 2)):
        if counts[kind] > cap: R.add("提醒", "次数", ep, f"{kind} 用了 {counts[kind]} 次，一期最多 {cap} 次")

    # ---- 8 秒无变化（出镜全屏 / 半屏时人在说话，算有变化；出镜切换那一帧算变化）----
    if frames_mode:
        for f, m in enumerate(frames_mode):
            if m in ("full", "half") or (f and m != frames_mode[f - 1]): active[f] = 1
    run_start = None
    for f in range(total + 1):
        on = f == total or active[f]
        if not on and run_start is None: run_start = f
        if on and run_start is not None:
            if f - run_start > NO_CHANGE:
                sid = next((sc["scene"] for sc in tl["scenes"] if sc["from"] <= run_start < sc["from"] + sc["dur"]), "—")
                R.add(timing, "8秒无变化", f"{sid} {ts(run_start)}–{ts(f)}（{point_at(run_start)}）", f"{(f - run_start) / FPS:.1f} 秒画面没有变化：加一条字、收一条字、换图，或者切一下出镜")
            run_start = None

    # ---- 呼吸段：每章至少一处 ≥ 3 秒没字、出镜在 ----
    chapters = [sc for sc in tl["scenes"] if sc["scene"] == "chapter"]
    for i, ch in enumerate(chapters):
        a = ch["from"] + ch["dur"]
        z = chapters[i + 1]["from"] if i + 1 < len(chapters) else total
        best, run = 0, 0
        for f in range(a, z):
            ok = text_on[f] == 0 and (frames_mode is None or frames_mode[f] in ("bubble", "full", "half"))
            run = run + 1 if ok else 0
            best = max(best, run)
        if best < BREATH: R.add("提醒", "呼吸段", f"第 {ch.get('chapter', i + 1)} 章", f"没有 3 秒以上没字的呼吸段（最长 {best / FPS:.1f} 秒）：挑一处讲述性的要点不上字，留给出镜和底图")

    # ---- custom.tsx 里的匀速运动（12 原则：动的东西要有缓动）----
    for no, line in enumerate(b["custom"].splitlines(), 1):
        if "interpolate(" in line and "easing" not in line and re.search(r"translate|scale\(|rotate|width|height|left|top", line):
            R.add("提醒", "匀速运动", f"src/{ep}/custom.tsx:{no}", "位移 / 缩放 / 宽高是匀速插值：加 easing（easeOut 进场、easeIn 出场、easeInOut 移动，见 src/photo/motion.ts）")
    return R, stage


def report(ep, R, stage):
    title = {"draft": "录前", "final": "录后"}[stage]
    print(f"{ep} · {title}检查：拦 {R.count('拦')} · 提醒 {R.count('提醒')}")
    for level in ("拦", "提醒"):
        rows = [f for f in R.items if f["level"] == level]
        if not rows: continue
        print(level)
        for f in rows: print(f"  [{f['kind']}] {f['where']}  {f['msg']}")


def gate(ep, stage=None):
    """render.py 渲之前调：打印检查结果，没有「拦」返回 True"""
    R, stage = check(load(ep), stage)
    report(ep, R, stage)
    return R.count("拦") == 0


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args: sys.exit(__doc__)
    stage = sys.argv[sys.argv.index("--stage") + 1] if "--stage" in sys.argv else None
    if stage not in (None, "draft", "final"): sys.exit("--stage 写 draft 或 final")
    R, stage = check(load(args[0]), stage)
    report(args[0], R, stage)
    sys.exit(1 if R.count("拦") else 0)


if __name__ == "__main__":
    main()
