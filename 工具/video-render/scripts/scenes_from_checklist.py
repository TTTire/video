"""从发布清单的「画面与素材清单」生成渲染工程需要的文件。
用法：python scripts/scenes_from_checklist.py <发布清单.md> <讲稿卡.md> <期号如 ep9> [--force]

读取 `## 画面与素材清单` 下的分场景表格（列：# | 场景 id | 起始要点 | 这段在讲什么 | 图 | 叠字 | 环境声），输出：
- src/<epN>/scenemap.json      {起始要点 id: 场景 id}，按讲稿卡顺序
- src/<epN>/scene-names.json   {场景 id: 中文名}（给拼图用）
- src/<epN>/photo.json         场景骨架（已存在时不覆盖，加 --force 才重写）：照片、叠字按顺序挂到场景内的要点上，之后手工调
  叠字列「」外面的方括号是展示形式名：[document#N] → 文档页（页取「文档页截图」表里对应事实核对 N 的 D，场景写 arollSide right）；别的引擎还没有，报警告、不出字。
  有展示形式的一格只认「」里的字，「」外面的高亮说明、短译是写给填 photo.json 的人看的
并打印需要出的图和每个场景的要点范围。要点 id = 章.序（开头 0.1 起，第 N 章 N.1 起，章节卡 N.0），解析规则见 card.py。
格式说明：工具/video-broll-maker/references/checklist-format.md
"""
import json, os, re, sys

from card import parse_card, plain
from common import duplicate_note, raw_images, write_json, write_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGGER = 90   # 叠字比要点多时，多出来的挂在最后一条要点上，每条再晚 3 秒


def section(txt, title):
    i = txt.find(f"## {title}")
    if i < 0: sys.exit(f"发布清单里没有「## {title}」")
    rest = txt[i + 3:]
    j = re.search(r"\n## ", rest)
    return rest[:j.start()] if j else rest


def table_rows(sec):
    rows = []
    for l in sec.splitlines():
        if not l.strip().startswith("|"): continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if not cells or cells[0] in ("#", "", "编号") or set(cells[0]) <= set("-: "): continue
        rows.append(cells)
    return rows


# 出图清单的「文字放哪侧」→ 画面区域名（见 photo-json.md「画面区域」）。
# 推荐直接写区域名 TL/TC/TR/ML/MC/MR/BL/BC/BR/TW/MW/BW；老写法（"左侧" "上 1/3" "右 40%"）也能认。
REGION_RE = re.compile(r"\b([TMB][LCRW])\b", re.I)
def region_of(txt):
    m = REGION_RE.search(txt or "")
    if m: return m.group(1).upper()
    t = (txt or "").replace(" ", "")
    if not t or t in ("—", "-"): return None
    if "中" in t and ("居" in t or "中间" in t): return "MC"
    col = "L" if "左" in t else "R" if "右" in t else "W"
    row = "T" if ("上" in t or "顶" in t) else "B" if ("下" in t or "底" in t) else "T" if col != "W" else "T"
    return row + col
# 文字区域 → 压暗方向（kit.tsx 的 Grad）：左、右两列压那一侧；居中列和整行按行压上 / 下，中间一行整张压暗（同 center 母版）
REGION_GRAD = {r + c: {"L": "left", "R": "right"}.get(c) or {"T": "top", "M": "all", "B": "bottom"}[r] for r in "TMB" for c in "LCRW"}


def photo_regions(sec):
    """读「### 出图清单」表（编号 | 画面 | 文字放哪侧 | 用在）→ {S01: 'TL', ...}"""
    i = sec.find("### 出图清单")
    if i < 0: return {}
    out = {}
    for r in table_rows(sec[i:]):
        if len(r) < 3: continue
        m = re.match(r"S(\d{1,2})([A-Za-z]?)", r[0].strip("`* "))
        if not m: continue
        code = f"S{int(m.group(1)):02d}{m.group(2).upper()}"
        reg = region_of(r[2])
        if reg: out[code] = reg
    return out


