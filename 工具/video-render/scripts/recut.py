"""用户看粗剪改了剪点之后，下游一键重跑：重剪粗剪 → 起点表、photo.json 里字的出现时间、中英字幕按剪辑映射挪 → 时间轴 → 出镜代理 → 检查。
用法（在 工具/video-render 下）：
  先按用户说的改剪切清单（时间是粗剪上的）：cd ../aroll-prep && python scripts/edit_cuts.py <粗剪旁的 剪辑映射.json> 看 / 删 / 留 …
  python scripts/recut.py <期号> [--cutlist 剪切清单.md] [--words 同步素材.words.json] [--snap 秒 --margin 秒] [--encoder libx264]
不重新转写：新粗剪的逐字时间由 cut.py 按新映射重定时。旧粗剪上的每个时间先换回同步素材上的时间、再换到新粗剪上，
所以手对过的起点表、手调过的 delay、校对过的字幕都跟着走；挂了词（word）的字不按映射挪，按新粗剪的 words.json 重新对到那个词上，
词被剪掉的列出来。落在新剪掉那段里的时间挪到剪点上；新留回来的那段没有起点和字幕，脚本列出来（带转写），要手补。
模版片子（custom）的场景时长变了也会列出来，按新时长重出。
画面还没开始做（时间轴还是录前按字数估的）时只重剪、挪已有的字幕，起点表、时间轴、delay、出镜代理到画面阶段按新粗剪做。
粗剪：photo.json 的 roughcut（相对选题文件夹），没写就是 粗剪/<选题名>-粗剪.mp4；它得是 cut.py 出的（旁边有 剪辑映射.json）。
剪切清单、转写、吸附参数（--snap / --margin / --height）照 剪辑映射.json 里记的用，剪点才不会整体挪；老映射没记的，
剪切清单默认在同步素材旁边、转写默认是同步素材同名的 .words.json，吸附参数必须自己给（看剪切清单开头写的执行方式）。
改前的剪辑映射、起点表、字幕、photo.json、时间轴先拷到 out/<期号>-recut-改前/，跑完才删：中途出错，修好重跑同一条命令，
它会先拷回去再从头来（不然新映射会被当成旧映射，字的出现时间全算错）。
"""
import argparse, json, os, shutil, subprocess, sys

from common import FPS, ROOT, package_dir, package_file, start_seconds, write_json, write_text
from burn_subs import parse_srt

AROLL = os.path.join(os.path.dirname(ROOT), "aroll-prep")
EPS = 1e-6
MIN_DIFF = 0.05      # 新旧映射差不到 0.05 秒的地方（吸附、对齐到帧的零头）不算改动


# ---------- 时间换算 ----------
def to_src(t, keeps, side="start"):
    """粗剪时间 → 同步素材时间。正好落在剪点上：side='start' 取后面那段的开头，'end' 取前面那段的结尾"""
    for k in keeps:
        lo, hi = k["dst_start"], k["dst_end"]
        if (lo - EPS <= t < hi - EPS) if side == "start" else (lo + EPS < t <= hi + EPS):
            return k["src_start"] + (t - lo)
    return keeps[0]["src_start"] if t <= keeps[0]["dst_start"] + EPS else keeps[-1]["src_end"]


def to_dst(s, keeps):
    """同步素材时间 → 粗剪时间。落在剪掉的地方就挪到那个剪点上"""
    for k in keeps:
        if k["src_start"] - EPS <= s <= k["src_end"] + EPS:
            return k["dst_start"] + (s - k["src_start"])
    nxt = next((k for k in keeps if k["src_start"] > s), None)
    return nxt["dst_start"] if nxt else keeps[-1]["dst_end"]


def mover(old, new):
    """旧粗剪时间 → 新粗剪时间：f(t, side)"""
    return lambda t, side="start": to_dst(to_src(t, old, side), new)


def subtract(a, b):
    """区间集合 a − b（都是 [(起, 止)]，各自不重叠、按起点排好）"""
    out = []
    for lo, hi in a:
        cur = lo
        for x, y in b:
            if y <= cur or x >= hi: continue
            if x > cur: out.append((cur, x))
            cur = max(cur, y)
        if cur < hi: out.append((cur, hi))
    return [(x, y) for x, y in out if y - x >= MIN_DIFF]


