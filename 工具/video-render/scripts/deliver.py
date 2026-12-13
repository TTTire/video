"""交付一期：全片（含出镜层）→ 查坏帧、帧数 → 混音（有 BGM 就一起混）→ 1080p 成片 → 中英字幕校验 → 4K 字幕版 → 按命名放进选题文件夹。
用法（在 工具/video-render 下）：
  python scripts/deliver.py <期号> [--dest 目录] [--fresh] [--changes] [--bgm 配乐 | --no-bgm] [--bgm-db dB] [--workers 2] [--concurrency 2]
    --dest   交付到别的文件夹（试跑用，不动选题文件夹里已有的成片）；默认是本期的选题文件夹
    --fresh  全片从头渲。不加时：out/<期号>-full.mp4 比所有渲染输入（photo.json、时间轴、代码、图、音效）都新、帧数也对就沿用，
             不然重渲；中途崩了重跑同一条命令，接着渲
    --changes 不渲染：列出上次交付（选题文件夹里成片的修改时间）以后会让成片变样的改动——进 git 的代码、本期配置按内容和那时的提交比，
             入库的图、音效、出镜代理、BGM 按修改时间——和这期间的提交。重新交付前看会顺带变什么
    --bgm    这个配乐混进成片（mix.py --bgm：有人声处自动压低，停顿和换章处抬起）。不写就看选题文件夹的 BGM/：
             里面只有一个音频（mp3 / wav / m4a / flac）就用它，一个都没有（或没有 BGM/）照旧不混，不止一个就停下来让 --bgm 指定
    --no-bgm BGM/ 里有也不混
    --bgm-db BGM 整体再加减几 dB（默认 0）：听完觉得配乐偏大给 -2、偏小给 2。只在这次有效，重新交付要再写
要先有：
  粗剪：photo.json 的 "roughcut"（相对选题文件夹），没写就是 粗剪/<选题名>-粗剪.mp4。人声从它来，出镜代理也从它转
  选题文件夹里的 <选题名>-中文字幕.srt、<选题名>-英文字幕.srt：中文按讲稿卡数字表和专有名词校对过，英文逐条同时间轴
  check_ep.py 录后检查拦 0（这里会再跑一遍）
选题文件夹里已经有成片的（改完重新交付），旧的两个 mp4 先挪到 out/<期号>-上一版/（mp4 不进 git，留一版对比、退回用）。
交付 4 个文件：<选题名>-成片-4K字幕版.mp4、<选题名>-成片.mp4（1080p，不带字幕）、<选题名>-中文字幕.srt、<选题名>-英文字幕.srt
（<选题名> = 讲稿卡文件名去掉 -讲稿卡.md）。中间产物在 out/：<期号>-full.mp4（只有音效的画面）、<期号>-mix.wav / .md（混音和响度报告）。
BGM 不进全片：换了配乐（或 --bgm-db）重跑，全片照样沿用，混音、成片、4K 字幕版每次交付都重做。
"""
import argparse, json, os, re, shutil, subprocess, sys, time

from common import FPS, ROOT, comp_of, newer_inputs, package_dir, package_file, render_inputs
import check_ep
import mix
from burn_subs import parse_srt

# 中文字幕去标点：只留 %、·（人名间隔号）和数字里的小数点；停顿用空格
ZH_PUNCT = re.compile(r"[，。、！？；：“”‘’「」『』（）《》〈〉【】…—～,!?;:\"()\[\]<>]|(?<!\d)\.|\.(?!\d)")
EN_END = re.compile(r"[.!?;:,]$")
EN_ABBR = re.compile(r"\b(?:[A-Za-z]\.){2,}$")      # U.S. 这种缩写结尾不算句末标点
ZH_MAX = 20                                         # cut.py 切字幕的上限；超了提醒，不拦
BGM_EXT = (".mp3", ".wav", ".m4a", ".flac")         # 选题文件夹 BGM/ 里认的配乐


