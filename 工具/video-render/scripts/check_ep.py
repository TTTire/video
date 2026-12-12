"""渲染前把本期查一遍：禁用清单 + 视觉语言 v2 + 12 原则视频版，能用代码查的都在这里。
用法（在 工具/video-render 下）：python scripts/check_ep.py <期号> [--stage draft|final]
  拦    不改不能渲。render.py 渲拼图、小样、全片前自动跑，有拦就停（render.py … --skip-check 跳过，只在排查时用）
  提醒  看一眼，有理由可以不改
  stage：draft = 录前（时间轴按字数估）：允许占位图、不查起点表，跟时间有关的规则只提醒；final = 录后。不写时按 timeline.json 的 source 定。
字宽、字高是按字体度量估的（得意黑汉字 0.8 em、思源黑 / 文楷 / 宋体 1 em），和真实排版差几个像素；拼图照样要人看一遍。
版式常数抄自 src/photo/kit.tsx、engine.tsx、cards.tsx、aroll.tsx、docpage.tsx，改那边要同步这里。
画面字查重读成片的中文字幕（<选题名>-中文字幕.srt），没有就读粗剪的 srt；都没有这项不查。挂词（word）读粗剪的 words.json（word_delays.py 同一套）。
"""
import glob, json, math, os, re, sys

from common import FPS, ROOT, comp_of, duplicate_note, package_dir, package_file, parse_starts, raw_images, source_changed
from card import parse_card
import word_delays

# ---------- 版式常数 ----------
W, H = 1920, 1080
SAFE_RIGHT_X, SUBTITLE_Y = 1620, 820
COLS = {"L": {"x": 90, "w": 900}, "C": {"x": 510, "w": 900, "align": "center"},
        "R": {"x": SAFE_RIGHT_X - 860, "w": 860, "align": "right"}, "W": {"x": 90, "w": 1740, "align": "center"}}
ROWS = {"T": {"y": 120}, "M": {"y": 400}, "B": {"bottom": 270}}
REGIONS = {r + c: {**COLS[c], **ROWS[r]} for r in ROWS for c in COLS}
DEFAULT_BOX = {"x": 90, "y": 120, "w": 900}
CENTER_BOX = {"x": 90, "y": 110, "w": 1740, "align": "center"}
LAYOUTS = {"topleft": DEFAULT_BOX, "bottom": {"x": 160, "w": 1600, "bottom": 260, "align": "center"},
           "right": {"x": SAFE_RIGHT_X - 860, "y": 120, "w": 860, "align": "right"},
           "center": {"x": 90, "y": 300, "w": 1740, "align": "center"}}
SPLIT_BOX = {"L": {"x": 70, "y": 100, "w": 820}, "R": {"x": 1030, "y": 100, "w": 820}}
CARD = {"tab": (120, 82, 81), "notch": (144, 90, 68), "solid": (120, 98, 57), "paper": (120, 88, 63)}   # 横向内边距、纵向内边距、签多占的高（cards.tsx 的签 34 px、行高 1.2、签下的间距）
CARD_W, GAP = 900, 22
SIZE = {"h": 88, "t": 44, "big": 180, "quote": 48}
CROSS, EXIT = 8, 8                        # motion.ts 的 DUR.cross / DUR.exit
NO_CHANGE, BREATH = 8 * FPS, 3 * FPS      # 8 秒无变化；呼吸段至少 3 秒
DOC_WIN = (90, 60, 1620, 820)             # 文档页窗口：字幕线以上、抖音图标列以左
DOC_READ, DOC_MAX_SCALE, DOC_FIT, DOC_FOCUS = 80, 1.5, 0.96, (0.92, 0.55)   # docpage.tsx 的 READ / MAX_SCALE / FIT / FOCUS_W、FOCUS_H
DOC_READ_MIN = 58                         # 高亮框在画面上至少这么高：中文字高约 50 px，抖音竖屏信息流里约 10 pt
DOC_WHOLE = 4 * FPS                       # 整页（没对准哪一块）停超过 4 秒提醒
MOVE, FLIP, WIPE = 24, 16, 14             # motion.ts 的 DUR.move / flip / wipe
GLOSS_SIZE, GLOSS_PAD, GLOSS_MAX, GLOSS_HOLD = 50, 2 * 26 + 6, 16, 2 * FPS   # docpage.tsx 的短译字号、左右内边距加左边那道黄；短译字数上限、至少露几帧
TEXT_MAX, SCREEN_MAX, PER_MIN = 8, 2, 4   # 叠字每条 ≤ 8 字（数字不算）、同屏 ≤ 2 条、整期每分钟 ≤ 4 条
TEXT_HOLD = 45                            # 带字的元素至少露 1.5 秒才读得完
NEAR = 12                                 # 同屏两组字的框之间至少留 12 px，再近看着像粘在一起
DUP_WIN = 4.0                             # 画面字查重：看出字时刻前后 4 秒的字幕
# 手机上看得清：抖音里竖着拿手机看横屏，画面缩到 0.5625 倍（douyin-safe-zone.md「换算」）。手机 1080 px 宽 ≈ 6.7 cm（0.062 mm/px），离眼 35 cm；
# 汉字认得出的阈值约 5.2 角分（Zhang 2020，粗黑体、正常视力），短标签看一眼至少要 2 倍 ≈ 10.4 角分 ≈ 1.06 mm ≈ 17 px 字高 ≈ 19 px 字号，
# 换回画面就是 34 px：t 44（手机 25 px）、tag 42 过线，图表里 22–30 的标注、实体卡 16 的英文、液面 26 的标签过不了。
# 流畅阅读要 3.4 倍（Wang 2019）≈ 57 px，烧进 4K 版的字幕（1080p 下 64 px）和 h 88 都够；分类签 34（cards.tsx 固定，手机 19 px）正好过线，签旁的英文小字 sub 26 和字幕不算：引擎定的、字幕另算
PHONE_SCALE, PHONE_MIN = 0.5625, 34
PHONE_SUB = {"stack": ("items", "small", 36), "photocard": (None, "sub", 16), "photorow": ("cards", "sub", 16), "graph": ("nodes", "sub", 22),
             "fill": (None, "label", 26), "units": (None, "label", 30), "nums": ("items", "label", 30), "count": (None, "label", 40),
             "odometer": (None, "label", 36), "flap": (None, "label", 36), "slam": (None, "label", 36)}   # 元素里固定字号的小字：(列表字段, 字段, engine.tsx / numfx.tsx 里的字号)
