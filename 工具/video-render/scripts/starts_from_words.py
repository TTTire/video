"""讲稿卡要点 ↔ 粗剪逐字转写，按顺序对齐，出要点起点表建议稿（每条带置信度）。在 工具/video-render 下运行（Windows 把 python3 换成 python）：

  python3 scripts/starts_from_words.py <讲稿卡.md> <粗剪.words.json> <期号> [--out PATH] [--force] [--eval 手填表.json]
      默认写 src/<期号>/starts.json；那里已有一张不一样的表（多半手改过）就不写，要覆盖加 --force，或用 --out 写到别处
      （make_timeline.py 生成的空表不算）。
      打印「id | 时间 | 置信度 | 转写开头」，置信度低的列成「要手对」：对着粗剪逐条听一遍再改表。
      --eval：和一张手填的表逐条比，打印每条误差、中位数、95 分位。

规矩（同 AI07 手填）：要点起点 = 这条要点开头那句话第一个字开口（句间停顿结束处）再提前 0.1 秒；
N.0 = 上一章最后一个字说完；end = 最后一个字说完；0.1 = 第一个字。标了 ⊘跳过 的、对不上像是没讲的要点，取下一条的时间。

做法：
  1. 逐字转写按标点、≥ 0.25 s 的停顿、Whisper 分段切成小句。Whisper 原始逐字时间（transcribe.py 直出）把句间停顿算进了
     下一句的第一个字，开口按这个字的结尾往前推；按停顿校正过的（ep9–AI06 那种）直接用字的开始。
  2. 要点（去掉括号里的备注）和小句都拆成相邻两字、单字、数字、英文词，在转写里越少见分量越重。
  3. 动态规划把小句按顺序分给要点（能跳过要点，不能往回走），总分 = 小句和所属要点的重合 + 每次换要点的加分：
     那里停得久、前面是句号、是 Whisper 新分段、新要点开头十个字在这句开头说了；跨章处再按停顿长短加分。
  4. 起点吸到句首：新要点前面用逗号连着一小段和上一条不沾边的垫话（「最终我的总结是，」），从这句开头算。
     每章第一句要是在念章标题（和章标题比和第一条要点重合得多），那句归章节卡，第一条从下一句算。
  5. 置信度：这条的起点挪到 1 秒以外最好的位置，总分要掉多少（掉得少 = 前后几句都像），开头几个字没对上再打折。
"""
import json, math, os, re, sys, unicodedata

import numpy as np

from card import parse_card, plain
from common import FPS, ROOT, write_json

LEAD = 0.1              # 起点比开口早 0.1 秒
PAUSE = 0.25            # 词间停顿 ≥ 这么长就断句
STRONG = "。！？!?…"
WEAK = "，,、；;：:—"
LOW = 0.5               # 置信度低于这个列进「要手对」
FAR = 1.0               # 算置信度时，「另一个起点」至少离开这么远（秒）

# 动态规划的分量（在 6 期手填表上调的）
W_UNI, W_NUM, W_LAT = 0.25, 2.0, 1.5     # 单字 / 数字 / 英文词相对两字组的分量
B_SWITCH = -3.0         # 换一次要点的底价
B_PAUSE = 6.0           # 换要点处每秒停顿（封顶 1 秒）
B_STRONG, B_WEAK, B_SEG = 2.0, 0.5, 2.0   # 上一句末尾是句号 / 逗号，Whisper 新分段
B_HEAD = 14.0           # 新要点开头几个字对上的满分
B_CHAPTER = 10.0        # 跨章处每秒停顿（封顶 1.5 秒）
P_SKIP = 8.0            # 跳过一条要点
MAX_SKIP = 3
HEAD_TOK = 10           # 要点开头取几个字
SLACK = 4               # 要点开头前面可以多出几个字（「而」「那么」「其实」）还算开头对上
LEADIN = 12             # 起点吸到句首：前面那段垫话（「最终我的总结是，」）最多几个字
HARD_GAP = 0.6          # 词间停顿 ≥ 这么长，算新的一句
TAU = 8.0               # 总分差 → 置信度
RAW_END = 0.12          # Whisper 原始时间里，停顿前最后一个字的结束偏早这么多

TOK = re.compile(r"\d+(?:\.\d+)?%?|[a-z]+|[\u4e00-\u9fff]")


def tokens(text):
    """→ 字 / 数字 / 英文词的序列（全角转半角、小写、千分位逗号去掉）"""
    text = unicodedata.normalize("NFKC", text).lower()
    return TOK.findall(re.sub(r"(?<=\d),(?=\d{3})", "", text))