def pick_bgm(folder, a):
    """这次混哪个配乐 → 路径或 None：--no-bgm 不混；--bgm 用指定的；都没写就用选题文件夹 BGM/ 里唯一的音频，
    没有 BGM/ 或里面没有音频照旧不混，不止一个就停下来"""
    if a.no_bgm:
        return None
    if a.bgm:
        path = os.path.abspath(a.bgm)
        if not os.path.isfile(path): sys.exit(f"--bgm 给的配乐不在：{path}")
        return path
    d = os.path.join(folder, "BGM")
    hits = sorted(f for f in os.listdir(d) if f.lower().endswith(BGM_EXT) and not f.startswith(".")
                  and os.path.isfile(os.path.join(d, f))) if os.path.isdir(d) else []
    if len(hits) > 1:
        sys.exit(f"BGM/ 里有 {len(hits)} 个音频（{'、'.join(hits)}）：只留要用的那个，或者用 --bgm 指定")
    return os.path.join(d, hits[0]) if hits else None


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


def probe(path, entries, stream="v:0"):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", stream, "-count_packets",
                                   "-show_entries", entries, "-of", "json", path]).decode()
    return (json.loads(out).get("streams") or [{}])[0]


def frames(path):
    return int(probe(path, "stream=nb_read_packets")["nb_read_packets"])


def check_subs(zh_path, en_path, duration):
    """中英字幕 → (拦, 提醒)：条数、时间轴一致、不重叠、不超出成片、标点规则"""
    errs, warns = [], []
    zh, en = parse_srt(zh_path), parse_srt(en_path)
    if not zh: errs.append("中文字幕是空的")
    if len(zh) != len(en): errs.append(f"中文 {len(zh)} 条、英文 {len(en)} 条，条数不一样")
    off = [i for i, (a, b) in enumerate(zip(zh, en), 1) if abs(a[0] - b[0]) > 0.002 or abs(a[1] - b[1]) > 0.002]
    if off: errs.append(f"中英时间轴对不上：第 {off[:10]} 条")
    prev = 0.0
    for i, (s, e, t) in enumerate(zh, 1):
        if e <= s: errs.append(f"中文第 {i} 条结束不晚于开始（{s:.2f} → {e:.2f}）")
        if s < prev - 0.001: errs.append(f"中文第 {i} 条和上一条重叠（{s:.2f} < {prev:.2f}）")
        prev = max(prev, e)
        if not t.strip(): errs.append(f"中文第 {i} 条没有字")
        m = ZH_PUNCT.search(t)
        if m: errs.append(f"中文第 {i} 条有标点「{m.group()}」：{t}（中文去标点，停顿用空格）")
        if len(t.replace(" ", "")) > ZH_MAX: warns.append(f"中文第 {i} 条 {len(t.replace(' ', ''))} 字（一屏一个意群，≤ {ZH_MAX}）：{t}")
    if zh and zh[-1][1] > duration + 0.05: errs.append(f"最后一条字幕结束在 {zh[-1][1]:.2f} 秒，成片只有 {duration:.2f} 秒")
    for i, (_, _, t) in enumerate(en, 1):
        if not t.strip(): errs.append(f"英文第 {i} 条没有字")
        elif EN_END.search(t.rstrip()) and not EN_ABBR.search(t.rstrip()): errs.append(f"英文第 {i} 条句末有标点：{t}")
    return errs, warns, len(zh)


def stale_reason(out, ep):
    """全片能不能沿用：没有 / 比它的输入旧 → 原因；能用 → None"""
    if not os.path.exists(out): return "还没渲"
    newer = newer_inputs(ep, os.path.getmtime(out))
    return ("、".join(os.path.relpath(p, ROOT) for p in newer[:3]) + " 比它新") if newer else None