SLOW_MOVE = 60                            # custom.tsx 里对一个元素连续缩放 / 旋转超过这么多帧算慢速缩放（字停稳以后会一个像素一个像素地跳）
PLAIN_TEXT = {"h", "t", "tag", "big", "stamp", "stagger"}   # 按字数、条数管的纯字元素
LABELS = {"stack": ("items", ("big", "small")), "graph": ("nodes", ("text", "title")), "photorow": ("cards", ("title",)), "photocard": (None, ("title",))}   # 图里的字（每张卡、每个节点上的词）也按 TEXT_MAX 管
BUBBLE_AT = {"left": (220, 650), "right": (1770, 290)}
BUBBLE_SIZE = {"m": 1.3, "l": 1.6}
HALF = (60, 90, 700, 810)                 # 半屏出镜卡
TEXT_TYPES = {"h", "t", "tag", "big", "stamp", "count", "nums", "stagger", "compare", "odometer", "flap", "slam", "rank", "units", "fill"}
MARK = re.compile(r"\*\*|\[\[|\]\]|\(\(|\)\)|~~")
CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef\u3000-\u303f“”‘’]")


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
def subtitle_file(folder, card):
    """画面字查重用的字幕：成片的中文字幕，没有就用粗剪的 srt（成片和粗剪是同一条时间线）；都没有返回 None"""
    name = os.path.basename(card)[:-len("-讲稿卡.md")]
    for p in (f"{folder}/{name}-中文字幕.srt", f"{folder}/粗剪/{name}-粗剪.srt"):
        if os.path.exists(p): return p
    return None


def read_srt(path):
    """→ [(起秒, 止秒, 文字)]"""
    from make_timeline import parse_srt
    return parse_srt(path)


def card_title(card):
    """讲稿卡第一行的标题（去掉系列编号和「— 讲稿卡」）"""
    first = open(card, encoding="utf-8").readline().strip("# \n")
    return re.sub(r"^\d+/100[｜|]\s*|\s*[—-]+\s*讲稿卡\s*$", "", first)


def concept_names(checklist):
    """发布清单「事实核对」里写成「X的定义」「「X」词条」的原理名 → 这些词可以原样上字"""
    if not checklist: return []
    text = open(checklist, encoding="utf-8").read()
    m = re.search(r"^## 事实核对\s*$(.*)", text, re.M | re.S)
    sec = m.group(1) if m else ""
    return re.findall(r"([\u3400-\u9fffA-Za-z]{2,10})的定义", sec) + re.findall(r"「([^」]{2,10})」词条", sec)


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
    srt = card and subtitle_file(folder, card)
    words = card and word_delays.words_file(folder, spec, card)
    return {"ep": ep, "spec": spec, "tl": tl, "smap": rd(f"{src}/scenemap.json"), "starts": rd(f"{src}/starts.json"),
            "folder": folder, "card": card, "checklist": checklist, "points": parse_card(card) if card else None,
            "manifest": rd(f"{ROOT}/src/sfx-manifest.json") or {}, "custom": open(custom, encoding="utf-8").read() if os.path.exists(custom) else "",
            "subs": read_srt(srt) if srt else None, "words": word_delays.load_words(words) if words and os.path.exists(words) else None,
            "concepts": ([card_title(card)] if card else []) + concept_names(checklist)}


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


def rect_gap(a, b):
    """两个框之间的净距：分开的按最近两点的距离；两个方向都叠着的是负数（叠得浅的那个方向叠了多少）"""
    dx, dy = max(b[0] - a[2], a[0] - b[2]), max(b[1] - a[3], a[1] - b[3])
    return math.hypot(dx, dy) if dx > 0 and dy > 0 else max(dx, dy)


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


def text_len(s):
    """叠字算几个字：汉字一个算一个、英文一个词算一个；数字、标点、符号不算"""
    s = MARK.sub("", s)
    return len(re.findall(r"[\u3400-\u9fff\uf900-\ufaff]", s)) + len(re.findall(r"[A-Za-z]+", s))


def item_name(it):
    """报错里怎么叫一个元素：有字写字，没字写类型"""
    s = MARK.sub("", it.get("text") or it.get("title") or it.get("label") or "")
    return f"「{s[:12]}」" if s else it["type"]


