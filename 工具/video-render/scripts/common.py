"""各脚本共用：路径、期号 → 合成 id、选题文件夹、Remotion 用的空闲端口、原子写、图片编号、占位图、渲染输入、要点起点表校验。在 工具/video-render 下跑的脚本都 import 它。"""
import glob, json, math, os, re, socket

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 工具/video-render
WORKSPACE = os.path.dirname(os.path.dirname(ROOT))                  # 工作区根目录（AGENTS.md 所在）
FPS = 30


def comp_of(ep):
    """期号 → 合成 id 前缀：ep7 → Ep7，ai01 → Ai01"""
    if ep.lower().startswith("ep"): return "Ep" + ep[2:].upper()
    if ep.lower().startswith("ai"): return "Ai" + ep[2:]
    return ep


def free_port():
    """给 Remotion 的本地服务要一个空闲端口。它默认只在 3000–3100 里找；Windows 开了 Hyper-V / WSL 时这一段常被系统整段保留，
    渲染就报 No available ports found。并行的几个进程各要各的。"""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_text(path, text, newline="\n"):
    """原子写：先写同目录的 .tmp 再 os.replace。中途 Ctrl+C、崩溃不会留下写了一半的文件，旧文件原样还在"""
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    os.replace(tmp, path)


def write_json(path, obj, indent=2):
    """原子写 JSON（中文不转义）"""
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=indent) + "\n")


def package_dir(ep, spec=None):
    """本期的选题文件夹（进行中/ 或 已完成/ 下）。photo.json 写了 folder 就按它找（发布后挪进 已完成/ 也认）；
    没写时按命名习惯找：ep12 → 12-100-…，ai07 → AI时事07-…。找不到返回 None。"""
    spec = spec if spec is not None else json.load(open(f"{ROOT}/src/{ep}/photo.json", encoding="utf-8"))
    name = spec.get("folder")
    if name:
        for top in ("进行中", "已完成"):
            p = os.path.join(WORKSPACE, top, name)
            if os.path.isdir(p): return p
        return None
    n = re.sub(r"\D", "", ep)
    pat = f"{int(n)}-100-*" if ep.lower().startswith("ep") else f"AI时事{n.zfill(2)}-*"
    for top in ("进行中", "已完成"):
        hit = sorted(p for p in glob.glob(os.path.join(WORKSPACE, top, pat)) if os.path.isdir(p))
        if hit: return hit[0]
    return None


def package_file(folder, suffix):
    """选题文件夹里的 *-讲稿卡.md / *-发布清单.md；没有返回 None"""
    hit = sorted(glob.glob(os.path.join(folder, f"*-{suffix}.md")))
    return hit[0] if hit else None


def is_placeholder(path):
    """placeholder_photos.py 出的占位图：JPEG 注释写的是 placeholder"""
    from PIL import Image
    with Image.open(path) as im:
        return im.info.get("comment") == b"placeholder"


def still_missing(want, imported, folder):
    """入库完对清单 → (还缺的编号, 其中库里只有占位图的)，按清单顺序。
    这次没入、folder 里也没有 <编号>.jpg 的算缺；folder 里只有占位图的也算缺"""
    have = lambda c: os.path.exists(f"{folder}/{c}.jpg")
    gaps = [c for c in want if c not in imported and (not have(c) or is_placeholder(f"{folder}/{c}.jpg"))]
    return gaps, [c for c in gaps if have(c)]


# ---------- 图片素材/ 里的原图：文件名里带编号就认（"S03 封口机特写.png"、"s20b.jpg"、"C07.jpg"、"D01 论文首页.png"） ----------
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")
# 编号后面紧跟字母或数字的不认（"S06new.jpg" 不会被当成 S06N）；S 编号可以带一个字母（S20A）；C 编号前面是 # 的是颜色值（#C8A16B）
CODE_RE = {"S": re.compile(r"(?<![A-Za-z0-9])S(\d{1,2})([A-Za-z])?(?![0-9A-Za-z])", re.I),
           "C": re.compile(r"(?<![A-Za-z0-9#])C(\d{1,2})(?![0-9A-Za-z])", re.I),
           "D": re.compile(r"(?<![A-Za-z0-9])D(\d{1,2})(?![0-9A-Za-z])", re.I)}


def code_of(name, kind):
    """文件名或一段字 → 统一写法的编号（S06、S20A、C07、D01），没有返回 None"""
    m = CODE_RE[kind].search(name)
    if not m: return None
    return f"{kind}{int(m.group(1)):02d}" + ((m.group(2) or "").upper() if kind == "S" else "")


def raw_images(folder, kind):
    """图片素材/ → ({编号: 文件名}, {编号: [文件名…]})：后一个是同一个编号有两个以上文件的（换图时旧的没删），
    入库和检查都要先停下来，不然用的是哪一张说不准"""
    found = {}
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        c = code_of(f, kind) if f.lower().endswith(IMG_EXT) else None
        if c: found.setdefault(c, []).append(f)
    return {c: fs[0] for c, fs in found.items()}, {c: fs for c, fs in found.items() if len(fs) > 1}


def duplicate_note(dups):
    """{编号: [文件名…]} → 一句修法"""
    return "；".join(f"{c} 有 {'、'.join(fs)}" for c, fs in dups.items()) + "：一个编号只留一个文件（换图就把旧的删掉，git 里有历史）"