def render_full(ep, comp, out, a):
    """render_seq.py 出全片，返回它最后打印的统计"""
    cmd = [sys.executable, "scripts/render_seq.py", ep, "--comp", comp, "--out", out,
           "--workers", str(a.workers), "--concurrency", str(a.concurrency)] + (["--fresh"] if a.fresh else [])
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    stats = None
    for line in p.stdout:
        print("    " + line.rstrip(), flush=True)
        if line.startswith("{"):
            try: stats = json.loads(line)
            except ValueError: pass
    if p.wait() != 0 or stats is None: sys.exit("全片没渲完（看上面 render_seq 的输出）")
    return stats


def skipped_points(tl):
    """起点和下一条一样的要点 = 录的时候跳过了（章节卡 N.0 不算）"""
    pts = sorted(((f, k) for k, f in (tl.get("points") or {}).items()), key=lambda x: (x[0], [int(n) for n in x[1].split(".")]))
    return [k for (f, k), (g, _) in zip(pts, pts[1:]) if f == g and not k.endswith(".0")]


def put(src, dst):
    """挪到交付位置：同一个盘直接换名（覆盖旧文件也是一步到位），跨盘先拷成 .tmp 再换名。文件在播放器、剪映里开着就停下来说"""
    busy = f"{os.path.basename(dst)} 被别的程序开着（播放器、剪映），换不了：关掉再重跑 deliver.py（全片沿用，只重做混音和 4K）"
    try:
        os.replace(src, dst)
    except PermissionError:
        sys.exit(busy)
    except OSError:                                    # 跨盘
        shutil.copy2(src, dst + ".tmp")
        try:
            os.replace(dst + ".tmp", dst)
        except PermissionError:
            sys.exit(busy)
        os.remove(src)


# 会改成片的代码和配置（进 git 的，按内容比）
RENDER_CODE = ("src", "assets/fonts", "remotion.config.ts", "package.json", "package-lock.json",
               "scripts/mix.py", "scripts/burn_subs.py", "scripts/render_seq.py")


def git(*args):
    try:
        return subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace").stdout
    except OSError:
        return ""


def code_changes(ep, base="HEAD"):
    """和 base 比内容改过的渲染代码、配置（只改了换行符的不算，没进 git 的新文件算）→ (引擎和共用的, 本期 src/<期号>/ 的, 碰不到本期画面的)。
    碰不到的：别的期的 src/<期号>/、各期合成的注册 src/Root.tsx、验证台 src/stylelab/"""
    changed = git("diff", "--name-only", "-z", "--relative", "--ignore-cr-at-eol", base, "--", *RENDER_CODE).split("\0")
    new = git("ls-files", "-z", "--others", "--exclude-standard", "--", *RENDER_CODE).split("\0")
    engine, own, other = [], [], []
    for f in sorted({f.replace("\\", "/") for f in changed + new if f}):
        parts = f.split("/")
        if f == "src/Root.tsx" or (len(parts) > 2 and parts[0] == "src" and parts[1] not in (ep, "photo")):
            other.append(f)
        else:
            (own if f.startswith(f"src/{ep}/") else engine).append(f)
    return engine, own, other