# 叠字列「」外面的方括号 = 展示形式名（[document#3]）；字里的 [[青]] 是颜色标记，markdown 链接 [..](..) 也不算
FORM_RE = re.compile(r"(?<!\[)\[([^\[\]]+)\](?![\]\(])")


def doc_rows(sec):
    """读「### 文档页截图」表（编号 | 截的是什么 | 高亮哪一句 | 对应事实核对 | 用在）→ [(D01, {事实核对条目号})]，按表里的顺序"""
    i = sec.find("### 文档页截图")
    if i < 0: return []
    sub = sec[i + 4:]
    j = re.search(r"\n### ", sub)
    out = []
    for r in table_rows(sub[:j.start()] if j else sub):
        m = re.fullmatch(r"D(\d{1,2})", r[0].strip("`* "), re.I)
        if m and len(r) >= 4: out.append((f"D{int(m.group(1)):02d}", {int(x) for x in re.findall(r"\d+", r[3])}))
    return out


def doc_images(pkg):
    """选题文件夹 图片素材/ 里的文档页截图 → {D01: 路径}（和 import_docs.py 同一套认法）；同一个编号有几张时报出来，取排在前面的"""
    d = os.path.join(pkg, "图片素材")
    files, dups = raw_images(d, "D")
    if dups: print("⚠ " + duplicate_note(dups))
    return {c: os.path.join(d, f) for c, f in files.items()}


def doc_spec(sid, forms, rows, pics, ep):
    """场景叠字列的方括号形式 → 文档页骨架 {"pages": [...], "beats": []}；一页都没有返回 None。
    [document#N] 的页 = 「文档页截图」表里对应事实核对写了 N 的 D（一格写几个，按写的顺序接上）；
    src / w / h 同 import_docs.py：<期号>/docs/D01.png，原图像素（原尺寸入库）。beats 填 photo.json 时手填"""
    codes = []
    for form in forms:
        form = form.strip()
        m = re.fullmatch(r"document\s*#\s*(\d+)", form, re.I)
        if not m:
            print(f"⚠ 场景 {sid}：[{form}] 要写事实核对条目号，如 [document#3]" if form.lower().startswith("document")
                  else f"⚠ 引擎还没有 [{form}]：场景 {sid} 先用卡片")
            continue
        hit = [c for c, facts in rows if int(m.group(1)) in facts]
        if not hit: print(f"⚠ 场景 {sid}：[{form}] 在「文档页截图」表里没有对应的 D（没有哪一行的「对应事实核对」写了 {int(m.group(1))}）")
        codes += [c for c in hit if c not in codes]
    if not codes: return None
    from PIL import Image   # 只有文档页场景要量图
    pages = []
    for c in codes:
        w = h = 0
        if c in pics:
            with Image.open(pics[c]) as im: w, h = im.size
        else: print(f"⚠ 场景 {sid}：图片素材/ 里没有 {c}，w / h 先写 0（截好后跑 import_docs.py，按它打印的尺寸填）")
        pages.append({"src": f"{ep}/docs/{c}.png", "w": w, "h": h})
    return {"pages": pages, "beats": []}