def note_sources(out, imported, src):
    """入库时记下每张原图的文件名、大小、修改时间 → <out>/来源.json；check_ep.py 靠它发现「原图换了、还没重新入库」"""
    path = f"{out}/来源.json"
    rec = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    for c, f in imported.items():
        st = os.stat(os.path.join(src, f))
        rec[c] = {"from": f, "size": st.st_size, "mtime": int(st.st_mtime)}
    write_json(path, rec, indent=1)


def source_changed(imported, code, raw):
    """图片素材/ 里的原图和入库时不一样（换过图、还没重新入库）→ True。imported 是入库后的那个文件。
    比入库时记在 来源.json 里的文件名、大小、修改时间；没记过的（有 来源.json 之前入的库）比修改时间：原图比入库的新就算换过"""
    path = f"{os.path.dirname(imported)}/来源.json"
    r = (json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}).get(code)
    st = os.stat(raw)
    if not r: return st.st_mtime > os.path.getmtime(imported)
    return (r["from"], r["size"], r["mtime"]) != (os.path.basename(raw), st.st_size, int(st.st_mtime))


# ---------- 渲染一期要读的文件：全片或图片序列比它们旧，就得重渲 ----------
def render_inputs(ep):
    """photo.json、时间轴、custom.tsx、脸轨、模版参数、引擎代码、字体、Remotion 版本、remotion.config.ts、入库的图和音效"""
    src = f"{ROOT}/src"
    paths = [f"{src}/{ep}/{n}" for n in ("photo.json", "timeline.json", "custom.tsx", "aroll-face.json")]
    paths += [f"{src}/sfx-manifest.json", f"{ROOT}/remotion.config.ts", f"{ROOT}/package-lock.json"] + glob.glob(f"{ROOT}/assets/fonts/*")
    paths += glob.glob(f"{src}/*.ts*") + glob.glob(f"{src}/photo/*.ts*") + glob.glob(f"{src}/{ep}/tpl/*.json")
    for top in (f"{ROOT}/public/{ep}", f"{ROOT}/public/sfx"):
        paths += [os.path.join(d, f) for d, _, fs in os.walk(top) for f in fs]
    return [p for p in paths if os.path.exists(p)]


def newer_inputs(ep, t):
    """比时间 t（mtime）新的渲染输入"""
    return [p for p in render_inputs(ep) if os.path.getmtime(p) > t]


# ---------- 要点起点表 src/<期号>/starts.json：make_timeline.py 写时间轴前、check_ep.py 录后检查用同一套规则 ----------
START_TIME = re.compile(r"\d+(\.\d+)?|\d{1,3}:\d{1,2}(\.\d+)?|\d+:\d{1,2}:\d{1,2}(\.\d+)?")


def start_seconds(v):
    """起点表里的一个时间 → 秒。认秒数、mm:ss.s、h:mm:ss.s（冒号后的分、秒小于 60），别的写法返回 None"""
    if isinstance(v, bool): return None
    if isinstance(v, (int, float)): return float(v) if math.isfinite(v) else None
    s = str(v).strip()
    if not START_TIME.fullmatch(s): return None
    parts = [float(x) for x in s.split(":")]
    if any(x >= 60 for x in parts[1:]): return None
    t = 0.0
    for x in parts: t = t * 60 + x
    return t


def parse_starts(st, ids):
    """起点表 {要点 id: 时间, "end": 时间} + 讲稿卡的要点 id（按卡上顺序，含章节卡 N.0）→ ({id: 秒，含 end}, 拦, 提醒)。
    拦、提醒都是 [(要点 id，整张表的问题是 None, 说明)]。
    拦：有 id 没填、有讲稿卡没有的 id、时间格式不对、按讲稿卡顺序往回走、不在 0 到 end 之间。
    提醒：相邻两条只差不到 0.5 秒（没讲的要点要填得和下一条完全一样）。"""
    errors, warnings, sec = [], [], {}
    miss = [i for i in ids if st.get(i) in (None, "")]
    extra = [k for k in st if k not in ids and k != "end"]
    if miss: errors.append((None, "没填：" + "、".join(miss)))
    if extra: errors.append((None, "讲稿卡里没有：" + "、".join(extra)))
    for k, v in st.items():
        if v in (None, ""): continue
        s = start_seconds(v)
        if s is None: errors.append((k, f"时间「{v}」格式不对：写秒数或 mm:ss.s")); continue
        sec[k] = s
    end = sec.get("end")
    seq = [(i, sec[i]) for i in ids if i in sec]
    for (i, a), (j, c) in zip(seq, seq[1:]):
        if c < a: errors.append((j, f"{j}（{c:.1f} 秒）比上一条 {i}（{a:.1f} 秒）早：时间往回走了"))
        elif 0 < c - a < 0.5: warnings.append((j, f"{i} 和 {j} 只差 {c - a:.2f} 秒：没讲的要点要填得和下一条完全一样，不然那一场会闪一下"))
    for i, s in seq:
        if s < 0 or (end is not None and s > end): errors.append((i, f"{s:.1f} 秒不在 0 到 end（{end}）之间"))
    return sec, errors, warnings