def kind(t):
    return "n" if t[0].isdigit() else "l" if t[0].isascii() else "c"


def grams(toks):
    """→ {特征: 类别分量}：相邻两个 token、数字、英文词、单字"""
    g = {}
    for a, b in zip(toks, toks[1:]): g[(a, b)] = 1.0
    for t in toks:
        k = kind(t)
        g[(t,)] = W_NUM if k == "n" else W_LAT if k == "l" else W_UNI
    return g


def clean_point(text):
    """要点正文：去 markdown、★、括号里的备注（录制提示、成片说成…）、⊘跳过"""
    text = plain(text).replace("⊘跳过", "")
    return re.sub(r"（[^）]*）|\([^)]*\)", "", text)


def skipped(p):
    return "⊘跳过" in p["text"]


def flat_words(words_data):
    """words.json → 按时间排的字 [{word, start, end, seg（第几个 Whisper 分段）}]"""
    out = []
    for si, seg in enumerate(words_data["segments"]):
        for w in seg.get("words") or []:
            if w["end"] < w["start"] or not w["word"].strip(): continue
            out.append({"word": w["word"], "start": float(w["start"]), "end": float(w["end"]), "seg": si})
    if not out: sys.exit("words.json 里没有逐字时间")
    return out


def raw_whisper(words):
    """Whisper 原始逐字时间：句间停顿大多被并进下一句的第一个字（词间停顿 ≥0.25 s 每分钟不到 6 处）"""
    gaps = sum(1 for a, b in zip(words, words[1:]) if b["start"] - a["end"] >= PAUSE)
    return gaps / max(1e-9, (words[-1]["end"] - words[0]["start"]) / 60) < 6


def onset(words, i, raw):
    """第 i 个字开口的时间。Whisper 原始时间里，句首字前面的停顿（< 0.5 s 时）被算进了这个字：开口取它结束前 0.06 秒"""
    w = words[i]
    if raw and i and w["start"] - words[i - 1]["end"] < 0.5:
        return max(w["start"], w["end"] - 0.06)
    return w["start"]


def make_units(words, raw):
    """→ 小句列表：{i0, i1（含）, toks, start（开口）, end, pause（前面停了多久）, strong / weak（上一句末尾的标点）, seg（Whisper 新分段）}"""
    def tail(i):                       # 第 i 个字末尾的标点；「85.」+「7」是小数点
        t = words[i]["word"].rstrip()[-1:]
        return "" if t == "." and i + 1 < len(words) and words[i + 1]["word"].lstrip()[:1].isdigit() else t

    cuts = [i + 1 for i in range(len(words) - 1)
            if tail(i) and tail(i) in STRONG + WEAK + "." or words[i + 1]["start"] - words[i]["end"] >= PAUSE
            or words[i + 1]["seg"] != words[i]["seg"]]
    units, a = [], 0
    for b in cuts + [len(words)]:
        prev = tail(a - 1) if a else ""
        units.append({"i0": a, "i1": b - 1, "toks": tokens("".join(words[k]["word"] for k in range(a, b))),
                      "start": onset(words, a, raw), "end": words[b - 1]["end"],
                      "pause": words[a]["start"] - words[a - 1]["end"] if a else 9.0,
                      "strong": bool(prev) and prev in STRONG + ".", "weak": bool(prev) and prev in WEAK,
                      "seg": bool(a) and words[a]["seg"] != words[a - 1]["seg"]})
        a = b
    return [u for u in units if u["toks"]] or units


def hard(unit, raw):
    """小句是不是一句话的开头：前面是句号 / 问号，或者停得够久；Whisper 原始转写里新分段也算。
    按停顿切句后逐句转写的那种（ep9–AI06），分段只说明录的时候这里停过，上一段末尾是逗号就还是同一句"""
    return unit["strong"] or unit["pause"] >= HARD_GAP or (raw and unit["seg"])