def changed_regions(old, new):
    """→ (新留回来的 [(新粗剪起, 止)], 新剪掉的 [(旧粗剪起, 止)])"""
    src = lambda ks: [(k["src_start"], k["src_end"]) for k in ks]
    back = [(to_dst(x, new), to_dst(y, new)) for x, y in subtract(src(new), src(old))]
    gone = [(to_dst(x, old), to_dst(y, old)) for x, y in subtract(src(old), src(new))]
    return back, gone


# ---------- 起点表、字幕、delay ----------
def fmt(t):
    return f"{int(t // 60):02d}:{t % 60:05.2f}"


def move_starts(starts, f):
    """N.0 和 end 是「上一句说完」，按结尾那一侧换；其余是开口，按开头那一侧换"""
    return {k: (fmt(f(start_seconds(v), "end" if k == "end" or k.endswith(".0") else "start")) if v not in (None, "") else v)
            for k, v in starts.items()}


def move_cues(cues, f):
    """→ (挪好的字幕 [(起, 止, 字)], 整条落在新剪掉那段里的条号)"""
    moved = [(f(s, "start"), f(e, "end"), t) for s, e, t in cues]
    return moved, [i for i, (s, e, _) in enumerate(moved, 1) if e - s < MIN_DIFF]


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(path, cues, crlf):
    nl = "\r\n" if crlf else "\n"
    write_text(path, nl.join(f"{i}{nl}{srt_time(s)} --> {srt_time(e)}{nl}{t}{nl}" for i, (s, e, t) in enumerate(cues, 1)), newline="")


def move_delays(spec, old_tl, new_tl, f):
    """photo.json 里写了 delay 的：旧时间轴上的绝对时间 → 新粗剪 → 新 delay（相对它那条要点的起点）。返回改了几处"""
    old_by = {s["scene"]: s for s in old_tl["scenes"] if s["scene"] != "chapter"}
    new_by = {s["scene"]: s for s in new_tl["scenes"] if s["scene"] != "chapter"}
    n = 0

    def fix(sid, obj, at_key, delay_key, base=0):
        nonlocal n
        d = obj.get(delay_key)
        if not d or (at_key != "at" and obj.get(at_key) is None): return
        o, w = old_by.get(sid), new_by.get(sid)
        idx = base + (obj.get(at_key) or 0)
        if not o or not w or idx >= min(len(o["steps"]), len(w["steps"])): return
        t = f((o["from"] + o["steps"][idx] + d) / FPS)
        nd = max(0, round(t * FPS) - (w["from"] + w["steps"][idx]))
        if nd != d: obj[delay_key] = nd; n += 1

    for sc in spec["scenes"]:
        sid = sc["id"]
        for it in sc.get("items") or []:
            if it.get("word") is None: fix(sid, it, "at", "delay")   # 挂了词的字不按映射挪，之后按新 words.json 重新对（word_delays.resolve）
            fix(sid, it, "until", "untilDelay"); fix(sid, it, "strikeAt", "strikeDelay")
            if it["type"] == "graph":
                for nd_ in it.get("nodes") or []:
                    if nd_.get("delay") is not None: fix(sid, nd_, "at", "delay", it.get("at") or 0)
                for e in it.get("edges") or []:
                    if e.get("at") is not None: fix(sid, e, "at", "delay", it.get("at") or 0)
        if sc.get("swap"): fix(sid, sc["swap"], "at", "delay")
        for beat in (sc.get("doc") or {}).get("beats") or []: fix(sid, beat, "at", "delay")
    return n


def words_in(words_path, a, b):
    data = json.load(open(words_path, encoding="utf-8"))
    return "".join(w["word"] for s in data["segments"] for w in s["words"] if a <= (w["start"] + w["end"]) / 2 < b)


def run(cmd, **kw):
    print("  $ " + " ".join(os.path.basename(c) if i == 1 else c for i, c in enumerate(cmd)), flush=True)
    if subprocess.run(cmd, **kw).returncode: sys.exit(f"{os.path.basename(cmd[1])} 失败")