def show_changes(ep, film, bgm=None):
    """--changes：上次交付以后会让成片变样的改动；bgm 是这次要混的配乐"""
    since = os.path.getmtime(film)
    when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since))
    base = git("rev-list", "-1", f"--before={when}", "HEAD").strip()
    if not base: sys.exit("git 里找不到上次交付之前的提交")
    print(f"上次交付 {when}（{os.path.basename(film)} 的修改时间）。代码、本期配置按内容和那时最近的提交比："
          + git("log", "-1", "--format=%h %ad %s", "--date=format:%m-%d %H:%M", base).strip())
    engine, own, other = code_changes(ep, base)
    pending = set(sum(code_changes(ep)[:2], []))
    mark = lambda f: f + ("（没提交）" if f in pending else "")
    print(f"引擎、共用代码、混音、字幕版改过的 {len(engine)} 个" + ("：" if engine else "：无"))
    for f in engine: print("  " + mark(f))
    print(f"本期配置改过的 {len(own)} 个" + ("：" if own else "：无"))
    for f in own: print("  " + mark(f))
    if f"src/{ep}/timeline.json" in own:
        print(f"  时间轴改过：用户报的成片时间按那时的时间轴换算（git show {base[:7]}:./src/{ep}/timeline.json）")
    pub = {}
    for p in render_inputs(ep):
        r = os.path.relpath(p, ROOT).replace("\\", "/")
        if r.startswith("public/") and os.path.getmtime(p) > since:
            pub.setdefault(os.path.dirname(r), []).append(os.path.basename(r))
    print(f"入库的图、音效、出镜代理之后换过的 {sum(map(len, pub.values()))} 个" + ("：" if pub else "：无"))
    for d, fs in sorted(pub.items()):
        print(f"  {d}/ {len(fs)} 个：" + "、".join(fs[:6]) + (" 等" if len(fs) > 6 else ""))
    if bgm:
        print(f"BGM {os.path.basename(bgm)}：" + ("上次交付以后换过，新成片的配乐会变（全片沿用，只重做混音和 4K）" if os.path.getmtime(bgm) > since
                                                 else "上次交付以后没换"))
    skip = [f":(exclude){f}" for f in ("src/Root.tsx", "src/stylelab")]
    skip += [f":(exclude)src/{d}" for d in os.listdir(f"{ROOT}/src") if os.path.isdir(f"{ROOT}/src/{d}") and d not in (ep, "photo", "stylelab")]
    log_ = git("log", "--date=format:%m-%d %H:%M", "--format=  %h %ad %s", f"{base}..HEAD", "--", *RENDER_CODE, *skip).rstrip()
    print("这期间的提交：\n" + (log_ or "  无"))
    if other: print(f"别的期、各期注册、验证台的改动碰不到本期画面，没列（{len(other)} 个）")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ep")
    ap.add_argument("--dest")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--changes", action="store_true")
    pick = ap.add_mutually_exclusive_group()
    pick.add_argument("--bgm")
    pick.add_argument("--no-bgm", action="store_true")
    ap.add_argument("--bgm-db", type=float, default=0.0)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--concurrency", type=int, default=2)
    a = ap.parse_args()
    ep, t0 = a.ep, time.time()

    # ---- 0. 收料：选题文件夹、粗剪、字幕、检查 ----
    spec = json.load(open(f"{ROOT}/src/{ep}/photo.json", encoding="utf-8"))
    tl = json.load(open(f"{ROOT}/src/{ep}/timeline.json", encoding="utf-8"))
    total = tl["total"]
    duration = total / FPS
    folder = package_dir(ep, spec)
    if not folder: sys.exit("找不到选题文件夹：photo.json 写上 \"folder\"")
    card = package_file(folder, "讲稿卡")
    if not card: sys.exit(f"{folder} 里没有 *-讲稿卡.md")
    name = os.path.basename(card)[:-len("-讲稿卡.md")]
    bgm = pick_bgm(folder, a)
    if a.bgm_db and not bgm: sys.exit("--bgm-db 只在混 BGM 时有用：这次没有配乐（BGM/ 里没有音频，或者写了 --no-bgm）")
    if a.changes:   # 重新交付之前：上次交付以后改过的都会进新成片，用户没要改的地方也会变
        film = os.path.join(folder, f"{name}-成片.mp4")
        if not os.path.exists(film): sys.exit(f"{os.path.basename(film)} 还没交付过")
        show_changes(ep, film, bgm)
        return
    dest = os.path.abspath(a.dest or folder)
    os.makedirs(dest, exist_ok=True)
    rough = spec.get("roughcut") or f"粗剪/{name}-粗剪.mp4"
    voice = os.path.join(folder, rough)
    if not os.path.exists(voice): sys.exit(f"粗剪不在：{voice}（photo.json 没写 roughcut 时默认 粗剪/<选题名>-粗剪.mp4）")
    zh, en = (os.path.join(folder, f"{name}-{k}字幕.srt") for k in ("中文", "英文"))
    for p in (zh, en):
        if not os.path.exists(p): sys.exit(f"还没有 {os.path.basename(p)}：中文从粗剪的 srt 校对（讲稿卡数字表、专有名词），英文逐条翻译、同时间轴")
    errs, warns, n_subs = check_subs(zh, en, duration)
    for w in warns: log("提醒 " + w)
    if errs: sys.exit("字幕有问题，改完再交付：\n  " + "\n  ".join(errs[:20]))
    log(f"字幕 {n_subs} 条，中英时间轴一致")
    if bgm:   # 渲全片之前先看配乐读得开，别渲完十几分钟才在混音那步停
        try:
            info = mix.measure(bgm)
        except RuntimeError as e:
            sys.exit(f"BGM 读不了：{e}")
        if info["lufs"] is None or info["lufs"] < -60: sys.exit(f"BGM 几乎没有声音（{info['lufs']} LUFS）：{bgm}")
        log(f"BGM {os.path.basename(bgm)}（{info['duration']:.0f} 秒）：有人声处自动压低" + (f"，整体 {a.bgm_db:+.1f} dB" if a.bgm_db else ""))
    if spec.get("aroll"):
        proxy = f"{ROOT}/public/{spec['aroll']['src']}"
        if os.path.exists(proxy) and abs(frames(proxy) - frames(voice)) > 1:
            sys.exit(f"出镜代理 {frames(proxy)} 帧、粗剪 {frames(voice)} 帧：粗剪换过，先重转代理再交付")
    if not check_ep.gate(ep, "final"): sys.exit("检查有「拦」，改完再交付（python scripts/check_ep.py %s）" % ep)
    engine, _, _ = code_changes(ep)
    if engine: log("提醒 引擎、共用代码有没提交的改动，会一起渲进成片：" + "、".join(engine[:6]) + (" 等" if len(engine) > 6 else "")
                   + "（不是这次改的：停下来问清楚再渲）")

    # ---- 1. 全片（只有音效）----
    comp = comp_of(ep) + ("Full" if spec.get("aroll") else "Photo")
    full = f"{ROOT}/out/{ep}-full.mp4"
    why = "--fresh" if a.fresh else stale_reason(full, ep)
    if why is None and frames(full) != total: why = f"帧数 {frames(full)}，应为 {total}"
    if why:
        log(f"1/5 全片 {comp}（{why}，重渲）")
        stats = render_full(ep, comp, full, a)
        if stats.get("unresolved"): sys.exit(f"有 {len(stats['unresolved'])} 帧查花屏对不上：{stats['unresolved'][:10]}，人工看过再交付")
    else:
        log(f"1/5 全片沿用 {os.path.relpath(full, ROOT)}")
    n = frames(full)
    if n != total: sys.exit(f"全片 {n} 帧，应为 {total}（timeline.json 的 total）")
    out = subprocess.run([sys.executable, "scripts/glitch_check.py", full], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    m = re.search(r"坏帧 (\d+)", out)
    if not m or int(m.group(1)): sys.exit("全片查出坏帧：" + out.strip())
    log(f"  {n} 帧，坏帧 0")

    # ---- 2. 混音 ----
    log("2/5 混音（人声 −16 LUFS、主音效峰值 −18 ~ −12 dBFS、真峰值 ≤ −1 dBTP" + ("；BGM 有人声处自动压低" if bgm else "") + "）")
    wav, report = f"{ROOT}/out/{ep}-mix.wav", f"{ROOT}/out/{ep}-mix.md"
    r = mix.mix(voice, full, wav, duration=duration, report_md=report, bgm=bgm, bgm_db=a.bgm_db)
    if not r["ok"]: sys.exit("混音不合格：" + "；".join(mix.problems(r)) + f"（看 {os.path.relpath(report, ROOT)}）")

    # ---- 3. 1080p 成片 ----
    log("3/5 1080p 成片")
    tmpdir = f"{ROOT}/out/_deliver/{ep}"
    os.makedirs(tmpdir, exist_ok=True)
    film = f"{tmpdir}/{name}-成片.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", full, "-i", wav, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", film], check=True)
    if frames(film) != total: sys.exit(f"成片 {frames(film)} 帧，应为 {total}")
    meas = mix.measure(film)
    if meas["tp"] > -1.0: sys.exit(f"成片真峰值 {meas['tp']:.2f} dBTP，超过 −1")

    # ---- 4. 4K 字幕版 ----
    log("4/5 4K 字幕版（3840×2160，烧中英字幕）")
    film4k = f"{tmpdir}/{name}-成片-4K字幕版.mp4"
    subprocess.run([sys.executable, "scripts/burn_subs.py", film, zh, en, film4k], cwd=ROOT, check=True)
    v = probe(film4k, "stream=width,height,nb_read_packets")
    if (v.get("width"), v.get("height")) != (3840, 2160) or int(v["nb_read_packets"]) != total:
        sys.exit(f"4K 字幕版不对：{v}")

    # ---- 5. 放进选题文件夹 ----
    log(f"5/5 交付 → {dest}")
    prev, kept = f"{ROOT}/out/{ep}-上一版", []
    for p in (film, film4k):
        target = os.path.join(dest, os.path.basename(p))
        if os.path.exists(target):
            os.makedirs(prev, exist_ok=True)
            put(target, os.path.join(prev, os.path.basename(p)))
            kept.append(os.path.basename(p))
        put(p, target)
    for p in (zh, en):
        if os.path.normcase(os.path.dirname(os.path.abspath(p))) != os.path.normcase(dest): shutil.copy2(p, dest)
    shutil.rmtree(tmpdir, ignore_errors=True)

    mins, secs = divmod(round(time.time() - t0), 60)
    print(f"\n交付完成（{mins} 分 {secs} 秒）→ {dest}")
    print(f"  {name}-成片-4K字幕版.mp4   3840×2160，烧了中英字幕，{total} 帧")
    print(f"  {name}-成片.mp4            1080p，动画轨 + 出镜层 + 人声 + 音效{' + BGM' if bgm else ''}，没烧字幕")
    print(f"  {name}-中文字幕.srt / -英文字幕.srt   各 {n_subs} 条，时间轴就是成片时间轴")
    if kept: print(f"  上一版的成片挪到了 {os.path.relpath(prev, ROOT)}/（对比、退回用）")
    print("混音（报告 " + os.path.relpath(report, ROOT) + "）：")
    for line in mix.summary_lines(r): print("  " + line)
    print(f"  - 成片实测：{meas['lufs']:.1f} LUFS-I，真峰值 {meas['tp']:.1f} dBTP")
    if r["masking"]:
        print("音效可能压人声（看成片时对着听）：" + "、".join(f"{int(x['t'] // 60):02d}:{x['t'] % 60:04.1f}（{x['dur']:.1f} 秒）" for x in r["masking"][:20])
              + (f" 等 {len(r['masking'])} 处" if len(r["masking"]) > 20 else ""))
    sk = skipped_points(tl)
    print("录制时跳过的要点：" + ("、".join(sk) + "（回写进讲稿卡和发布清单）" if sk else "没有"))
    if bgm:
        print(f"已混入 BGM（{os.path.basename(bgm)}）：请先试听人声与配乐平衡，满意可直接发布，不用再去剪映加 BGM；"
              "配乐整体偏大 / 偏小就加 --bgm-db -2 / 2 重跑（全片沿用，只重做混音和 4K）；用 4K 字幕版就不用再导字幕")
    else:
        print("你还要做：剪映里加 BGM（发布清单「背景音乐（Suno）」），铺在人声下面；用 4K 字幕版就不用再导字幕")


if __name__ == "__main__":
    main()