def scores(units, content):
    """→ S[u, k]：小句 u 里和要点 k 重合的特征分量；H[u, k]：要点 k 开头几个字在从小句 u 起的那十几个字里对上的比例；
    wt[u]：小句 u 的特征总分量；pw[k]：要点 k 的特征总分量"""
    M, K = len(units), len(content)
    ug = [grams(u["toks"]) for u in units]
    df = {}
    for g in ug:
        for x in g: df[x] = df.get(x, 0) + 1
    w = lambda x, f: f * math.log((M + 1) / (df.get(x, 0) + 0.5))     # 在转写里越少见越重
    texts = [clean_point(p["text"]) for p in content]
    pg = [grams(tokens(t)) for t in texts]
    S = np.array([[sum(w(x, f) for x, f in g.items() if x in pg[k]) for k in range(K)] for g in ug])
    wt = np.array([sum(w(x, f) for x, f in g.items()) for g in ug])
    pw = np.array([sum(w(x, f) for x, f in g.items()) for g in pg])
    heads = []
    for t in texts:
        cands = [t]
        m = re.match(r"\s*[^：:，,。]{1,6}[：:]", t)     # 「落点：」「栏目句照说：」这类标签不一定念
        if m: cands.append(t[m.end():])
        hs = [grams(tokens(c)[:HEAD_TOK]) for c in cands if tokens(c)]
        heads.append([(hg, sum(w(x, f) for x, f in hg.items())) for hg in hs])
    H = np.zeros((M, K))
    for u in range(M):
        win = []
        for v in range(u, M):
            win += units[v]["toks"]
            if len(win) >= HEAD_TOK + SLACK: break
        wg = grams(win[:HEAD_TOK + SLACK])
        for k, hs in enumerate(heads):
            H[u, k] = max([sum(w(x, f) for x, f in hg.items() if x in wg) / tot for hg, tot in hs if tot > 0] or [0.0])
    return S, H, wt, pw


def transitions(units, content, H):
    """T[u, k]：小句 u 是要点 k 第一句的加分（停顿、标点、分段、开头对上；每章第一条再按停顿长短加分）"""
    gap = np.array([min(u["pause"], 1.0) for u in units])
    lgap = np.array([min(u["pause"], 1.5) for u in units])
    flag = lambda key: np.array([float(u[key]) for u in units])
    base = B_SWITCH + B_PAUSE * gap + B_STRONG * flag("strong") + B_WEAK * flag("weak") + B_SEG * flag("seg")
    chap = np.array([k > 0 and content[k]["chapter"] != content[k - 1]["chapter"] for k in range(len(content))])
    return base[:, None] + B_HEAD * H + np.where(chap[None, :], B_CHAPTER * lgap[:, None], 0.0)


def best_path(S, T):
    """小句按顺序分给要点（path 不减，一次最多跳过 MAX_SKIP 条）→ (path, A)；A[u, k] = 要点 k 从小句 u 开始时能拿到的最高总分"""
    M, K = S.shape
    NEG = -1e18
    hops = range(1, min(MAX_SKIP + 2, K))

    def jump(row, back):           # 从要点 j 换到 j + s，跳过的 s - 1 条每条扣 P_SKIP
        out = np.full(K, NEG)
        for s in hops:
            if back: out[:-s] = np.maximum(out[:-s], row[s:] - P_SKIP * (s - 1))
            else: out[s:] = np.maximum(out[s:], row[:-s] - P_SKIP * (s - 1))
        return out

    tail = P_SKIP * (K - 1 - np.arange(K))      # 结尾没讲到的要点也算跳过
    D = np.full((M, K), NEG)                     # 小句 0..u 分完、u 归要点 k 的最高分
    D[0, 0] = S[0, 0]
    for u in range(1, M):
        D[u] = S[u] + np.maximum(D[u - 1], jump(D[u - 1], False) + T[u])
    E = np.full((M, K), NEG)                     # 小句 u 归要点 k 时 u..末尾的最高分
    E[M - 1] = S[M - 1] - tail
    for u in range(M - 2, -1, -1):
        E[u] = S[u] + np.maximum(E[u + 1], jump(E[u + 1] + T[u + 1], True))
    A = np.full((M, K), NEG)
    A[0, 0] = E[0, 0]
    for u in range(1, M):
        A[u] = jump(D[u - 1], False) + T[u] + E[u]
    path = [0] * M
    k = int(np.argmax(D[M - 1] - tail))
    for u in range(M - 1, 0, -1):
        path[u] = k
        best_j, best_v = k, D[u - 1, k]
        for s in hops:
            if s > k: break
            v = D[u - 1, k - s] - P_SKIP * (s - 1) + T[u, k]
            if v > best_v: best_j, best_v = k - s, v
        k = best_j
    return path, A


def snap_leadin(path, units, S, wt, raw):
    """起点吸到句首：新要点前面用逗号连着一小段垫话（「最终我的总结是，」「正常人看到这则新闻，」），
    垫话和上一条要点几乎不沾边、加起来不超过 LEADIN 个字，就从这句开头算。→ ({要点: 第一句}, {要点: 动态规划原本选的第一句})"""
    first = {}
    for u, k in enumerate(path): first.setdefault(k, u)
    picked = dict(first)
    for k in sorted(first):
        u, n = first[k], 0
        while k and u > 0 and not hard(units[u], raw):
            v, j = u - 1, path[u - 1]
            n += len(units[v]["toks"])
            if first.get(j) == v or n > LEADIN or S[v, j] > 0.25 * wt[v]: break
            u = v
        if u != first[k] and hard(units[u], raw):
            for v in range(u, first[k]): path[v] = k
            first[k] = u
    return first, picked