def snapshot(bak, paths):
    """改前留底：bak 不在 → 把 paths 拷进去，返回 False；bak 在（上次没跑完）→ 拷回原处，返回 True"""
    saved = {os.path.basename(p): p for p in paths}
    if os.path.isdir(bak):
        for n, p in saved.items():
            if os.path.exists(f"{bak}/{n}"): shutil.copy2(f"{bak}/{n}", p)
        return True
    os.makedirs(bak)
    for n, p in saved.items():
        if os.path.exists(p): shutil.copy2(p, f"{bak}/{n}")
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ep")
    ap.add_argument("--cutlist")
    ap.add_argument("--words")
    ap.add_argument("--snap", type=float)
    ap.add_argument("--margin", type=float)
    ap.add_argument("--encoder")
    a = ap.parse_args()
    ep, src_dir = a.ep, f"{ROOT}/src/{a.ep}"
    pj, tl_path, starts_path = f"{src_dir}/photo.json", f"{src_dir}/timeline.json", f"{src_dir}/starts.json"
    spec = json.load(open(pj, encoding="utf-8"))
    folder = package_dir(ep, spec)
    card = folder and package_file(folder, "讲稿卡")
    if not card: sys.exit("找不到选题文件夹或讲稿卡：photo.json 写上 \"folder\"")
    name = os.path.basename(card)[:-len("-讲稿卡.md")]
    subs = [os.path.join(folder, f"{name}-{k}字幕.srt") for k in ("中文", "英文")]
    rough = os.path.join(folder, spec.get("roughcut") or f"粗剪/{name}-粗剪.mp4")
    mp = os.path.join(os.path.dirname(rough), "剪辑映射.json")
    if not os.path.exists(mp): sys.exit(f"粗剪旁边没有 剪辑映射.json：{os.path.relpath(rough, folder)} 不是 cut.py 出的，没法按映射重剪")

    # 改前留底：cut.py 一跑就换掉剪辑映射，后面哪一步出错，重跑时先从这里拷回去再从头来
    bak = f"{ROOT}/out/{ep}-recut-改前"
    if snapshot(bak, (mp, tl_path, starts_path, pj, *subs)):
        print(f"上次的重剪没跑完：已经把 {os.path.relpath(bak, ROOT)} 里改前的剪辑映射、起点表、字幕、photo.json、时间轴拷回去，从头来")
    spec = json.load(open(pj, encoding="utf-8"))
    old = json.load(open(mp, encoding="utf-8"))
    at_map = lambda p: os.path.normpath(os.path.join(os.path.dirname(mp), p)) if p else None   # 剪辑映射里的路径相对它自己的文件夹（换机器也认）；老映射写的绝对路径 join 照样认
    if not os.path.exists(at_map(old["output"])) or not os.path.samefile(at_map(old["output"]), rough):
        sys.exit(f"剪辑映射.json 记的成片是 {old['output']}，不是 {os.path.relpath(rough, folder)}")
    source = at_map(old["source"])
    cutlist = a.cutlist or at_map(old.get("cutlist")) or os.path.join(os.path.dirname(source), "剪切清单.md")
    words = a.words or at_map(old.get("words")) or os.path.splitext(source)[0] + ".words.json"
    for p in (source, cutlist, words):
        if not os.path.exists(p): sys.exit(f"没有 {p}")
    params = {**(old.get("params") or {}), **{k: v for k, v in (("snap", a.snap), ("margin", a.margin)) if v is not None}}
    if "snap" not in params or "margin" not in params:
        sys.exit("剪辑映射.json 没记吸附参数：照剪切清单开头写的执行方式给 --snap / --margin（cut.py 默认 0.3 / 0.08，逐句手定的清单是 0 / 0）")
    old_tl = json.load(open(tl_path, encoding="utf-8"))
    on_axis = old_tl.get("source") == "starts"   # 时间轴按粗剪的起点表做过；录前按字数估的不在粗剪时间轴上，起点表、delay 都不挪
    old_starts = json.load(open(starts_path, encoding="utf-8")) if on_axis else None

    # 1. 重剪（粗剪、逐字时间、粗剪 srt、剪辑映射都换新的）
    print("1/6 重剪")
    run([sys.executable, os.path.join(AROLL, "scripts", "cut.py"), source, cutlist, "--words", words, "--out", rough,
         "--fps", str(old.get("fps", FPS)), *(f"--{k}={v}" for k, v in params.items()), *(["--encoder", a.encoder] if a.encoder else [])], cwd=AROLL)
    new = json.load(open(mp, encoding="utf-8"))
    f = mover(old["keeps"], new["keeps"])
    back, gone = changed_regions(old["keeps"], new["keeps"])
    rough_words = os.path.splitext(rough)[0] + ".words.json"

    # 2. 起点表
    print("2/6 起点表")
    if on_axis:
        moved = move_starts(old_starts, f)
        hit = [k for k, v in old_starts.items() if v not in (None, "") and any(x - EPS <= start_seconds(v) < y for x, y in gone)]
        write_json(starts_path, moved, indent=1)
        print(f"  按映射挪了 {sum(moved[k] != old_starts[k] for k in moved)} 条" + (f"；落在新剪掉那段里、挪到剪点上的：{'、'.join(hit)}" if hit else ""))
    else:
        print("  画面还没开始做（时间轴是按字数估的）：只重剪，起点表、时间轴、字的出现时间到画面阶段按新粗剪做")

    # 3. 中英字幕
    print("3/6 字幕")
    have = [p for p in subs if os.path.exists(p)]
    if have:
        parsed = [parse_srt(p) for p in have]
        moved = [move_cues(cues, f) for cues in parsed]
        dropped = set().union(*(d for _, d in moved))    # 中英按同一批条号去，保持逐条对齐
        cross = [i for i, (s, e, _) in enumerate(parsed[0], 1) if i not in dropped and any(s < y and x < e for x, y in gone)]
        for p, (m, _) in zip(have, moved):
            write_srt(p, [c for i, c in enumerate(m, 1) if i not in dropped], b"\r\n" in open(p, "rb").read())
        print(f"  {'、'.join(os.path.basename(p) for p in have)} 按映射挪好" + (f"；去掉整条剪没了的第 {sorted(dropped)} 条" if dropped else "")
              + (f"；跨过新剪掉那段的第 {cross} 条，看字还对不对" if cross else ""))
    else:
        print("  还没有中英字幕，时间轴用粗剪的 srt")
    sub_for_tl = subs[0] if os.path.exists(subs[0]) else os.path.splitext(rough)[0] + ".srt"

    # 4. 时间轴 + 5. photo.json 里字的出现时间（只在画面已经按起点表做过时）
    tpl = []
    if on_axis:
        print("4/6 时间轴")
        run([sys.executable, "scripts/make_timeline.py", card, ep, "--starts", starts_path, "--srt", sub_for_tl], cwd=ROOT)
        new_tl = json.load(open(tl_path, encoding="utf-8"))
        print("5/6 字的出现时间")
        n = move_delays(spec, old_tl, new_tl, f)
        # 挂了词的字不按映射挪，按新粗剪的逐字时间重新对到词上（cut.py 已经把 words.json 重定时）
        import word_delays
        anchored, lost = word_delays.resolve(spec, new_tl, word_delays.load_words(word_delays.words_file(folder, spec, card)))
        if n or anchored: write_json(pj, spec)
        print(f"  改了 {n} 处 delay" + (f"；挂词的字按新转写重新对了 {len(anchored)} 处" if anchored else ""))
        for sid, label, word, err in lost: print(f"  ✗ {sid} 「{label}」挂的词「{word}」：{err}——那句剪掉了就换个词，或改回 delay")
        olddur = {s["scene"]: s["dur"] for s in old_tl["scenes"]}   # 差 2 帧以内是剪点取整到帧的零头，不算
        tpl = [f"{s['scene']}（{olddur[s['scene']] / FPS:.1f} → {s['dur'] / FPS:.1f} 秒）" for s in new_tl["scenes"]
               if s["scene"] in olddur and abs(olddur[s["scene"]] - s["dur"]) > 2
               and any(it["type"] == "custom" for sc in spec["scenes"] if sc["id"] == s["scene"] for it in sc.get("items") or [])]

    # 6. 出镜代理 + 跟脸（画面阶段才要；之前转过代理的也换成新的，免得留着旧的）
    proxy = f"{ROOT}/public/{spec['aroll']['src']}" if spec.get("aroll") else None
    if proxy and (on_axis or os.path.exists(proxy)):
        print("6/6 出镜代理")
        tmp = proxy + ".tmp.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-i", rough, "-vf", "scale=1920:1080", "-r", str(FPS), "-an", "-c:v", "libx264",
             "-crf", "18", "-preset", "fast", tmp])
        os.replace(tmp, proxy)
        import aroll_face
        aroll_face.ensure(ep)
    shutil.rmtree(bak)

    print(f"\n重剪完：粗剪 {old['output_duration']:.2f} → {new['output_duration']:.2f} 秒")
    for x, y in back:
        print(f"  新留回来 粗剪 {fmt(x)}–{fmt(y)}：「{words_in(rough_words, x, y)[:40]}」——这段没有字幕、不在任何要点的起点上，要手补")
    if tpl: print("  模版片子要按新时长重出：" + "、".join(tpl))
    import check_ep
    if not check_ep.gate(ep): sys.exit(f"重剪完了，检查有「拦」：按上面列的改完再跑 python scripts/check_ep.py {ep}")


if __name__ == "__main__":
    main()