# ---------- 画面字查重：画面字只放结论、概念名、核心数字、一组对比，或字幕里没念出来的原词 ----------
def spoken(s):
    """比对用的字：去掉文本标记、换行、标点、空格，只留汉字、字母、数字"""
    return re.sub(r"[^0-9A-Za-z\u3400-\u9fff\uf900-\ufaff]", "", MARK.sub("", s.replace("\\n", "")))


def edit_distance(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def is_gold(it, kind):
    """结论 / 揭晓的写法：金色、强调、solid 卡、slam、stamp，逐字入场的金句"""
    return (it["type"] in ("slam", "stamp") or kind == "solid" or it.get("color") == "gold" or it.get("textfx") == "gradient"
            or "**" in (it.get("text") or "") or bool(it.get("em")))


def is_concept(it, concepts):
    """概念名：定义词（宋体 / 渐变字），或本期讲稿卡标题、事实核对里的原理名里出现的词"""
    if it.get("font") == "song" or it.get("textfx") == "gradient": return True
    s = spoken(it.get("text") or "")
    return len(s) >= 2 and any(s in spoken(c) for c in concepts)


def doc_views(doc):
    """文档页每一拍的镜头 → [(缩放, 窗口中心对准页面上的 x, y（归一化）, 对准的框；None = 整页)]，页的 w / h 没填的那拍是 None。
    和 docpage.tsx 的 viewOf 同一套：有高亮的拍对准这一拍的高亮整句、按行高推到 DOC_READ，放不下按宽放满；中心夹在页内"""
    beats, pages = doc.get("beats") or [], doc.get("pages") or []
    ww, wh = DOC_WIN[2] - DOC_WIN[0], DOC_WIN[3] - DOC_WIN[1]
    keep = lambda c, size, win: 0.5 if size <= win else min(max(c, win / size / 2), 1 - win / size / 2)

    def union(bs):
        x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
        return [x0, y0, max(b[0] + b[2] for b in bs) - x0, max(b[1] + b[3] for b in bs) - y0]

    focus, line, out = [], [], []
    for i, b in enumerate(beats):
        same = i > 0 and beats[i - 1]["page"] == b["page"]
        hl = b.get("hl") or []
        focus.append(b["focus"] if "focus" in b else union(hl) if hl else focus[i - 1] if same else None)
        line.append(max(h[3] for h in hl) if hl else line[i - 1] if same and "focus" not in b else None)
        pg = pages[b["page"]] if b["page"] < len(pages) else {}
        pw, ph = pg.get("w") or 0, pg.get("h") or 0
        if not pw or not ph:
            out.append(None)
            continue
        fit, fb = min(ww / pw, wh / ph) * DOC_FIT, focus[i]
        if not fb:
            out.append((fit, 0.5, 0.5, None))
            continue
        s = min(DOC_MAX_SCALE, DOC_FOCUS[0] * ww / max(fb[2] * pw, 1e-6), DOC_FOCUS[1] * wh / max(fb[3] * ph, 1e-6))
        if line[i]: s = min(s, DOC_READ / (line[i] * ph))
        s = max(s, fit)
        out.append((s, keep(fb[0] + fb[2] / 2, pw * s, ww), keep(fb[1] + fb[3] / 2, ph * s, wh), fb))
    return out


def check_dup_text(R, b, shown):
    """画面字和同时段字幕重复的（提醒）。shown = [(场景 id, 全片帧, 要点 id, 元素, 卡种, 组名, 场景)]，只收纯字元素。
    两类：纯文字清单（一场里 ≥ 2 条不带数字的字，或一条用 · 、隔开的几项，每项都是出字前后 DUP_WIN 秒字幕的子串）；
    整句转述（一条不带数字的字整条是同时段字幕的子串）。放过：带数字、概念名、对比（compare / split / strikeAt / 一场里只差一两个字的一对）、
    结论（金色、solid、slam、stamp、强调）、开场钩子（0.1）、对白、下期预告那一场。文档页短译不在 items 里，本来就不比"""
    subs = b.get("subs")
    if not subs: return
    by_scene = {}
    for row in shown: by_scene.setdefault(row[0], []).append(row)
    for sid, rows in by_scene.items():
        sc = rows[0][6]
        if sid == "next" or any(spoken(it.get("text") or "").startswith(("下期", "下一期")) for *_, it, _k, _g, _s in rows): continue
        texts = [spoken(it.get("text") or "") for *_, it, _k, _g, _s in rows]
        pair = {i for i in range(len(rows)) for j in range(len(rows)) if i != j and texts[i] and texts[j]
                and max(len(texts[i]), len(texts[j])) >= 3 and edit_distance(texts[i], texts[j]) <= 2}
        hits = []   # (帧, 要点 id, 元素, [各项], [对上的字幕])
        for i, (_, fr, pid, it, kind, g, _) in enumerate(rows):
            s = texts[i]
            if not s or re.search(r"\d", s) or pid == "0.1" or it.get("quote") or it.get("strikeAt") is not None or i in pair: continue
            if is_gold(it, kind) or is_concept(it, b.get("concepts") or []) or (sc.get("split") and g in ("L", "R")): continue
            if re.search(r"[=→≈×÷<>]|\bvs\b", MARK.sub("", it["text"])): continue   # 等式、箭头：一组数的结论行，不是转述
            t = fr / FPS
            win = [c for c in subs if c[1] > t - DUP_WIN and c[0] < t + DUP_WIN]
            joined, starts = "", []
            for c in win:
                starts.append(len(joined)); joined += spoken(c[2])
            parts = [spoken(p) for p in re.split(r"[·・、]", MARK.sub("", it["text"]))] if re.search(r"[·・、]", it["text"]) else [s]
            parts = [p for p in parts if p]
            if parts and all(p in joined for p in parts):
                spans = [(joined.find(p), joined.find(p) + len(p)) for p in parts]   # 对上的那几条字幕（整条接起来比，一句跨两条也认）
                cues = [c[2] for c, a in zip(win, starts) if any(a < z and a + len(spoken(c[2])) > y for y, z in spans)]
                hits.append((fr, pid, it, parts, cues))
        singles = [h for h in hits if len(h[3]) == 1]
        lists = [h for h in hits if len(h[3]) > 1] + (singles if len(singles) >= 2 else [])
        if lists:
            fr, pid = min((h[0], h[1]) for h in lists)
            words = "".join(f"「{MARK.sub('', h[2]['text'])}」" for h in lists)
            quoted = " / ".join(dict.fromkeys(c for h in lists for c in h[4]))
            R.add("提醒", "画面字查重", f"{sid} {ts(fr)}（{pid}）", f"纯文字清单 {words} 都是口播原句（字幕：{quoted}）：删掉让口播说，或者只留结论、概念名、数字；能画成图的画成图")
        for fr, pid, it, parts, cues in singles:
            if len(singles) >= 2: break
            R.add("提醒", "画面字查重", f"{sid} {ts(fr)}（{pid}）", f"「{MARK.sub('', it['text'])}」整条是同时段字幕「{' / '.join(cues)}」的子串：删掉，或改成结论、概念名、数字（字幕里没念出来的原词才上字）；能画成图的画成图")


def box_name(box):
    """一个解析过的框 → 区域名（TL / MR…），对不上区域就写像素；只看位置，不看对齐"""
    geo = {k: box[k] for k in ("x", "y", "w", "bottom") if k in box}
    for name, r in REGIONS.items():
        if {k: r[k] for k in ("x", "y", "w", "bottom") if k in r} == geo: return name
    return " / ".join(f"{k} {v}" for k, v in geo.items())


def check_same_card(R, tl, by_id, style, where_of):
    """相邻两个非章节场景同一种卡、字在同一个区域（提醒）：章节卡隔开的不算相邻"""
    prev = None
    for sc_t in tl["scenes"]:
        sid = sc_t["scene"]
        sc = by_id.get(sid)
        if sid == "chapter" or sc is None or sc.get("type") == "chapter": prev = None; continue
        boxes, groups = scene_layout(sc, style)
        sig = {}
        for k in groups:
            box = boxes.get(k, boxes["main"])
            kind = box.get("card") or (sc.get("card") if k == "main" else None)
            if kind: sig[(kind, box_name(box))] = k
        if prev:
            for (kind, name) in sorted(set(sig) & set(prev[1])):
                R.add("提醒", "两场重样", where_of(sc_t), f"和上一场 {prev[0]} 一样：{kind} 卡、字都在 {name}：换区域（{'ML / BL' if name.startswith('T') else 'TL / TR'}），换形式（照片直接叠字、文档页、图表、出镜全屏），或者这一场不用卡")
        prev = (sid, sig)


def phone_px(size):
    return round(size * PHONE_SCALE)


def small_on_phone(it):
    """一个元素里会在手机上看不清的字 → [(字, 字号)]：纯字元素看 size，图表 / 卡里固定字号的小字按 PHONE_SUB 查"""
    out = []
    if it["type"] in PLAIN_TEXT:
        dflt = SIZE["quote"] if it.get("quote") and it["type"] == "t" else 52 if it.get("quote") else {"h": 88, "t": 44, "tag": 42, "big": 180, "stamp": 60, "stagger": 88}[it["type"]]
        size = it.get("size", dflt)
        if size < PHONE_MIN: out.append((MARK.sub("", it.get("text") or ""), size))
    elif it["type"] == "rank" and it.get("size", 44) < PHONE_MIN: out.append(("排名行", it["size"]))
    elif it["type"] == "compare" and it.get("size", 72) < PHONE_MIN: out.append(("对比", it["size"]))
    key, field, size = PHONE_SUB.get(it["type"], (None, None, None))
    if field and size < PHONE_MIN:
        for part in (it.get(key) or []) if key else [it]:
            if part.get(field): out.append((part[field], size))
    return out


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
            _, errors, warnings = parse_starts(st, [p["id"] for p in points])
            for level, rows in (("拦", errors), ("提醒", warnings)):
                for k, msg in rows: R.add(level, "起点表", f"starts.json {k}" if k else "starts.json", msg)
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
    pics, dupl = {}, {}
    pdir = f"{b['folder']}/图片素材" if b["folder"] else None
    for kind in ("S", "C", "D"):
        files, dups = raw_images(pdir, kind) if pdir else ({}, {})
        pics.update({c: f"{pdir}/{f}" for c, f in files.items()})
        dupl.update(dups)
    if dupl: R.add("拦", "原图重复", "图片素材/", duplicate_note(dupl))
    for (kind, code), sid in sorted(used.items(), key=lambda x: x[0]):
        path = {"S": f"{ROOT}/public/{spec['photos']}/{code}.jpg", "C": f"{ROOT}/public/{ep}/cards/{code}.jpg", "D": f"{ROOT}/public/{code}"}[kind]
        name = os.path.splitext(os.path.basename(code))[0] if kind == "D" else code
        if not os.path.exists(path): R.add("拦", "缺图", sid, f"{name} 还没入库（{os.path.relpath(path, ROOT)}）"); continue
        if kind == "S" and Image.open(path).info.get("comment") == b"placeholder":
            R.add("拦" if stage == "final" else "提醒", "占位图", sid, f"{name} 还是占位图"); continue
        raw = pics.get(name)
        if not raw: R.add("提醒", "原图", sid, f"图片素材/ 里没有 {name} 的原图：换机器重新入库会缺"); continue
        if source_changed(path, name, raw):
            tool = {"S": "photos", "C": "cards", "D": "docs"}[kind]
            R.add("拦", "没重新入库", sid, f"{name} 的原图换过（{os.path.basename(raw)}），入库的还是旧的：重跑 import_{tool}.py"); continue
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
    cards_on = bytearray(total)        # 这一帧屏上有实体卡（photocard / photorow）：不算字，但也不算呼吸段
    gold_scene, prev_shot, counts = {}, [], {"slam": 0, "solid": 0, "paper": 0, "gradient": 0, "stagger": 0}
    n_text, n_long = 0, 0              # 整期纯字元素（加短译）的条数、其中超过 TEXT_MAX 字的
    shown = []                         # 出过的纯字元素：(场景 id, 全片帧, 要点 id, 元素, 卡种, 组名, 场景)，画面字查重用
    where_of = lambda sc_t: f"{sc_t['scene']} {ts(sc_t['from'])}（{point_at(sc_t['from'])}）"
    for sc_t in tl["scenes"]:
        f0, dur, steps = sc_t["from"], sc_t["dur"], sc_t["steps"]
        sid = sc_t["scene"]
        if f0 < total: active[f0] = 1      # 换场景算变化；要点起点本身不算（那一条没出字、没收字，画面就没变）
        sc = by_id.get(sid)
        if sc is None: continue
        if sc.get("type") == "chapter": continue
        if sc.get("type") == "series":   # 栏目卡（和 engine.tsx SeriesCard 一样）：不到 3 条要点 → 1.5 秒滚序号、再 1.5 秒出 tagline；3 条及以上 → 跟第 2、3 条。场景里另写的字引擎照常渲，下面照常算
            for off in (45, 90) if len(steps) < 3 else steps[1:3]:
                if off < dur: active[min(total - 1, f0 + off)] = 1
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
        # 文档页：每一拍算一次变化；从滑入起整页算 1 条字、短译另算 1 条；查高亮在画面上够不够大、有没有被窗口裁掉
        doc = sc.get("doc") or {}
        beats = (doc.get("beats") or []) if any(it.get("name") == "doc" for it in customs) else []
        bt = [steps[min(bb.get("at") or 0, n - 1)] + (bb.get("delay") or 0) for bb in beats]   # 和 DocPage 一样，at 超出这场的要点数按最后一条算
        doc_t0 = bt[0] if bt and bt[0] < dur else None
        for t in bt:
            if t < dur: active[min(total - 1, f0 + t)] = 1
        if doc_t0 is not None:
            for k in range(f0 + doc_t0, min(total, f0 + dur)): text_on[k] += 1
            pages = doc.get("pages") or []
            for k, pg in enumerate(pages):
                if not pg.get("w") or not pg.get("h"): R.add("拦", "文档页尺寸", where(), f"doc.pages 第 {k + 1} 页的 w / h 还是 0：截好以后跑 import_docs.py，照它打印的尺寸填")
            ww = DOC_WIN[2] - DOC_WIN[0]
            for i, (bb, v) in enumerate(zip(beats, doc_views(doc))):
                if v is None or bt[i] >= dur: continue
                s, cx, cy, fb = v
                pw, ph = pages[bb["page"]]["w"] * s, pages[bb["page"]]["h"] * s
                ox, oy = DOC_WIN[0] + ww / 2 - cx * pw, DOC_WIN[1] + (DOC_WIN[3] - DOC_WIN[1]) / 2 - cy * ph
                for h in bb.get("hl") or []:
                    if h[3] * ph < DOC_READ_MIN:
                        R.add("拦", "文档字太小", where(bt[i]), f"第 {i + 1} 拍的高亮框在画面上只有约 {h[3] * ph:.0f} px 高（要 ≥ {DOC_READ_MIN}，中文字高约 50 px）：这一拍亮得太长，镜头只能缩着放——拆成两拍各亮半句，或者只亮关键那几个字")
                    if ox + h[0] * pw < DOC_WIN[0] - 2 or oy + h[1] * ph < DOC_WIN[1] - 2 or ox + (h[0] + h[2]) * pw > DOC_WIN[2] + 2 or oy + (h[1] + h[3]) * ph > DOC_WIN[3] + 2:
                        R.add("拦", "高亮被裁", where(bt[i]), f"第 {i + 1} 拍的高亮有一截在窗口外：删掉 focus（有高亮的拍自动对准整句），或者让 focus 把整句框进去")
                end = min(dur, bt[i + 1] if i + 1 < len(beats) else dur)
                if fb is None and end - bt[i] > DOC_WHOLE:
                    R.add("提醒", "整页太久", where(bt[i]), f"整页停了 {(end - bt[i]) / FPS:.1f} 秒，整页时正文看不清：整页只用来交代出处（2–3 秒），接着推到要读的那句")
                g = bb.get("gloss")
                if g:
                    n_text += 1
                    gw = sum(em(c, "sans") for c in MARK.sub("", g)) * GLOSS_SIZE + GLOSS_PAD
                    if gw > ww - 32: R.add("拦", "短译太长", where(bt[i]), f"第 {i + 1} 拍的短译约 {gw:.0f} px 宽，窗口只有 {ww} px：砍字")
                    elif text_len(g) > GLOSS_MAX: R.add("提醒", "短译太长", where(bt[i]), f"第 {i + 1} 拍的短译 {text_len(g)} 字：一行、≤ {GLOSS_MAX} 字，只译高亮那句的意思")
                    tg = max(bt[i] + (FLIP if i and beats[i - 1]["page"] != bb["page"] else 0) + WIPE, bt[i] + MOVE)
                    if end - tg < GLOSS_HOLD: R.add("提醒", "短译太短", where(bt[i]), f"第 {i + 1} 拍的短译只露 {max(0, end - tg) / FPS:.1f} 秒（要 ≥ {GLOSS_HOLD / FPS:.0f} 秒才读得完）：下一拍往后挪，或者把短译写到前一拍")
                    for q in range(f0 + tg, min(total, f0 + end)): text_on[q] += 1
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
                if dur > 0:   # 场景内真正露出来的那段：出现到收走（或场景结束）
                    to = min(tm[2], dur)
                    if to <= tm[1]:
                        cause, fix = (("就收了（until 早于 delay）", f"delay 从 at={it.get('at') or 0} 那条要点起算，多半挂错了要点——改 at / delay 挂到说它的那条要点上，或者 until 往后挪")
                                      if tm[2] <= tm[1] else ("场景就结束了（delay 超出场景时长）", "改 at / delay 挂到这一场里说它的那条要点上，或者挪到下一场"))
                        R.add(timing, "字不出", where(tm[0]), f"{item_name(it)}：场景内第 {tm[1]} 帧才出、第 {to:.0f} 帧{cause}，一帧都不出：{fix}")
                    elif stage == "final" and it.get("text") and to - tm[1] < TEXT_HOLD:
                        R.add("提醒", "停留太短", where(tm[1]), f"{item_name(it)}只露 {(to - tm[1]) / FPS:.1f} 秒（{to - tm[1]:.0f} 帧，至少要 {TEXT_HOLD} 帧才读得完）：delay 提早、until 往后挪，或者把这一场拉长")
                hgt, wid, over, lvl = measure(it, avail)
                for ln, w in over:
                    R.add(lvl, "会折行", where(tm[1]), f"「{ln[:16]}」约 {w} px，{'卡里' if kind else '这一栏'}只有 {avail} px 宽，会自动折行：拆成两句或砍字（别缩字号）")
                timed.append((tm, hgt, wid, it))
                if tm[1] < dur and it["type"] in PLAIN_TEXT: shown.append((sid, f0 + tm[1], point_at(f0 + tm[1]), it, kind, k, sc))
                for txt, size in small_on_phone(it):
                    R.add("提醒", "手机看不清", where(tm[1]), f"「{txt[:12]}」字号 {size}，手机上只有约 {phone_px(size)} px（下限 {PHONE_MIN} → {phone_px(PHONE_MIN)} px）：这行字要是信息就用 t / h 的默认字号，是装饰就删掉让口播说")
                if it.get("word") is not None:
                    if b.get("words") is None:
                        if stage == "final": R.add("拦", "挂词", where(tm[1]), f"「{MARK.sub('', it.get('text') or '')[:12]}」挂在词「{it['word']}」上，但没有粗剪的 words.json（{word_delays.words_file(b['folder'], spec, b['card']) if b['card'] else '—'}）")
                    else:
                        want, err = word_delays.resolve_item(it, b["words"], f0 + steps[it.get("at") or 0], f0 + (steps[(it.get("at") or 0) + 1] if (it.get("at") or 0) + 1 < n else dur))
                        if err: R.add("拦", "挂词", where(tm[1]), f"「{MARK.sub('', it.get('text') or '')[:12]}」{err}")
                        elif it.get("delay") != want: R.add("拦", "挂词", where(tm[1]), f"「{MARK.sub('', it.get('text') or '')[:12]}」挂在词「{it['word']}」上，delay 该是 {want}、现在是 {it.get('delay')}：跑 python scripts/word_delays.py {ep}")
                if it["type"] in PLAIN_TEXT:
                    n_text += 1
                    if text_len(it.get("text") or "") > TEXT_MAX:
                        n_long += 1
                        R.add("提醒", "字太多", where(tm[1]), f"「{MARK.sub('', it['text'])[:16]}」{text_len(it['text'])} 字：叠字每条 ≤ {TEXT_MAX} 字（数字不算），整句交给口播和字幕，能画成图的画成图")
                key, fields = LABELS.get(it["type"], (None, ()))
                for part in ((it.get(key) or []) if key else [it]):
                    for lab in (part.get(k) for k in fields):
                        if lab and text_len(lab) > TEXT_MAX:
                            R.add("提醒", "字太多", where(tm[1]), f"{it['type']} 里的「{MARK.sub('', lab)[:16]}」{text_len(lab)} 字：图里每个词 ≤ {TEXT_MAX} 字，解释交给口播")
                # 同屏数法：stack、graph 是图，整张算 1（graph 从第一个节点出来算起）；实体卡（photocard / photorow）是图，不算字
                if it["type"] == "graph":
                    spans = [(min((max(tm[1], steps[min(n - 1, s)] + d) for s, d in graph_node_beats(it)), default=tm[1]), tm[2])]
                else:
                    spans = [(tm[1], tm[2])] if it["type"] in TEXT_TYPES | {"stack"} else []
                for a, e in spans:
                    for q in range(f0 + int(a), min(total, f0 + min(dur, e))): text_on[q] += 1
                if it["type"] in ("photocard", "photorow"):
                    for q in range(f0 + int(tm[1]), min(total, f0 + min(dur, tm[2]))): cards_on[q] = 1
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
        for t in sorted({int(x) for *_, timed in states for tm, *_ in timed for x in tm if x < dur} | ({doc_t0} if doc_t0 is not None else set())):
            for k, box, kind, card_w, label, timed in states:
                occ = [(h, w) for (o, a, e), h, w, _ in timed if o <= t < e]
                if occ and any(a <= t < e for (o, a, e), *_ in timed):
                    rects_by_time.setdefault(t, []).append((k, group_rect(box, kind, card_w, label, occ)))
        # 出界、字幕区、抖音图标列、两组叠在一起、小圆压字、压到文档页
        seen, near = set(), {}   # near：没叠到要拦、但挨得太近的两组 → (挨得最近的那一刻, 净距)
        for t, rects in sorted(rects_by_time.items()):
            live = [(k, r) for k, r in rects]
            for k, r in live:
                if r[3] > SUBTITLE_Y + 4 and ("sub", k) not in seen:
                    seen.add(("sub", k)); R.add("拦", "进字幕区", where(t), f"{k} 那组字估算底边 y≈{r[3]:.0f}，过了字幕线 {SUBTITLE_Y}：收掉前面的字（until）、拆场景，或者往上挪")
                if r[2] > SAFE_RIGHT_X + 4 and ("right", k) not in seen:
                    seen.add(("right", k)); R.add("拦", "压图标列", where(t), f"{k} 那组字右边到 x≈{r[2]:.0f}，压到抖音右侧图标列（x > {SAFE_RIGHT_X}）")
                if r[1] < 0 and ("top", k) not in seen:
                    seen.add(("top", k)); R.add("拦", "出画", where(t), f"{k} 那组字顶到 y≈{r[1]:.0f}，出画了")
                if doc_t0 is not None and t >= doc_t0 and overlap(r, DOC_WIN) and ("doc", k) not in seen:
                    seen.add(("doc", k)); R.add("拦", "压文档页", where(t), f"{k} 那组字在文档页出来以后还在：文档页出来以后这一场不叠字——在文档页滑入前收掉（until），英文短译写进那一拍的 gloss，数字、结论挪到下一场")
                fm = frames_mode[min(total - 1, f0 + t)] if frames_mode else None
                if bubble and fm == "bubble" and overlap(r, bubble) and ("bub", k) not in seen:
                    seen.add(("bub", k)); R.add("拦", "小圆压字", where(t), f"出镜小圆（{bubble[0]:.0f}–{bubble[2]:.0f}, {bubble[1]:.0f}–{bubble[3]:.0f}）压到 {k} 那组字：换 arollSide 或给场景 arollPos")
                if fm == "half" and overlap(r, HALF) and ("half", k) not in seen:
                    seen.add(("half", k)); R.add("拦", "小圆压字", where(t), f"半屏出镜卡（x 60–700）压到 {k} 那组字：half 只配 right 母版，字放右边")
            for i in range(len(live)):
                for j in range(i + 1, len(live)):
                    pair, ra, rb = (live[i][0], live[j][0]), live[i][1], live[j][1]
                    if overlap(ra, rb):
                        if ("pair", *pair) not in seen:
                            seen.add(("pair", *pair))
                            R.add("拦", "字叠字", where(t), f"{pair[0]} 和 {pair[1]} 两组字叠在一起：前一组加 until 收掉，或者换个区域")
                    elif rect_gap(ra, rb) < min(NEAR, near.get(pair, (0, NEAR))[1]):
                        near[pair] = (t, rect_gap(ra, rb))
        for (ka, kb), (t, g) in near.items():   # 一对一场报一次；这一对别的时刻叠到要拦了就不再提醒
            if ("pair", ka, kb) not in seen:
                R.add("提醒", "贴太近", where(t), f"{ka} 和 {kb} 两组字{'叠了 %d px' % round(-g) if g <= -0.5 else '只隔 %d px' % round(g)}（框之间至少留 {NEAR} px）：挪开一点，前一组用 until 收掉，或者合进同一组")
        # 同屏超 2
        on = [text_on[q] for q in range(f0, min(total, f0 + dur))]
        peak = max(on, default=0)
        if peak > SCREEN_MAX: R.add("提醒", f"同屏超{SCREEN_MAX}", where(on.index(peak)), f"同屏最多 {peak} 条字（上限 {SCREEN_MAX}）：讲述性的字删掉让口播说、前面的字用 until 收掉，或者拆成两场；能画成图的画成图")
        numfx = sorted({it["type"] for it in sc.get("items") or [] if it["type"] in ("odometer", "flap", "slam")})
        if len(numfx) >= 2: R.add("提醒", "数值动效", where(), f"一场里同时用了 {'、'.join(numfx)}：数值动效一场一种")
        # 小圆放右下（这场出镜是小圆时）
        if bubble and "bubble" in frames_mode[f0:f0 + dur]:
            cx, cy = (bubble[0] + bubble[2]) / 2, (bubble[1] + bubble[3]) / 2
            if cx > 1500 and cy > 600: R.add("拦", "小圆位置", where(), f"出镜小圆中心在右下（{cx:.0f}, {cy:.0f}）：抖音的点赞列和「全屏观看」按钮压在那里，改右上或左下")
        # 文档页窗口占满左边和中间：出镜只能是右上的小圆
        if doc_t0 is not None and frames_mode:
            modes = set(frames_mode[f0 + doc_t0:f0 + dur])
            if bubble and "bubble" in modes and overlap(bubble, DOC_WIN):
                R.add("拦", "小圆压文档页", where(doc_t0), f"出镜小圆（{bubble[0]:.0f}–{bubble[2]:.0f}, {bubble[1]:.0f}–{bubble[3]:.0f}）压到文档页窗口：这一场写 \"arollSide\": \"right\"（右上 x 1640–1900），不放大小圆")
            if "half" in modes:
                R.add("拦", "小圆压文档页", where(doc_t0), "文档页出来时出镜是半屏卡，会盖住左半页：这几拍的出镜 cue 改 bubble")
        # 连续三场同图同推拉
        shot = (sc.get("photo"), sc.get("move", "in"))
        prev_shot = (prev_shot + [shot])[-3:]
        if len(prev_shot) == 3 and len(set(prev_shot)) == 1: R.add("提醒", "同图同推拉", where(), f"连续三场都是 {shot[0]}、{shot[1]}：换 move 或 origin")

    # ---- 一个场景两处金色大字；一期里的次数上限 ----
    for sid, its in gold_scene.items():
        if len(its) >= 2: R.add("提醒", "金色大字", sid, f"一场里 {len(its)} 处金色大字（强调色只给一处）")
    for kind, cap in (("slam", 2), ("solid", 2), ("paper", 1), ("gradient", 1), ("stagger", 2)):
        if counts[kind] > cap: R.add("提醒", "次数", ep, f"{kind} 用了 {counts[kind]} 次，一期最多 {cap} 次")
    minutes = total / FPS / 60
    if n_text > PER_MIN * minutes:
        R.add("提醒", "叠字总量", ep, f"整期叠字 {n_text} 条（其中超过 {TEXT_MAX} 字的 {n_long} 条），{minutes:.1f} 分钟最多 {math.floor(PER_MIN * minutes)} 条（每分钟 {PER_MIN} 条）：讲述性的删，整句交给口播和字幕，能画成图的画成图")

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
            ok = text_on[f] == 0 and not cards_on[f] and (frames_mode is None or frames_mode[f] in ("bubble", "full", "half"))
            run = run + 1 if ok else 0
            best = max(best, run)
        if best < BREATH: R.add("提醒", "呼吸段", f"第 {ch.get('chapter', i + 1)} 章", f"没有 3 秒以上没字的呼吸段（最长 {best / FPS:.1f} 秒）：挑一处讲述性的要点不上字，留给出镜和底图")

    # ---- 画面字和字幕重复；相邻两场同卡同区域 ----
    check_dup_text(R, b, shown)
    check_same_card(R, tl, by_id, style, where_of)

    # ---- custom.tsx：匀速运动（12 原则：动的东西要有缓动）；字的慢速缩放 / 旋转；手机上看不清的小字 ----
    for no, line in enumerate(b["custom"].splitlines(), 1):
        if "interpolate(" in line and "easing" not in line and re.search(r"translate|scale\(|rotate|width|height|left|top", line):
            R.add("提醒", "匀速运动", f"src/{ep}/custom.tsx:{no}", "位移 / 缩放 / 宽高是匀速插值：加 easing（easeOut 进场、easeIn 出场、easeInOut 移动，见 src/photo/motion.ts）")
        m = re.search(r"(?:const\s+(\w+)\s*=\s*)?interpolate\(\s*\w+\s*,\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]", line)
        if m and float(m.group(3)) - float(m.group(2)) >= SLOW_MOVE:
            # 插值直接写在 scale() / rotate() 里，或者先存成变量再用在 scale() / rotate() 里
            used = re.search(r"scale\(|rotate\(", line) or (m.group(1) and re.search(r"(?:scale|rotate)\([^)]*\b" + re.escape(m.group(1)) + r"\b", b["custom"]))
            if used: R.add("提醒", "慢速缩放", f"src/{ep}/custom.tsx:{no}", f"缩放 / 旋转拖了 {float(m.group(3)) - float(m.group(2)):.0f} 帧：字停稳以后别慢慢缩放、旋转（渲成视频隔几帧跳一个像素，看着像在闪），要动只做很慢的水平漂移")
        small = sorted({int(next(x for x in sz if x)) for sz in re.findall(r"size=\{(\d+)\}|fontSize:\s*(\d+)|fontSize=\"(\d+)\"", line)} - set(range(PHONE_MIN, 10000)))
        if small:
            R.add("提醒", "手机看不清", f"src/{ep}/custom.tsx:{no}", f"字号 {' / '.join(map(str, small))}，手机上只有约 {' / '.join(str(phone_px(s)) for s in small)} px（下限 {PHONE_MIN} → {phone_px(PHONE_MIN)} px）：图表标注要么放大到 {PHONE_MIN} 以上，要么只留口播说得到的那几个")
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