def spoken_titles(first, path, content, S, St, tw):
    """每章第一句要是在念章标题（「那么我们现在究竟该做些什么呢」对「现在该攒什么」：章标题对上了三成以上，
    而且和章标题比和这一条重合得多），那句归章节卡，这一章第一条从下一句算。
    St[u, c]：小句 u 和第 c 章标题的重合，tw[c]：第 c 章标题的特征总分量。→ {章: 章标题那句}"""
    said = {}
    for k in sorted(first):
        ch, u = content[k]["chapter"], first[k]
        if not k or ch == content[k - 1]["chapter"] or u + 1 >= len(path) or path[u + 1] != k: continue
        if St[u, ch] > S[u, k] and St[u, ch] >= 0.3 * tw[ch]:
            said[ch], first[k] = u, u + 1
    return said


def align(points, words_data):
    """讲稿卡要点（card.parse_card 的结果）+ words.json 的内容 → (starts, conf, snippet)
    starts {id: 秒}（含 "end"），conf {id: 0..1}，snippet {id: 转写里这条开头的几个字}；顺序和讲稿卡一样"""
    words = flat_words(words_data)
    raw = raw_whisper(words)
    units = make_units(words, raw)
    M = len(units)
    content = [p for p in points if p["n"] and not skipped(p)]
    titles = [p for p in points if not p["n"]]
    K = len(content)
    if not K: sys.exit("讲稿卡里没有能对的要点")
    S, H, wt, pw = scores(units, content + titles)
    St, tw = np.zeros((M, len(points))), np.zeros(len(points))       # 按章号排，章号不会多过要点数
    for j, p in enumerate(titles): St[:, p["chapter"]], tw[p["chapter"]] = S[:, K + j], pw[K + j]
    S, H = S[:, :K], H[:, :K]
    path, A = best_path(S, transitions(units, content, H))
    first, picked = snap_leadin(path, units, S, wt, raw)
    said = spoken_titles(first, path, content, S, St, tw)
    pad = RAW_END if raw else 0.0
    t_end = words[-1]["end"] + pad

    def text_from(i, n=16): return "".join(w["word"] for w in words[i:i + n]).strip()[:n]

    def text_before(i, n=12): return "".join(w["word"] for w in words[max(0, i - n):i]).strip()[-n:]

    starts, conf, snippet = {}, {}, {}
    for k, u in first.items():
        pid = content[k]["id"]
        starts[pid] = max(0.0, (units[u]["start"] if k else words[0]["start"]) - LEAD)
        snippet[pid] = text_from(units[u]["i0"])
        if k == 0:
            conf[pid] = 1.0
            continue
        # 把起点挪到 FAR 秒以外（和动态规划原本选的、吸到句首后的都隔开）最好的位置，总分掉多少
        a, b = sorted((units[u]["start"], units[picked[k]]["start"]))
        alt = [A[v, k] for v in range(M) if not a - FAR <= units[v]["start"] <= b + FAR]
        margin = A[picked[k], k] - max(alt, default=-1e18)
        conf[pid] = round((1 - math.exp(-max(0.0, margin) / TAU)) * (0.5 + 0.5 * H[picked[k], k]), 2)
    for p in titles:                   # 章节卡 N.0：这一章第一句（念了章标题就是那句）之前那个字说完
        ks = [k for k in first if content[k]["chapter"] >= p["chapter"]]
        if not ks:
            starts[p["id"]], conf[p["id"]], snippet[p["id"]] = t_end, 0.0, ""
            continue
        k = min(ks)
        i0 = units[said.get(p["chapter"], first[k])]["i0"]
        starts[p["id"]] = min(words[i0 - 1]["end"] + pad, starts[content[k]["id"]])
        conf[p["id"]], snippet[p["id"]] = conf[content[k]["id"]], text_before(i0)
    starts["end"], conf["end"], snippet["end"] = t_end, 1.0, text_before(len(words))
    ids = [p["id"] for p in points] + ["end"]
    for n in range(len(ids) - 2, -1, -1):  # 没讲的要点：和下一条一样的时间（讲稿卡最后一条也没讲，就比 end 早一帧）
        i = ids[n]
        if i in starts: continue
        starts[i] = starts[ids[n + 1]] if ids[n + 1] != "end" else t_end - 1 / FPS
        mark = skipped(next(p for p in points if p["id"] == i))
        conf[i], snippet[i] = (1.0, "（⊘跳过）") if mark else (0.2, "（像是没讲）")
    return ({i: round(starts[i], 3) for i in ids}, {i: float(conf[i]) for i in ids}, {i: snippet[i] for i in ids})