def scene_marks(txt, points):
    """发布清单全文 + 讲稿卡要点 → ([(讲稿卡下标, 分场景表的一行)], {S 编号: 文字区域})。表有错就 sys.exit 说明哪一行错了"""
    sec = section(txt, "画面与素材清单")
    regions = photo_regions(sec)   # 每张图的文字区域
    # 只读「### 分场景」这一张表（后面还有出图清单表）
    i = sec.find("### 分场景")
    if i >= 0:
        sec = sec[i + 6:]
        j = re.search("\n### ", sec)
        sec = sec[:j.start()] if j else sec
    rows = table_rows(sec)
    if not rows: sys.exit("没找到分场景表格")
    order = {p["id"]: n for n, p in enumerate(points)}

    # 先过一遍起始要点：讲稿卡里有、按讲稿卡顺序、章节卡那行用 chapter
    marks = []   # [(讲稿卡下标, 表格行)]
    for r in rows:
        r += [""] * (7 - len(r))
        no, sid, start = r[0], r[1].strip("`"), r[2].strip("` ")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", sid): sys.exit(f"第 {no} 行场景 id「{sid}」要用小写英文（如 shop、tenmin）")
        if start not in order: sys.exit(f"第 {no} 行起始要点「{start}」讲稿卡里没有（写 章.序：开头 0.1 起，第 N 章 N.1 起，章节卡 N.0）")
        k = order[start]
        if marks and k <= marks[-1][0]: sys.exit(f"第 {no} 行起始要点 {start} 要排在上一行的 {points[marks[-1][0]]['id']} 后面")
        is_ch = points[k]["n"] == 0
        if is_ch != (sid == "chapter"): sys.exit(f"第 {no} 行：{start} " + ("是章节卡，场景 id 应为 chapter" if is_ch else "不是章节卡，不能用 chapter"))
        marks.append((k, r))
    if points[marks[0][0]]["id"] != "0.1": sys.exit("分场景表第一行的起始要点必须是 0.1")
    used = {points[k]["id"] for k, _ in marks}
    missing = [p["id"] for p in points if p["n"] == 0 and p["id"] not in used]
    if missing: sys.exit("这些章节卡在分场景表里没有 chapter 行：" + "、".join(missing))
    for n, (k, _) in enumerate(marks):
        if points[k]["n"] == 0 and (n + 1 == len(marks) or marks[n + 1][0] != k + 1):
            sys.exit(f"章节卡 {points[k]['id']} 的下一行要从 {points[k]['chapter']}.1 开始（章节卡只占自己那 2 秒）")
    return marks, regions


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    md, card, ep = args[:3]
    force = "--force" in sys.argv
    txt = open(md, encoding="utf-8").read()
    points = parse_card(card)
    marks, regions = scene_marks(txt, points)
    folder = os.path.basename(os.path.dirname(os.path.abspath(md)))   # 选题文件夹名：check_ep / deliver 按它找讲稿卡和发布清单

    doc_table, pics = doc_rows(section(txt, "画面与素材清单")), doc_images(os.path.dirname(os.path.abspath(md)))
    scenemap, names, scenes, photos = {}, {}, [], []
    for n, (k, r) in enumerate(marks):
        no, sid, start, what, pic, overlay, amb = r[:7]
        sid = sid.strip("`")
        scenemap[points[k]["id"]] = sid
        if sid == "chapter": continue
        if sid in names: sys.exit(f"场景 id「{sid}」重复，每个场景要唯一")
        span = (marks[n + 1][0] if n + 1 < len(marks) else len(points)) - k   # 场景内有几条要点
        names[sid] = re.sub(r"[，。、\s]+", "-", what).strip("-")[:18]
        codes = re.findall(r"S\d{1,2}[A-Za-z]?", pic)
        codes = [f"S{int(re.sub(r'\D', '', c)):02d}{c[-1].upper() if c[-1].isalpha() else ''}" for c in codes]
        photos += [c for c in codes if c not in photos]
        # 「」外面的方括号是展示形式名，不当字。有展示形式的一格只认「」里的字（外面写的高亮说明、短译是给填 photo.json 的人看的）；
        # 一格里既没有展示形式、也没有「」时，整格当一条字
        forms = FORM_RE.findall(re.sub(r"「[^」]*」", "", overlay))
        no_text = forms or not overlay or overlay in ("-", "无") or overlay.startswith("—") or re.match(r"^(无|-)\s*[（(]", overlay)   # 「—（讲述性，不上字）」这类写法 = 这场不上字
        texts = re.findall(r"「([^」]+)」", overlay) or ([] if no_text else [overlay])
        # 第 i 条叠字挂到场景内第 i 条要点（at 是场景内第几条要点，0 起）
        items = [{"type": "h", "text": t, "at": min(i, span - 1), **({"delay": (i - span + 1) * STAGGER} if i >= span else {})} for i, t in enumerate(texts)]
        doc = doc_spec(sid, forms, doc_table, pics, ep) if forms else None
        # 文档页窗口占满左边和中间，出镜小圆只能在右上
        sc = {"id": sid, "name": names[sid], "photo": codes[0] if codes else "S00", "move": "in", **({"doc": doc, "arollSide": "right"} if doc else {}), "items": items}
        # 文字框和压暗：按出图清单里这张图的「文字放哪侧」写区域名和同一侧的 grad；没写就都不给，走本期 style.layout 的母版
        reg = regions.get(sc["photo"])
        if reg: sc.update(box=reg, grad=REGION_GRAD[reg])
        # 对白：叠字自带引号或冒号前有人名的，标成 quote
        for it in sc["items"]:
            if re.match(r'^[“"「].+[”"」]$', it["text"]) or re.match(r"^[^：:]{1,4}[：:]", it["text"]): it["quote"] = True
        if doc: items.insert(0, {"type": "custom", "name": "doc"})   # 文档页铺满画面、在字下面（docpage.tsx 的 DocPage）
        if doc and texts: print(f"⚠ 场景 {sid} 是文档页：「{'」「'.join(texts)}」只能出在文档页滑入之前（填 beats 后用 until 收掉）；文档页出来以后不叠字，英文短译写进那一拍的 gloss")
        # 第二张图：从第 2 条要点换；场景只有一条要点时，讲到 6 秒换
        if len(codes) > 1: sc["swap"] = {"at": 1, "photo": codes[1]} if span > 1 else {"at": 0, "delay": 180, "photo": codes[1]}
        if amb and amb not in ("—", "-", "无"): sc["ambience"] = amb
        scenes.append(sc)

    out = f"{ROOT}/src/{ep}"
    os.makedirs(out, exist_ok=True)
    write_text(f"{out}/scenemap.json", json.dumps(scenemap, ensure_ascii=False))
    # 全局风格里的 <!-- STYLE_DNA ... --> → photo.json 的 style（每期视觉方案，见 video-broll-maker SKILL）
    style = None
    m = re.search(r"<!--\s*STYLE_DNA\s+(.*?)-->", txt, re.S)
    if m:
        kv = dict(re.findall(r"(\w+)=(\S+)", m.group(1)))
        style, theme, fixed = {}, {}, []
        for k, v in kv.items():
            if k in ("gold", "coral", "teal", "bg", "white", "dim"): theme[k] = v
            elif k in ("letterbox", "grain"): style[k] = v.lower() in ("1", "true", "yes")
            elif k == "tintOpacity": style[k] = float(v)
            elif k in ("layout", "tint", "enter"): style[k] = v
            # 镜头层（默认关，见 photo-json.md「镜头层」）：lens=强度（0 关）、lensLight=光从哪边来
            elif k == "lens":
                if float(v) > 0: style[k] = float(v)
            elif k == "lensLight":
                if v in ("left", "right", "top", "bottom"): style[k] = v
                else: print(f"⚠ STYLE_DNA 的 lensLight={v} 不认识（写 left / right / top / bottom），跳过")
            elif k in ("badge", "scale", "textEnter", "cardSkin", "sfx", "font"): fixed.append(k)
            else: print(f"⚠ STYLE_DNA 里的 {k} 不认识，跳过")
        if theme: style["theme"] = theme
        if fixed: print(f"STYLE_DNA 里的 {' '.join(fixed)} 不用再写：不打角标、v2 字号、文字渐显、电影玻璃卡、精简音效、得意黑标题现在都是固定的")
    pj = f"{out}/photo.json"
    # photo.json 里已经手工写了更好的场景名时，scene-names 以它为准
    if os.path.exists(pj) and not force:
        for sc in json.load(open(pj, encoding="utf-8")).get("scenes", []):
            if sc.get("id") in names and sc.get("name"): names[sc["id"]] = sc["name"]
    write_text(f"{out}/scene-names.json", json.dumps(names, ensure_ascii=False, indent=1))
    # 栏目：ai01 → AI经济学（不显示期号）；ep7 → 100 个经济学原理（显示期号）；发布清单里 <!-- SERIES xxx --> 可覆盖栏目名
    is_ai = ep.startswith("ai")
    badge = "" if is_ai else re.sub(r"\D", "", ep).zfill(2)
    ms = re.search(r"<!--\s*SERIES\s+(.+?)\s*-->", txt)
    series_name = ms.group(1).strip() if ms else ("AI经济学" if is_ai else "100 个经济学原理")
    if force or not os.path.exists(pj):
        spec = {"ep": ep, "folder": folder, "badge": badge, "series": series_name, "photos": f"{ep}/photos", "chapterPhoto": photos[-1] if photos else "S01", "scenes": scenes}
        if style: spec["style"] = style
        write_json(pj, spec)
        print(f"写入 {pj}（骨架，接下来手工调）")
    else:
        spec = json.load(open(pj, encoding="utf-8"))
        changed = []
        if style and spec.get("style") != style: spec["style"] = style; changed.append("style（来自 STYLE_DNA）")
        if spec.get("folder") != folder: spec["folder"] = folder; changed.append(f"folder = {folder}")
        if changed:
            write_json(pj, spec)
            print(f"{pj} 已存在，只更新了 " + "、".join(changed))
        else: print(f"{pj} 已存在，未覆盖（--force 重写）")
    if style: print("本期视觉方案 style:", json.dumps(style, ensure_ascii=False))
    print(f"栏目：{series_name}" + (f"　期号 {badge}" if badge else ""))
    if is_ai and any(sc.get("id") == "series" for sc in scenes): print("⚠ AI经济学期不放栏目卡（type: series），开场用普通 title 场景")
    print(f"scenemap: {len(scenemap)} 个场景 → {out}/scenemap.json")
    print(f"需要的图 {len(photos)} 张：{' '.join(photos)}")
    if regions: print("文字区域（来自出图清单）：" + " ".join(f"{k}={v}" for k, v in regions.items()))
    miss = [c for c in photos if c not in regions]
    if miss: print("⚠ 出图清单里没写文字区域的图：" + " ".join(miss) + "（这些场景走母版）")
    docs = [sc for sc in scenes if sc.get("doc")]
    if docs:
        print("文档页：" + "、".join(f"{sc['id']}（{' '.join(os.path.splitext(os.path.basename(p['src']))[0] for p in sc['doc']['pages'])}）" for sc in docs)
              + "，beats（滑入、高亮、聚焦、翻页）填 photo.json 时手填，见 document-highlight.md")
        cu = f"{out}/custom.tsx"
        if not (os.path.exists(cu) and "DocPage" in open(cu, encoding="utf-8").read()):
            print(f"⚠ src/{ep}/custom.tsx 还没注册文档页：import {{DocPage}} from '../photo/docpage'，CustomMap 里加 doc: DocPage")
    # 顺手列出每个场景从哪条要点讲到哪条，方便核对
    for n, (k, _) in enumerate(marks):
        end = marks[n + 1][0] if n + 1 < len(marks) else len(points)
        span = points[k]["id"] if end - k == 1 else f"{points[k]['id']}–{points[end - 1]['id']}"
        print(f"  {scenemap[points[k]['id']]:10s} {span:9s} {plain(points[k]['text'])[:28]}")


if __name__ == "__main__":
    main()