def fmt(t):
    cs = int(round(t * 100))
    return f"{cs // 6000:02d}:{cs % 6000 / 100:05.2f}"


def seconds(v):
    """秒数或 mm:ss.s → 秒"""
    if isinstance(v, (int, float)): return float(v)
    s = 0.0
    try:
        for part in str(v).strip().split(":"): s = s * 60 + float(part)
    except ValueError:
        sys.exit(f"起点表里的时间「{v}」看不懂，写秒数或 mm:ss.s")
    return s


def pct(xs, q):
    xs = sorted(xs)
    if not xs: return float("nan")
    r = q * (len(xs) - 1)
    lo = int(math.floor(r))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (r - lo)


def args():
    pos, opts, i = [], {}, 1
    while i < len(sys.argv):
        a = sys.argv[i]
        if a in ("--out", "--eval"):
            if i + 1 >= len(sys.argv): sys.exit(f"{a} 后面要跟值")
            opts[a], i = sys.argv[i + 1], i + 2
        elif a == "--force": opts[a], i = True, i + 1
        elif a.startswith("--"): sys.exit(f"不认识的参数 {a}\n{__doc__}")
        else: pos.append(a); i += 1
    if len(pos) != 3: sys.exit(__doc__)
    return pos, opts


def main():
    (card, words_path, ep), opts = args()
    points = parse_card(card)
    data = json.load(open(words_path, encoding="utf-8"))
    starts, conf, snippet = align(points, data)
    raw = raw_whisper(flat_words(data))
    print("逐字时间：" + ("Whisper 原始（句首字连着前面的停顿，开口按字尾往前推）" if raw else "按停顿校正过（句首字的开始就是开口）"))
    print(f"{'id':5} | {'时间':6} | 置信度 | 转写开头")
    for i, t in starts.items():
        print(f"{i:5} | {fmt(t):8} | {conf[i]:6.2f} | {snippet[i]}")
    low = [i for i in starts if conf[i] < LOW]
    print(f"要手对（置信度 < {LOW}）：" + ("、".join(low) if low else "没有"))
    if opts.get("--eval"):
        gold = {k: seconds(v) for k, v in json.load(open(opts["--eval"], encoding="utf-8")).items() if v not in (None, "")}
        errs = {i: starts[i] - gold[i] for i in starts if i in gold}
        if not errs: sys.exit(f"{opts['--eval']} 里没有和讲稿卡对得上的 id")
        print(f"\n和 {opts['--eval']} 比（自动 − 手填，秒）：")
        for i, e in errs.items():
            print(f"  {i:5} {e:+7.2f}" + ("  ← 要手对" if conf[i] < LOW else ""))
        a = [abs(e) for e in errs.values()]
        big = [i for i, e in errs.items() if abs(e) > 1.5]
        print(f"{len(a)} 条：误差中位数 {pct(a, .5):.2f} s，95 分位 {pct(a, .95):.2f} s，最大 {max(a):.2f} s；"
              f"误差 > 1.5 s 的 {len(big)} 条" + (f"，其中 {sum(conf[i] < LOW for i in big)} 条在「要手对」里" if big else ""))
    out = opts.get("--out") or f"{ROOT}/src/{ep}/starts.json"
    table = {i: fmt(t) for i, t in starts.items()}
    if os.path.exists(out):
        old = json.load(open(out, encoding="utf-8"))
        filled = {k: v for k, v in old.items() if v not in (None, "")}     # make_timeline 生成的空表不算
        diff = sorted(set(filled) ^ set(table)) + [k for k in table if k in filled and abs(seconds(filled[k]) - starts[k]) > 0.01]
        if filled and not diff:
            print(f"\n{out} 和这次的一样，没动"); return
        if filled and not opts.get("--force"):
            sys.exit(f"\n{out} 已经有一张不一样的起点表（可能手改过：{'、'.join(diff[:8])}{' …' if len(diff) > 8 else ''} 不同），没覆盖。"
                     "要覆盖加 --force，或用 --out 写到别处")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    write_json(out, table, indent=1)
    print(f"\n已写 {out}：建议稿，「要手对」那几条对着粗剪听一遍再改")


if __name__ == "__main__":
    main()
