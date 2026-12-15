"""从 words.json（加源音频）提议剪点，写成可手改的 Markdown 表。

用法: python scripts/propose_cuts.py <words.json> [--audio 媒体 | --no-audio] [--seams 01:34.8,05:05.5 | --no-seams]
      [--pause 0.70] [--clause-pause 0.55] [--window 20] [--similarity 0.67] [--out 剪切清单.md] [--merge]

规则（按 ep9–ep11、AI04–AI07 七期定稿清单校准，参数说明见 README §3）：
- 停顿按音频能量量（16kHz、20ms RMS、10ms 步长，低于 -45 dBFS 算静音）：句末停顿 > 0.70s 压到 0.35s，逗号 / 句内停顿 > 0.55s 压到 0.25s；
  两段静音中间夹的一下短响（≤ 0.25s、没有字）并进停顿一起量。音频默认取 words.json 里的 media（相对 words.json 所在文件夹），
  找不到就用同文件夹同名的 mp4；都没有就退回逐字空隙，表头注明「未用音频」。
- 重说：按标点 / 段 / 静音 ≥ 0.45s 切成短句；20s 内、中间夹字 ≤ 12 的后一句开头和这句的前缀相似度 ≥ 0.67（2–3 字的残句要完整是后一句的前缀）
  就删这一遍，留最后一遍；几遍连说合成一块；接点两边各留约 0.17s。
- 片头：第一个有效字前留 0.20s；片尾：最后一个字说完留 0.90s；章间：段落接缝（同步报告.json 各段时长累加）两边，上一章说完留 0.70s、
  下一章开口前留 0.50s，接缝之间的试音、杂音、第一遍起头一起删。
- 闲话（喂喂喂、别笑、卧槽……对镜头外说的）整句删；垫字只认单独成词的 呃 / 嗯 / 啊 / 哦 / 诶 / 唉。
- Whisper 在静音 / 杂音里的幻觉句（请不吝点赞、感谢观看……）先去掉。
- 拿不准的在行里标出、表后「拿不准」一节单列：U1 相似度 0.55–0.67、U2 遍间数字不同、U3 20–60s 外的整句重复（默认留）、
  U4 句内不静音的气口（默认压到 0.1s）、U5 剪点不在静音里、U6 单字拖长 > 0.7s、U7 孤立短片段 / 接缝附近一起删掉的话。

表里 `处理` 列默认 `删`；人工改成 `留` 就不剪，也可以直接改 开始/结束 时间（mm:ss.sss 或纯秒）。
清单头部写 `状态: 草稿`，cut.py 剪完改成 `状态: 已执行（成片 mm:ss.sss）`。
目标清单已存在时不覆盖（里面可能有手改）：新提议写到 `<名>.new.md`；
`--merge` 把已有清单里没有的新提议插进原清单，原有的行（手改的处理、时间、手加的行）和表头说明一字不动。
用了音频时剪点已经按能量留好余量，cut.py 加 `--snap 0 --margin 0` 执行；没音频时用 cut.py 默认的吸附。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from bisect import bisect_left, bisect_right
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import cutlist_cells, ensure_venv, fmt_time, load_json, parse_time, read_audio, set_status, write_text  # noqa: E402

# ---------------------------------------------------------------- 参数（数值来历见校准报告：每条规则对着七期定稿量出来的）
CLAUSE_END = "。？！；?!;，,、…:："   # 不含 "."：19.95 这类小数会被拆成两个词
SENT_END = "。？！?!；;…"
PUNCT_RE = re.compile(r"[\s。？！；，,.、…:：\"'“”‘’（）()《》<>\[\]【】—\-~～!?]+")
CJK_RE = re.compile(r"^[\u4e00-\u9fff]$")
FILLERS_ALWAYS = {"呃", "嗯", "啊", "哦", "诶", "唉", "呐", "嗯嗯", "呃呃"}
FILLERS_IF_PAUSED = {"那个", "就是", "然后", "这个", "对"}
ASIDE_RE = re.compile(r"喂{2,}|别笑|突然笑|笑一下|笑什么|卧槽|怎么读|叫什么来着|往下滑|播放|剪进去|这段没|不要玩了|等会儿|不用动|一段一段"
                      r"|诶呀|哎呀|对对对|怎么感觉|感觉不对|感觉不过|说错了|重来|再来一遍|重新来|重新说")
ASIDE_WHOLE_RE = re.compile(r"^(?:喂+|[Oo][Kk]|对)+$")
META_RE = re.compile(r"落点|只说一次|^栏目$|^钩子$|^金句$")   # 讲稿卡上的结构标签被照着念出来
HALLU_RE = re.compile(r"请不吝点赞|订阅转发|打赏支持|明镜|点点栏目|字幕志愿者|MING ?PAO|以下的句子|^(?:感谢|谢谢)(?:观看|大家|收看)$|^字幕由|^Amara")
# 比相似度前把转写常混的字归一：同音字（它/他、的/地/得、涨/长……）和中文数字（二十 → 2十）
HOMOPHONES = str.maketrans("它她地得作象涨帐零一二两三四五六七八九", "他他的的做像长账01223456789")

SR = 16000
FRAME = 0.02          # RMS 窗
HOP = 0.01            # 步长
SIL_DB = -45.0        # 低于这个算静音
SLACK = 0.3           # 逐字时间不准：找两个字之间的静音时两边各放宽这么多

PAUSE_MIN = 0.70      # 句末停顿超过这么多就压
PAUSE_KEEP = 0.35     # 压完留这么多（两边各一半）
CLAUSE_PAUSE_MIN = 0.55  # 逗号 / 句内停顿
CLAUSE_KEEP = 0.25
BURST_MAX = 0.25      # 两段静音中间夹的短响不超过这么长就并进停顿
BURST_SIDE = 0.30     # 并的时候前面那段静音至少有这么长（清辅音成阻间隙仅 0.05–0.15s，不把后面的韵母并进停顿）
BURST_WORD_TAIL = 0.12  # 词跨过短响且在右侧静音后剩余不足这么多 → 该短响本身就是这个字，不并
STRETCH_SIL_MIN = 0.45  # 跨静音拖长字判定：静音至少这么长
STRETCH_AFTER_MIN = 0.45  # 静音后单字仍拖着至少这么长的有声语音 → 疑似吞了重说起头

HEAD_LEAD = 0.20      # 片头：第一个字前留
TAIL_KEEP = 0.90      # 片尾：最后一个字后留
CH_BEFORE = 0.70      # 章间：上一章说完留
CH_AFTER = 0.50       # 章间：下一章开口前留

UNIT_GAP = 0.45       # 词间静音到这么长就另起一个短句
RETAKE_WINDOW = 20.0  # 重说：后一遍开口离这一遍说完不超过
MAX_BETWEEN = 12      # 重说：两遍之间夹的字数
SIM_AUTO = 0.67       # 前缀相似度到这个就自动删
SIM_BAND = 0.55       # 到这个只算拿不准（U1）
LONG_SIM = 0.90       # 窗口外的整句重复（U3）
LONG_WINDOW = 60.0
JOIN_BEFORE = 0.17    # 接点：删除段前面留
JOIN_AFTER = 0.18     # 接点：删除段后面（留下那遍开口前）留

BREATH_DB = -30.0     # 气口 / 拖音：低于这个、又大半高于 SIL_DB
BREATH_MIN = 0.45
LONG_CHAR = 0.70      # 单字时长超过这么多列出来（U6）
SPLICE_TOL = 0.15     # 剪点 ±这么多内没有静音算硬切（U5）
SPLICE_SIL = 0.06

PRIORITY = {"片头": 0, "片尾": 0, "章间": 0, "重说": 1, "残句": 1, "闲话": 1, "提示词": 1, "垫字": 2, "气口": 2, "停顿": 3}
RETAKE_TYPES = {"重说", "残句", "闲话", "提示词", "垫字"}
NUM_RE = re.compile(r"\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万亿]{2,}")
UNIT_RE = re.compile(r"美元|美分|美金|块钱|块|元")


# ---------------------------------------------------------------- 文本
def norm(text: str) -> str:
    return PUNCT_RE.sub("", text).translate(HOMOPHONES)


def is_hallucination(text: str) -> bool:
    n = norm(text)
    return len(n) <= 30 and bool(HALLU_RE.search(n))


def flat_words(data: dict) -> tuple[list[dict], list[str]]:
    """全部词（带所属段 id），按开口时间排好（手工拼的 words.json 段落可能乱序）；
    Whisper 在静音 / 杂音里幻觉出来的整句去掉。返回 (词, 去掉的句子)。"""
    words, dropped = [], []
    for s in data["segments"]:
        if is_hallucination(s.get("text", "")):
            dropped.append(s.get("text", "").strip())
            continue
        words += [{**w, "seg": s["id"]} for w in s.get("words", [])]
    words.sort(key=lambda w: (w["start"], w["end"]))
    return words, dropped


def ends_sentence(text: str) -> bool:
    return text.strip()[-1:] in SENT_END


def prefix_ratio(a: str, b: str) -> float:
    """a 和 b 开头同样长的一截有多像。"""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b[:len(a)], autojunk=False).ratio()


def common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


# ---------------------------------------------------------------- 音频：静音段
def load_audio(path: Path | str):
    """源音频 → (每 10ms 一帧的 RMS dB, 音频时长)。"""
    import numpy as np
    x = read_audio(path, SR)
    n, h = int(SR * FRAME), int(SR * HOP)
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    cs = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    starts = np.arange(0, len(x) - n + 1, h)
    db = 10 * np.log10((cs[starts + n] - cs[starts]) / n + 1e-12)
    return db, len(x) / SR


def runs_below(db, thr: float, min_len: float) -> list[tuple[float, float]]:
    """db 里连续低于 thr 的段 [(起, 止)]，短于 min_len 的不要。时间 = 帧号 × HOP。"""
    import numpy as np
    quiet = np.concatenate([[0], (db < thr).astype(np.int8), [0]])
    d = np.diff(quiet)
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    return [(s * HOP, e * HOP) for s, e in zip(starts, ends) if (e - s) * HOP >= min_len - 1e-9]


class Silence:
    """源音频的静音段，给停顿、剪点余量、接缝用。runs 按起点排好、互不重叠。"""

    def __init__(self, runs: list[tuple[float, float]], duration: float, db=None):
        self.runs = sorted(runs)
        self.starts = [a for a, _ in self.runs]
        self.duration = duration
        self.db = db

    @classmethod
    def from_media(cls, path: Path | str) -> "Silence":
        db, dur = load_audio(path)
        return cls(runs_below(db, SIL_DB, 0.05), dur, db)

    def overlapping(self, lo: float, hi: float) -> list[tuple[float, float]]:
        """和 (lo, hi) 有重叠的静音段。"""
        k = bisect_right(self.starts, hi) - 1
        out = []
        while k >= 0 and self.runs[k][1] > lo:
            out.append(self.runs[k])
            k -= 1
        return out[::-1]


def gap_bounds(sil: Silence | None, prev: dict, nxt: dict, prefer: str = "longest") -> tuple[float, float]:
    """两个字之间那段静音的起止：在 [prev.end−SLACK, nxt.start+SLACK]（不越过两个字各自的中点）里找静音段
    ——逐字时间会差 0.3s 上下。prefer：longest = 最长的那段（量空档用）；first / last = 紧挨着前一个字 / 后一个字的那段
    （剪点用：两个字之间夹着一声笑、一下杂音时，剪点要落在挨着留下来的话的那段静音里，把杂音一起删掉）。
    没有音频或中间根本没静音就用逐字空隙（两个字重叠时退化成一个点）。"""
    prev_end, next_start = prev["end"], nxt["start"]
    lo = max(prev_end - SLACK, word_mid(prev))
    hi = min(next_start + SLACK, word_mid(nxt))
    cands = []
    if sil is not None and hi > lo:
        for a, b in sil.overlapping(lo, hi):
            a2, b2 = max(a, lo), min(b, hi)
            if b2 > a2:
                cands.append((b2 - a2, a2, b2))
    if cands:
        solid = [c for c in cands if c[0] >= 0.12] or cands
        if prefer == "first":
            _, a, b = min(solid, key=lambda c: c[1])
        elif prefer == "last":
            _, a, b = max(solid, key=lambda c: c[2])
        else:
            _, a, b = max(cands)
        return a, b
    if next_start > prev_end:
        return prev_end, next_start
    m = (prev_end + next_start) / 2
    return m, m


def cut_start(sil: Silence | None, words: list[dict], idx: int) -> float:
    """删除段起点：idx 是要删的第一个字；从前一个字说完后紧接着的那段静音里起剪，给前面的话留 JOIN_BEFORE。"""
    if idx <= 0:
        return max(0.0, words[0]["start"] - 0.05)
    a, b = gap_bounds(sil, words[idx - 1], words[idx], "first")
    return a + JOIN_BEFORE if b - a >= JOIN_BEFORE + JOIN_AFTER else (a + b) / 2


def cut_end(sil: Silence | None, words: list[dict], idx: int) -> float:
    """删除段终点：idx 是留下的第一个字；在它开口前紧挨着的那段静音里收，给它开口前留 JOIN_AFTER。"""
    if idx <= 0:
        return max(0.0, words[0]["start"] - 0.05)
    a, b = gap_bounds(sil, words[idx - 1], words[idx], "last")
    return b - JOIN_AFTER if b - a >= JOIN_BEFORE + JOIN_AFTER else (a + b) / 2


def speech_end(sil: Silence | None, t: float) -> float:
    """逐字时间 t 附近真正说完的时刻：紧接着那段 ≥ 0.2s 的静音的起点；找不到就 t。"""
    if sil is None:
        return t
    for a, b in sil.overlapping(t - 0.35, t + 0.5):
        if b - a >= 0.2 and t - 0.35 <= a <= t + 0.5:
            return a
    return t


def speech_start(sil: Silence | None, t: float) -> float:
    """逐字时间 t 附近真正开口的时刻：前面那段 ≥ 0.2s 的静音的终点；找不到就 t。"""
    if sil is None:
        return t
    for a, b in reversed(sil.overlapping(t - 0.5, t + 0.35)):
        if b - a >= 0.2 and t - 0.5 <= b <= t + 0.35:
            return b
    return t


def voiced_duration(db, a: float, b: float) -> float:
    """db 能量轨在 [a, b) 内高于静音阈值的总时长（秒）。"""
    if db is None or b <= a:
        return 0.0
    import numpy as np
    i0, i1 = max(0, int(a / HOP)), min(len(db), int(b / HOP))
    if i1 <= i0:
        return 0.0
    return float(np.sum(db[i0:i1] >= SIL_DB) * HOP)


def repair_words_with_silence(words: list[dict], sil: Silence | None) -> tuple[list[dict], list[dict]]:
    """按音频能量修正 Whisper 跨长静音的两类典型时间戳错位（不修改入参列表）：
    1. 跨静音拖长字：词的 start 落进前一段 ≥ 0.35s 的静音里（静音前无实声）→ 把 start 贴回静音结束（真正开口处）；
       若原时长 ≥ LONG_CHAR 且静音 ≥ STRETCH_SIL_MIN、静音后单字仍有 ≥ STRETCH_AFTER_MIN 的有声语音，记为疑似吞重说异常。
    2. 静音前幻影首字：1–2 字的词大半落进随后的 ≥ 0.45s 静音里、自身几乎无有声能量（≤ 0.10s，或紧贴前词尾且 ≤ 0.15s / ≤ 30%），
       实为停顿后下一句的开头字 → 挪回静音后、下一词之前（同时归入下一词的 seg），避免误拆短句与误报 U7。
    返回 (修正后的词列表, 疑似吞重说异常列表)。"""
    if sil is None or sil.db is None or not words:
        return words, []
    out = [dict(w) for w in words]
    stretched: list[dict] = []

    # 1. 跨静音起头拉长字：把 start 贴到静音结束；记录静音后仍有异常长有声段的词
    for i, w in enumerate(out):
        orig_s, orig_e = w["start"], w["end"]
        orig_dur = orig_e - orig_s
        sils = [(a, b) for a, b in sil.overlapping(orig_s - 0.05, orig_e)
                if b - a >= 0.35 and orig_s < b < orig_e]
        if not sils:
            continue
        sa, sb = max(sils, key=lambda r: min(r[1], orig_e) - max(r[0], orig_s))
        if sb - orig_s >= 0.15 and orig_e - sb >= 0.12 and voiced_duration(sil.db, orig_s, sa) <= 0.12:
            w["start"] = round(sb, 3)
            after_v = voiced_duration(sil.db, sb, orig_e)
            nch = max(1, len(norm(w["word"])))
            if orig_dur >= LONG_CHAR and sb - sa >= STRETCH_SIL_MIN and after_v >= max(STRETCH_AFTER_MIN, 0.35 * nch):
                stretched.append({"idx": i, "sil": (sa, sb), "orig_start": orig_s, "orig_end": orig_e,
                                  "after_v": round(after_v, 3)})

    # 2. 停顿后句首字被 Whisper 往前拉进静音开头（从右往左修，支持连续两个字被拉）
    for i in range(len(out) - 2, -1, -1):
        w = out[i]
        nxt = out[i + 1]
        nch = len(norm(w["word"]))
        if nch == 0 or nch > 2 or ends_sentence(w["word"]):
            continue
        cov = [(a, b) for a, b in sil.overlapping(w["start"] - 0.05, max(w["end"] + 0.35, nxt["start"]))
               if a <= w["end"] + 0.05 and b >= w["end"] + 0.15 and b - a >= STRETCH_SIL_MIN]
        if not cov:
            continue
        sa, sb = cov[0]
        if nxt["start"] < sb - 0.15:
            continue
        if nxt["start"] - w["end"] < 0.40 and sb - w["start"] < STRETCH_SIL_MIN:
            continue
        dur = max(w["end"] - w["start"], 1e-6)
        in_sil = min(w["end"], sb) - max(w["start"], sa)
        vd = voiced_duration(sil.db, w["start"], w["end"])
        prev = out[i - 1] if i > 0 else None
        abut_prev = prev is not None and w["start"] <= prev["end"] + 0.02
        if in_sil < 0.25 or in_sil / dur < 0.55:
            continue
        if not (vd <= 0.10 or (vd <= 0.17 and abut_prev and vd / dur <= 0.30)):
            continue
        # 找 nxt["start"] 之前最近一段 ≥ 0.2s 静音的终点，作为下一句真正开口时刻
        before_sils = [b for a, b in sil.overlapping(nxt["start"] - 0.8, nxt["start"] + 0.05)
                       if b - a >= 0.2 and b <= nxt["start"] + 0.05]
        onset = before_sils[-1] if before_sils else nxt["start"]
        if onset >= nxt["start"] - 0.05:
            new_end = max(w["start"], nxt["start"] - 0.01)
            new_start = max(sa, new_end - 0.22)
        else:
            new_start = onset
            new_end = min(nxt["start"], onset + 0.35)
        w["start"] = round(new_start, 3)
        w["end"] = round(max(new_end, new_start + 0.05), 3)
        w["seg"] = nxt["seg"]

    return out, stretched


# ---------------------------------------------------------------- 词的查找
def word_mid(w: dict) -> float:
    return (w["start"] + w["end"]) / 2


def prev_word_index(words: list[dict], starts: list[float], t: float) -> int | None:
    """静音从 t 开始时正在说 / 刚说完的那个字：最后一个开口 < t 的字（按开口算，Whisper 的字尾常拖进静音里）。"""
    i = bisect_left(starts, t) - 1
    return i if i >= 0 else None


def next_word_index(words: list[dict], starts: list[float], t: float) -> int | None:
    """静音在 t 开始后第一个开口的字。"""
    i = bisect_right(starts, t)
    return i if i < len(words) else None


def spans_of(items: list[dict], types: set[str] | None = None) -> list[tuple[float, float]]:
    """要删的区间，合并成互不重叠、按起点排好的一串（inside() 用二分查，重叠的区间会漏判）。"""
    out: list[tuple[float, float]] = []
    for a, b in sorted((it["start"], it["end"]) for it in items
                       if (types is None or it["type"] in types) and it.get("action", "删") == "删"):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def inside(t: float, spans: list[tuple[float, float]]) -> bool:
    i = bisect_right([a for a, _ in spans], t) - 1
    return i >= 0 and spans[i][0] <= t <= spans[i][1]


def add_flag(it: dict, code: str, text: str) -> None:
    it.setdefault("flags", [])
    it.setdefault("unc", [])
    if code not in it["flags"]:
        it["flags"].append(code)
    it["unc"].append((code, text))


# ---------------------------------------------------------------- 短句
def units_of(words: list[dict], sil: Silence | None = None) -> list[dict]:
    """按标点、Whisper 段边界、≥ UNIT_GAP 的静音（没音频时按逐字空隙）切成短句，
    每句带 词下标范围、起止时间、文本、归一化文本。"""
    out, cur = [], []
    for i, w in enumerate(words):
        if cur:
            p = words[i - 1]
            a, b = gap_bounds(sil, p, w)
            if p["seg"] != w["seg"] or max(b - a, w["start"] - p["end"]) >= UNIT_GAP:
                out.append(cur)
                cur = []
        cur.append(i)
        if w["word"].strip()[-1:] in CLAUSE_END:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    res = []
    for idx in out:
        text = "".join(words[i]["word"] for i in idx)
        res.append({"idx": idx, "start": words[idx[0]]["start"], "end": words[idx[-1]]["end"],
                    "text": text.strip(), "norm": norm(text)})
    return res


def unit_at_char(units: list[dict], j: int, b: int) -> tuple[int, int]:
    """从第 j 句起连起来的文本第 b 个字落在哪一句、句内第几个字。"""
    k = j
    while k < len(units) - 1 and b >= len(units[k]["norm"]):
        b -= len(units[k]["norm"])
        k += 1
    return k, b


def text_from(units: list[dict], j: int, n: int) -> str:
    """从第 j 句起往后连起来的归一化文本，取 n 个字。"""
    s, k = "", j
    while k < len(units) and len(s) < n:
        s += units[k]["norm"]
        k += 1
    return s[:n]


def word_at_char(words: list[dict], unit: dict, k: int) -> int:
    """短句归一化文本第 k 个字落在哪个词上。"""
    cum = 0
    for idx in unit["idx"]:
        cum += len(norm(words[idx]["word"]))
        if cum > k:
            return idx
    return unit["idx"][-1]


def is_aside(u: dict) -> bool:
    n = u["norm"]
    return bool(n) and (bool(ASIDE_WHOLE_RE.match(n)) or (len(n) <= 12 and bool(ASIDE_RE.search(u["text"]))))


def unit_deleted(u: dict, words: list[dict], spans: list[tuple[float, float]]) -> bool:
    hit = sum(1 for i in u["idx"] if inside(word_mid(words[i]), spans))
    return hit * 2 >= len(u["idx"])


# ---------------------------------------------------------------- 重说 / 残句
def match_info(units: list[dict], i: int, j: int, similarity: float) -> dict:
    """第 i 句和第 j 句起的文本像不像：前缀相似度 rp、公共前缀 lcp、最长相同字块 blk；
    tail = 第 i 句尾巴上被重说的起头有几个字（「…签名从11.5」→「从11万」）；frag = 没说完的短句靠相同字块配上。"""
    ni = units[i]["norm"]
    tj = text_from(units, j, len(ni) + 12)
    lcp = common_prefix(ni, tj)
    rp = prefix_ratio(ni, tj)
    blk = SequenceMatcher(None, ni, tj, autojunk=False).find_longest_match(0, len(ni), 0, len(tj))
    tail = next((t for t in range(min(5, len(ni) - 3), 2, -1)
                 if SequenceMatcher(None, ni[-t:], tj[:t], autojunk=False).ratio() >= 0.75), 0)
    frag = (len(ni) <= 6 and not ends_sentence(units[i]["text"]) and blk.size >= max(3, 0.75 * len(ni))
            and blk.b < len(units[j]["norm"]))   # 字块得落在第 j 句自己里面，不能是更后面哪句碰巧有同样几个字
    plain = ((len(ni) >= 4 and rp >= similarity)
             or (lcp >= 4 and lcp >= 0.6 * len(ni))
             or (2 <= len(ni) <= 3 and lcp == len(ni) and len(tj) > len(ni)))
    auto = plain or tail >= 3 or frag
    band = (not auto) and len(ni) >= 4 and SIM_BAND <= rp < similarity
    return {"j": j, "lcp": lcp, "rp": rp, "tj": tj, "blk": blk, "auto": auto, "band": band, "tail": tail,
            "frag": frag and not plain and tail < 3, "tail_only": tail >= 3 and not plain}


def retake_match(units: list[dict], i: int, window: float, similarity: float) -> dict | None:
    """第 i 句后面最近的「又说了一遍」：开口离第 i 句说完 ≤ window，中间夹的整句（≥ 5 字、不是闲话）的字数 ≤ MAX_BETWEEN；
    短残片和闲话不算字数。先找自动删的（auto），没有再给拿不准的（band；边缘相似度只认中间没夹整句的）。"""
    band_hit, between = None, 0
    for j in range(i + 1, len(units)):
        if units[j]["start"] - units[i]["end"] > window:
            break
        if j > i + 1 and len(units[j - 1]["norm"]) >= 5 and not is_aside(units[j - 1]):
            between += len(units[j - 1]["norm"])
        if between > MAX_BETWEEN:
            break
        if is_aside(units[j]) or len(text_from(units, j, 2)) < 2:
            continue
        m = match_info(units, i, j, similarity)
        if m["tail_only"] and j != i + 1:
            continue   # 尾巴上的起头只认紧接着重来的那句：中间隔着别的话就不是
        if m["auto"]:
            return m
        if m["band"] and band_hit is None and between == 0:
            band_hit = m
    return band_hit


def resaid(units: list[dict], k: int, j: int) -> bool:
    """第 k 句的内容在第 j 句起的 8 句里有没有再说一遍：哪一句开头和它相似度 ≥ 0.6（词序换了也算），
    或连起来的文本里有一段和它相同的字块（≥ 60%，至少 3 字——它在留下那遍里可能是句中的一截）。
    几遍连说时它会出现在整块重说之后，所以往后多看几句。"""
    nk = units[k]["norm"]
    end = min(len(units), j + 8)
    if any(prefix_ratio(nk, text_from(units, m, len(nk) + 12)) >= 0.6 for m in range(j, end)):
        return True
    text = "".join(units[m]["norm"] for m in range(j, end))
    blk = SequenceMatcher(None, nk, text, autojunk=False).find_longest_match(0, len(nk), 0, len(text))
    return blk.size >= max(3, 0.6 * len(nk))


def settle_link(units: list[dict], i: int, m: dict) -> tuple[int, int, int | None]:
    """一条匹配落到实处：(留下那遍从哪一句开始 j, 句内偏移 off, 只删起头时删到哪一句 stop)。
    相同的字块不在后一句开头（lcp 为 0）→ 留下那遍其实从字块所在的字开始，前面粘着的残片一起删；
    两遍之间夹着一句 ≥ 5 字、没说完（不带句末标点）、后面也没再说一遍的话 → 那是正文的前半句（起头说到后半句才卡住，
    重来时从句首说起），不是一起重说的：只删第 i 句这个起头（删到那句话前面）。带句末标点的夹话多半是闲话、笑场，照样一起删。"""
    j, off = m["j"], 0
    ni = units[i]["norm"]
    if m["lcp"] == 0 and m["blk"].size >= 3:
        j, off = unit_at_char(units, j, m["blk"].b)
        if ni[:1] == units[j]["norm"][:1]:
            off = 0   # 开头同一个字、只是后面几个字不一样（像Anthropic / 像是Anthropic）：是同一句的变体，不是粘着的残片
    content = [k for k in range(i + 1, j)
               if len(units[k]["norm"]) >= 5 and not ends_sentence(units[k]["text"]) and not is_aside(units[k])
               and prefix_ratio(units[k]["norm"], ni) < 0.5 and prefix_ratio(ni, units[k]["norm"]) < 0.5]   # 中间的另一遍不算正文
    stop = content[0] if any(not resaid(units, k, j) for k in content) else None
    return j, off, stop


def retake_items(units: list[dict], words: list[dict], sil: Silence | None, window: float,
                 similarity: float) -> list[dict]:
    """删前面的遍、留最后一遍。几遍连说串成一块；前一句也是重说时块往前扩（两句一起重说而中间夹字超了上限）；
    匹配从句中间开始时剪点落到那个字（句内剪点，会标 U5）。"""
    items, consumed = [], set()
    i = 0
    while i < len(units):
        if i in consumed or len(units[i]["norm"]) < 2:
            i += 1
            continue
        m = retake_match(units, i, window, similarity)
        if m is None:
            i += 1
            continue
        j0, off, stop = settle_link(units, i, m)
        i0 = i
        if off == 0 and stop is None:
            while (i0 >= 1 and j0 >= i0 + 2 and (i0 - 1) not in consumed and len(units[i0 - 1]["norm"]) >= 2
                   and prefix_ratio(units[i0 - 1]["norm"], units[j0 - 1]["norm"]) >= 0.6):
                i0, j0 = i0 - 1, j0 - 1
            if i0 != i:
                m = match_info(units, i0, j0, similarity)
        links, cur = [m], j0
        if stop is not None:
            cur, off = stop, 0
        consumed.update(range(i0, cur))
        while stop is None:
            m2 = retake_match(units, cur, window, similarity)
            if m2 is None or not m2["auto"] or m2["frag"] or m2["tail_only"]:   # 弱匹配（残片、尾巴起头）不串链，各剪各的
                break
            j2, off2, stop2 = settle_link(units, cur, m2)
            if stop2 is not None:
                break
            consumed.update(range(cur, j2))
            links.append(m2)
            cur, off = j2, off2
        first = links[0]
        ni = units[i0]["norm"]
        start_idx = units[i0]["idx"][0]
        if i0 == i and first.get("tail"):
            start_idx = word_at_char(words, units[i0], len(ni) - first["tail"])   # 这句的尾巴才是起头，前面是正文
        elif i0 == i and first["lcp"] == 0 and first["blk"].size >= 3 and 1 <= first["blk"].a <= len(ni) - 3 and not first["frag"]:
            start_idx = word_at_char(words, units[i0], first["blk"].a)   # 前半截是正文，从相同的字块处起剪
        end_idx = units[cur]["idx"][0]
        if 0 < off <= 4:
            end_idx = word_at_char(words, units[cur], off)                 # 留下那遍开头粘着个残片，一起删
        deleted = "".join(words[k]["word"] for k in range(start_idx, end_idx)).strip()
        kept = "".join(words[k]["word"] for k in range(end_idx, min(len(words), end_idx + 24))).strip()
        kind = "残句" if (len(ni) <= 3 or first.get("tail") or first["frag"]
                        or (first["lcp"] == len(ni) and len(first["tj"]) > len(ni))
                        or (len(ni) <= 6 and not ends_sentence(units[i0]["text"]))) else "重说"
        n_takes = len(links) + 1
        shown = deleted[:60] + ("…" if len(deleted) > 60 else "")
        if stop is not None:
            note = (f"删起头「{shown}」→ 接「{units[cur]['text'][:16]}」；后面「{units[m['j']]['text'][:12]}」才是重说的那遍"
                    f"（前缀 {first['lcp']} 字，相似度 {first['rp']:.2f}）")
        else:
            note = (f"删「{shown}」→ 接「{kept[:16]}」；"
                    f"{'两' if n_takes == 2 else n_takes}遍留最后一遍（前缀 {first['lcp']} 字，相似度 {min(x['rp'] for x in links):.2f}）")
        it = {"type": kind, "start": cut_start(sil, words, start_idx), "end": cut_end(sil, words, end_idx),
              "note": note, "rp": round(first["rp"], 3), "band": not first["auto"]}
        if not first["auto"]:
            add_flag(it, "U1", f"相似度 {first['rp']:.2f} 在边缘（{SIM_BAND}–{similarity}）：删「{deleted[:20]}」→ 接「{kept[:14]}」；"
                                f"默认删，像排比就改成「留」")
        elif first["frag"]:
            add_flag(it, "U1", f"只按相同的字块配上的残句：删「{deleted[:20]}」→ 接「{kept[:14]}」；默认删，是正文就改成「留」")
        if stop is not None:
            add_flag(it, "U1", f"「{deleted[:16]}」后面夹着没再说一遍的话「{units[cur]['text'][:12]}」，只删了起头；"
                                f"要是整段重说，把结束改到 {fmt_time(cut_end(sil, words, units[m['j']]['idx'][0]))}")
        nd, nk = numbers_of(deleted), numbers_of(kept[:len(deleted) + 8])
        if nd and nk and (set(nd) - set(nk)):
            add_flag(it, "U2", f"几遍数字不一样：删掉的说「{'、'.join(nd)}」，留下的说「{'、'.join(nk)}」；默认留最后一遍，对照讲稿卡定")
        items.append(it)
        i = cur
    return items


CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}


def cn2num(s: str) -> str:
    """中文数字串 → 阿拉伯数字（二十 → 20，一千一百 → 1100）；已经是数字的原样返回。"""
    if s[:1].isdigit():
        return s
    total = section = number = 0
    for ch in s:
        if ch in CN_DIGITS:
            number = CN_DIGITS[ch]
        elif ch in ("十", "百", "千"):
            section += (number or 1) * CN_UNITS[ch]
            number = 0
        elif ch in ("万", "亿"):
            total += (section + number) * CN_UNITS[ch]
            section = number = 0
    return str(total + section + number)


def numbers_of(text: str) -> list[str]:
    """文本里的数字（中文数字换成阿拉伯数字，二十 = 20）和钱的单位，用原字取（不做同音归一）。"""
    n = PUNCT_RE.sub("", text)
    return [cn2num(x) for x in NUM_RE.findall(n)] + sorted(set(UNIT_RE.findall(n)))


def swallowed_retake_items(stretched: list[dict], units: list[dict], words: list[dict], sil: Silence | None,
                           items: list[dict]) -> tuple[list[dict], set[int]]:
    """跨长静音后单字拖长异常（Whisper 常把长停顿后的重说起头并进这一个字）：
    静音前若是未说完的正文短句（不带句末标点、1–18 字、尚未被重说类删除），提议删掉该前一遍起头到真正开口前（留 JOIN_AFTER），
    并标 U6 请人核对。返回 (提议行, 已处理的词下标集合)。"""
    if not stretched:
        return [], set()
    spans = spans_of(items)
    w2u = {wi: ui for ui, u in enumerate(units) for wi in u["idx"]}
    out, handled = [], set()
    for st in stretched:
        i = st["idx"]
        ui = w2u.get(i)
        if ui is None or ui == 0:
            continue
        pu = units[ui - 1]
        n = pu["norm"]
        sa, sb = st["sil"]
        if not (1 <= len(n) <= 18) or ends_sentence(pu["text"]) or is_aside(pu):
            continue
        if unit_deleted(pu, words, spans) or sa - pu["end"] > 1.3:
            continue
        start = cut_start(sil, words, pu["idx"][0])
        end = cut_end(sil, words, i)
        if end - start < 0.2:
            continue
        wtxt = norm(words[i]["word"]) or words[i]["word"].strip()
        kept = "".join(words[k]["word"] for k in range(i, min(len(words), i + 16))).strip()
        it = {"type": "重说", "start": start, "end": end,
              "note": f"删疑似被吞重说起头「{pu['text'][:40]}」→ 接「…{kept[:16]}」（「{wtxt}」跨 {sb - sa:.1f}s 静音后拖 {st['after_v']:.2f}s）"}
        add_flag(it, "U6", f"「{wtxt}」跨 {sb - sa:.1f}s 静音后有 {st['after_v']:.2f}s 语音（疑似 Whisper 把重说起头并进了这个字）："
                           f"删「{pu['text'][:24]}」→ 接「…{kept[:14]}」；核对一下起止，不是重说就改成「留」")
        out.append(it)
        handled.add(i)
        spans = spans_of(items + out)
    return out, handled


def orphan_items(units: list[dict], words: list[dict], sil: Silence | None, items: list[dict]) -> list[dict]:
    """U7 孤立短片段：≤ 6 字、没说完（不带句末标点）、后面空 ≥ 1s、没配上任何重说、也不是哪个重说留下的那遍。
    七期里这种片段大多是起头没说下去（「但名字是」「他会问,」）：≤ 5 字且空 ≥ 1.5s 的默认删，其余写成「留」的行给人定。"""
    spans = spans_of(items)
    kept_starts = sorted(it["end"] for it in items if it["type"] in RETAKE_TYPES)
    out = []
    for k, u in enumerate(units[:-1]):
        n = u["norm"]
        if not (1 <= len(n) <= 6) or ends_sentence(u["text"]) or is_aside(u) or unit_deleted(u, words, spans):
            continue
        i = bisect_left(kept_starts, u["start"] - 0.5)
        if i < len(kept_starts) and kept_starts[i] <= u["start"] + 0.1:
            continue   # 它就是前面那处重说留下的那遍
        nxt = next((x for x in units[k + 1:] if not is_aside(x)), None)   # 中间的闲话一起删
        if nxt is None:
            continue
        a, b = gap_bounds(sil, words[u["idx"][-1]], words[nxt["idx"][0]])
        gap = max(b - a, nxt["start"] - u["end"])
        if gap < 1.0:
            continue
        sure = gap >= 1.5 and len(n) <= 5
        it = {"type": "残句", "start": cut_start(sil, words, u["idx"][0]), "end": cut_end(sil, words, nxt["idx"][0]),
              "note": f"孤立短片段「{u['text']}」后空 {gap:.1f}s，没配上重说 → 接「{nxt['text'][:14]}」",
              "action": "删" if sure else "留"}
        add_flag(it, "U7", f"孤立短片段「{u['text']}」后空 {gap:.1f}s，没配上重说；"
                            + ("像是起头没说下去，默认删；是正文就改成「留」" if sure else "默认留，是起头没说下去就改成「删」"))
        out.append(it)
    return out


def long_range_items(units: list[dict], words: list[dict], sil: Silence | None, spans: list[tuple[float, float]],
                     window: float) -> list[dict]:
    """U3：20–60s 外（或中间夹了很多字）又几乎原样说了一遍的整句。不自动删，写成「留」的行给人定。"""
    out = []
    for i, ui in enumerate(units):
        if len(ui["norm"]) < 6 or unit_deleted(ui, words, spans):
            continue
        between = 0
        for j in range(i + 1, len(units)):
            dt = units[j]["start"] - ui["end"]
            if dt > LONG_WINDOW:
                break
            if j > i + 1:
                between += len(units[j - 1]["norm"])
            if dt <= window and between <= MAX_BETWEEN:
                continue
            if unit_deleted(units[j], words, spans):
                continue
            rp = prefix_ratio(ui["norm"], text_from(units, j, len(ui["norm"]) + 12))
            if rp >= LONG_SIM:
                it = {"type": "重说", "start": cut_start(sil, words, ui["idx"][0]), "end": cut_end(sil, words, units[j]["idx"][0]),
                      "note": f"「{ui['text'][:20]}」{dt:.0f}s 后又说了一遍「{units[j]['text'][:16]}」（相似度 {rp:.2f}）；默认两遍都留",
                      "action": "留"}
                add_flag(it, "U3", f"{dt:.0f}s 后又说了一遍「{ui['text'][:16]}」（相似度 {rp:.2f}）；默认留，整段重录的话把本行改成「删」")
                out.append(it)
                break
    return out


# ---------------------------------------------------------------- 闲话 / 垫字
def aside_items(units: list[dict], words: list[dict], sil: Silence | None) -> list[dict]:
    out = []
    for k, u in enumerate(units):
        if not is_aside(u):
            continue
        end = cut_end(sil, words, units[k + 1]["idx"][0]) if k + 1 < len(units) else u["end"] + 0.05
        out.append({"type": "闲话", "start": cut_start(sil, words, u["idx"][0]), "end": max(end, u["end"]),
                    "note": f"「{u['text'][:20]}」（试音 / 对镜头外说的）"})
    return out


def meta_items(units: list[dict], words: list[dict], sil: Silence | None) -> list[dict]:
    """讲稿卡上的结构标签（「最后的落点是,」「边界只说一次,」「栏目」）被照着念了出来：提议删，标 U7 请人确认。"""
    out = []
    for k, u in enumerate(units):
        if not u["norm"] or len(u["norm"]) > 8 or not META_RE.search(u["norm"]):
            continue
        end = cut_end(sil, words, units[k + 1]["idx"][0]) if k + 1 < len(units) else u["end"] + 0.05
        it = {"type": "提示词", "start": cut_start(sil, words, u["idx"][0]), "end": max(end, u["end"]),
              "note": f"「{u['text'][:20]}」像是把讲稿卡的标签念了出来"}
        add_flag(it, "U7", f"「{u['text'][:16]}」像是把讲稿卡的标签念了出来；默认删，是正文就改成「留」")
        out.append(it)
    return out


def filler_items(units: list[dict], words: list[dict], sil: Silence | None) -> list[dict]:
    out = []
    for u in units:
        idx = u["idx"]
        for n in (1, 2):
            if len(idx) < n:
                break
            tok = norm("".join(words[k]["word"] for k in idx[:n]))
            if not tok:
                continue
            nxt = idx[n] if len(idx) > n else (idx[-1] + 1 if idx[-1] + 1 < len(words) else None)
            last = words[idx[n - 1]]
            has_punct = last["word"].strip()[-1:] in CLAUSE_END
            gap_after = (words[nxt]["start"] - last["end"]) if nxt is not None else 1.0
            if tok in FILLERS_ALWAYS or (tok in FILLERS_IF_PAUSED and (has_punct or gap_after >= 0.25)):
                end = cut_end(sil, words, nxt) if nxt is not None else last["end"] + 0.05
                out.append({"type": "垫字", "start": cut_start(sil, words, idx[0]), "end": max(end, last["end"]),
                            "note": f"「{tok}」"})
                break
    return out


# ---------------------------------------------------------------- 停顿
def has_word_in_island(words: list[dict], mids: list[float], pb: float, a: float, b: float) -> bool:
    """短响区间 [pb, a] 里有没有字：
    1. 有词的中点落在 [pb, a] 内；或
    2. 有词的时间范围跨过整个 [pb, a] 且在右侧静音终点 b 之后剩余不足 BURST_WORD_TAIL（说明该短响就是这个字本身，
       而不是下一个字前面夹着的咂嘴/吸气——后者在 b 之后有完整字长）。"""
    if bisect_left(mids, pb) < bisect_right(mids, a):
        return True
    for w in words:
        if w["start"] > pb + 0.02:
            break
        if w["end"] >= a - 0.02 and w["end"] - b < BURST_WORD_TAIL:
            return True
    return False


def bridged_runs(sil: Silence, words: list[dict]) -> list[tuple[float, float, int, float]]:
    """静音段；两段中间只夹一下 ≤ BURST_MAX 的短响（没有字落在里面）且前面已有 ≥ BURST_SIDE 静音时并成一段。
    要求前面已静音 ≥ BURST_SIDE，避免把清辅音（爆破/送气/擦音）50–150ms 成阻间隙后面的韵母误当短响并进停顿。
    返回 (起, 止, 并掉的短响数, 最后一段静音的起点)：最后一下短响到这里为止。"""
    mids = sorted(word_mid(w) for w in words)
    out: list[tuple[float, float, int, float]] = []
    for a, b in sil.runs:
        if out:
            pa, pb, n, _ = out[-1]
            island = a - pb
            if island <= BURST_MAX and pb - pa >= BURST_SIDE and not has_word_in_island(words, mids, pb, a, b):
                out[-1] = (pa, b, n + 1, a)
                continue
        out.append((a, b, 0, a))
    return out


def pause_items(sil: Silence | None, words: list[dict], pause: float, clause_pause: float) -> list[dict]:
    """句末（前一个字带 。？！）停顿 > pause 压到 PAUSE_KEEP；逗号 / 句内停顿 > clause_pause 压到 CLAUSE_KEEP。
    有音频按静音段量；没有按逐字空隙。片头片尾的静音另算。"""
    starts = [w["start"] for w in words]
    out = []
    if sil is not None:
        runs = [r for r in bridged_runs(sil, words) if r[0] > 0.05 and r[1] < sil.duration - 0.05]
        gaps = []
        for a, b, n, last in runs:
            pi, ni = prev_word_index(words, starts, a), next_word_index(words, starts, b)
            if pi is not None and ni is not None:
                gaps.append((a, b, pi, n, last))
    else:
        gaps = [(words[i - 1]["end"], words[i]["start"], i - 1, 0, words[i - 1]["end"]) for i in range(1, len(words))]
    for a, b, pi, bursts, last in gaps:
        sent = ends_sentence(words[pi]["word"])
        thr, keep = (pause, PAUSE_KEEP) if sent else (clause_pause, CLAUSE_KEEP)
        if b - a <= thr:
            continue
        ctx = "".join(words[k]["word"] for k in range(max(0, pi - 5), pi + 1)).strip()
        note = f"「…{ctx}」后空 {b - a:.1f}s，留 {keep:.2f}s" + (f"（中间夹 {bursts} 下短响，一起删）" if bursts else "")
        tail = b - last                      # 最后一下短响之后、下一句开口之前的静音
        if bursts and tail < keep / 2:       # 短响贴着下一句开口：两边各留一半会留下半下短响，改成整下删掉、气口留在前面
            start, end = a + keep - tail, last
        else:
            start, end = a + keep / 2, b - keep / 2
        out.append({"type": "停顿", "start": start, "end": end, "note": note})
    return out


def breath_items(sil: Silence, words: list[dict], spans: list[tuple[float, float]]) -> list[dict]:
    """U4：句内不算静音的气口 / 拖音（≥ BREATH_MIN 低于 BREATH_DB，其中静音不到一半，没有字），默认压到 0.1s。"""
    import numpy as np
    starts = [w["start"] for w in words]
    mids = sorted(word_mid(w) for w in words)
    out = []
    for a, b in runs_below(sil.db, BREATH_DB, BREATH_MIN):
        seg = sil.db[int(a / HOP):int(b / HOP)]
        if len(seg) == 0 or float(np.mean(seg < SIL_DB)) > 0.5 or inside((a + b) / 2, spans):
            continue
        if bisect_left(mids, a) < bisect_right(mids, b):
            continue
        pi = prev_word_index(words, starts, a)
        if pi is None or ends_sentence(words[pi]["word"]) or next_word_index(words, starts, b) is None:
            continue
        ctx = "".join(words[k]["word"] for k in range(max(0, pi - 4), pi + 1)).strip()
        it = {"type": "气口", "start": a + 0.05, "end": b - 0.05,
              "note": f"「…{ctx}」后 {b - a:.2f}s 的气口 / 拖音（没低到静音），压到 0.1s"}
        add_flag(it, "U4", f"句内气口 / 拖音 {b - a:.2f}s：「…{ctx}」后面；默认压到 0.1s，听着别扭就改成「留」")
        out.append(it)
    return out


# ---------------------------------------------------------------- 片头 / 片尾 / 章间
def edge_items(words: list[dict], spans: list[tuple[float, float]], sil: Silence | None, duration: float) -> list[dict]:
    content = [i for i, w in enumerate(words) if not inside(word_mid(w), spans)]
    if not content:
        return []
    out = []
    head_end = speech_start(sil, words[content[0]]["start"]) - HEAD_LEAD
    if head_end > 0.05:
        junk = "".join(words[k]["word"] for k in range(content[0])).strip()
        out.append({"type": "片头", "start": 0.0, "end": head_end,
                    "note": f"开口前留 {HEAD_LEAD:.1f}s" + (f"；一起删「{junk[:30]}」" if junk else "")})
    tail_start = speech_end(sil, words[content[-1]]["end"]) + TAIL_KEEP
    if tail_start < duration - 0.05:
        out.append({"type": "片尾", "start": tail_start, "end": duration, "note": f"说完之后（最后一个字后留 {TAIL_KEEP:.1f}s）"})
    return out


def chapter_items(seams: list[float], units: list[dict], words: list[dict], spans: list[tuple[float, float]],
                  sil: Silence | None, warnings: list[str]) -> list[dict]:
    """每个段落接缝：接缝前最后一句正文（≥ 5 字、不是闲话、没被删）说完留 CH_BEFORE，接缝后第一句正文开口前留 CH_AFTER，
    中间的试音、杂音、第一遍起头一起删；一起删掉的里有 ≥ 4 字又不是闲话的标 U7 请人确认。"""
    solid = [k for k, u in enumerate(units) if len(u["norm"]) >= 5 and not is_aside(u) and not unit_deleted(u, words, spans)]
    out = []
    for s in seams:
        if sil is not None and not any(b - a >= 0.5 for a, b in sil.overlapping(s - 2.0, s + 2.0)):
            warnings.append(f"接缝 {fmt_time(s)} 前后 2s 里没有停顿，没当章节边界")
            continue
        left = [k for k in solid if units[k]["end"] <= s]
        right = [k for k in solid if units[k]["start"] >= s]
        if not left or not right:
            continue
        kl, kr = left[-1], right[0]
        a = speech_end(sil, units[kl]["end"]) + CH_BEFORE
        b = speech_start(sil, units[kr]["start"]) - CH_AFTER
        if b - a < 0.2:
            continue
        swallowed = [u for u in units[kl + 1:kr] if u["norm"]]
        note = (f"章节卡留 {CH_BEFORE + CH_AFTER:.2f}s（上一章说完留 {CH_BEFORE:.2f}s + 下一章开口前 {CH_AFTER:.2f}s）；"
                f"一起删 段落接缝 {fmt_time(s)}")
        if swallowed:
            note += " 和「" + "」「".join(u["text"][:16] for u in swallowed[:6]) + "」"
        it = {"type": "章间", "start": a, "end": b, "note": note}
        doubtful = [u["text"][:16] for u in swallowed if len(u["norm"]) >= 4 and not is_aside(u) and not unit_deleted(u, words, spans)]
        if doubtful:
            add_flag(it, "U7", f"接缝 {fmt_time(s)} 附近一起删了「{'」「'.join(doubtful)}」，确认不是正文")
        out.append(it)
    return out


# ---------------------------------------------------------------- 合并、拿不准
def overlap(a: dict, b: dict) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def finalize(items: list[dict]) -> list[dict]:
    """按优先级合并：片头 / 片尾 / 章间 > 重说 / 残句 / 闲话 > 垫字 / 气口 > 停顿。
    低优先级的大半落在高优先级里就并进去（在那条的内容里注明）；停顿碰到片头 / 片尾 / 章间一律让路；
    相接的重说类合成一块；最后按时间编号。「留」的建议行（U3）不吞别人也不被吞。"""
    items = [it for it in items if it["end"] - it["start"] >= 0.05]
    kept: list[dict] = []
    for it in sorted(items, key=lambda x: (PRIORITY.get(x["type"], 9), x["start"])):
        if it.get("action") == "留":
            kept.append(it)
            continue
        hosts = [k for k in kept if k.get("action") != "留" and overlap(k, it) > 0]
        edge_host = it["type"] == "停顿" and any(PRIORITY[k["type"]] == 0 for k in hosts)
        if hosts and (edge_host or sum(overlap(k, it) for k in hosts) >= 0.5 * (it["end"] - it["start"])):
            host = max(hosts, key=lambda k: overlap(k, it))
            if it["type"] == "停顿":
                m = re.search(r"后空 ([\d.]+s)", it["note"])
                host["note"] += f"；含 静音 {m.group(1)}" if m else ""
            else:
                host["note"] += f"；一起删 {it['type']}{it['note'][:24]}"
            for code, text in it.get("unc", []):
                add_flag(host, code, text)
            continue
        kept.append(it)
    kept.sort(key=lambda x: (x["start"], x["end"]))
    merged: list[dict] = []
    for it in kept:
        prev = merged[-1] if merged else None
        if (prev is not None and it["type"] in RETAKE_TYPES and prev["type"] in RETAKE_TYPES
                and it.get("action") != "留" and prev.get("action") != "留" and it["start"] <= prev["end"] + 0.1):
            prev["end"] = max(prev["end"], it["end"])
            prev["note"] += " + " + it["note"]
            if "重说" in (prev["type"], it["type"]):
                prev["type"] = "重说"
            for code, text in it.get("unc", []):
                add_flag(prev, code, text)
            continue
        merged.append(it)
    for n, it in enumerate(merged, 1):
        it["n"] = n
        it.setdefault("action", "删")
    return merged


def mark_splices(items: list[dict], sil: Silence | None) -> None:
    """U5：重说类剪点两边 ±SPLICE_TOL 里找不到 ≥ SPLICE_SIL 的静音 → 硬切。
    边缘相似度（U1）又是硬切的，多半是顺着说下去的排比而不是重说（重说前面总有口气），改成「留」。"""
    if sil is None:
        return
    for it in items:
        if it["type"] not in RETAKE_TYPES or it["action"] != "删":
            continue
        for edge in (it["start"], it["end"]):
            ok = any(b - a >= SPLICE_SIL for a, b in sil.overlapping(edge - SPLICE_TOL, edge + SPLICE_TOL))
            if not ok:
                add_flag(it, "U5", f"剪点 {fmt_time(edge)} ±{SPLICE_TOL:.2f}s 内没有静音（硬切），听一下接缝")
                break
        if it.get("band") and "U5" in it.get("flags", []):
            it["action"] = "留"
            add_flag(it, "U1", "相似度在边缘、接点又没有停顿：多半是顺着说的排比，不是重说，默认留；真是重说就改成「删」")


def inner_cut_rows(items: list[dict], words: list[dict]) -> list[int]:
    """剪点落在句内（删除段前面留下的那个字不带句末标点）的行号。"""
    starts = [w["start"] for w in words]
    spans = spans_of(items)
    rows = []
    for it in items:
        if it["type"] not in RETAKE_TYPES or it["action"] != "删":
            continue
        pi = prev_word_index(words, starts, it["start"])
        while pi is not None and pi >= 0 and inside(word_mid(words[pi]), spans):
            pi -= 1
        if pi is not None and pi >= 0 and not ends_sentence(words[pi]["word"]):
            rows.append(it["n"])
    return rows


def standalone_uncertain(words: list[dict], spans: list[tuple[float, float]],
                         skip_idx: set[int] = frozenset()) -> list[dict]:
    """没有对应剪点、只是提醒去听的：U6 单字拖长（可能吞了重复或停顿）。"""
    out = []
    for i, w in enumerate(words):
        if i in skip_idx:
            continue
        t = norm(w["word"])
        if CJK_RE.match(t) and w["end"] - w["start"] > LONG_CHAR and not inside(word_mid(w), spans):
            out.append({"code": "U6", "start": w["start"], "end": w["end"],
                        "text": f"「{t}」一个字拖了 {w['end'] - w['start']:.2f}s（可能吞了重复或停顿），听一下"})
    return out


def propose(words: list[dict], *, sil: Silence | None = None, duration: float, seams: list[float] = (),
            pause: float = PAUSE_MIN, clause_pause: float = CLAUSE_PAUSE_MIN, window: float = RETAKE_WINDOW,
            similarity: float = SIM_AUTO) -> tuple[list[dict], dict]:
    """全部提议（已合并、编号）和附加信息 {uncertain, inner_cuts, warnings}。"""
    extras: dict = {"uncertain": [], "inner_cuts": [], "warnings": []}
    if not words:
        return [], extras
    words, stretched = repair_words_with_silence(words, sil)
    units = units_of(words, sil)
    items = retake_items(units, words, sil, window, similarity)
    items += aside_items(units, words, sil)
    items += meta_items(units, words, sil)
    items += filler_items(units, words, sil)
    sw_items, handled_u6 = swallowed_retake_items(stretched, units, words, sil, items)
    items += sw_items
    items += orphan_items(units, words, sil, items)
    spans = spans_of(items)
    items += edge_items(words, spans, sil, duration)
    items += chapter_items(list(seams), units, words, spans, sil, extras["warnings"])
    items += pause_items(sil, words, pause, clause_pause)
    if sil is not None:
        items += breath_items(sil, words, spans_of(items))
    items += long_range_items(units, words, sil, spans, window)
    items = finalize(items)
    mark_splices(items, sil)
    extras["inner_cuts"] = inner_cut_rows(items, words)
    unc = [{"code": code, "start": it["start"], "end": it["end"], "row": it["n"], "text": text}
           for it in items for code, text in it.get("unc", [])]
    unc += standalone_uncertain(words, spans_of(items), handled_u6)
    unc.sort(key=lambda u: (u["start"], u["code"]))
    extras["uncertain"] = unc
    return items, extras


# ---------------------------------------------------------------- 输出
TABLE_HEAD = ["| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |", "|---|---|---|---|---|---|---|"]
MERGE_TOL = 0.3  # --merge：类型相同且起点差 ≤ 0.3s（或两段大半重叠）算已有的同一处


def row_line(it: dict) -> str:
    note = it["note"].replace("|", "｜")
    if it.get("flags"):
        note = f"拿不准（{'、'.join(it['flags'])}）：" + note
    return (f"| {it['n']} | {fmt_time(it['start'])} | {fmt_time(it['end'])} | {it['end'] - it['start']:.2f} | "
            f"{it['type']} | {note} | {it['action']} |")


def render_md(items: list[dict], extras: dict, src: Path, info: dict) -> str:
    dels = [it for it in items if it["action"] == "删"]
    total = sum(it["end"] - it["start"] for it in dels)
    p = info["params"]
    source = f"- 来源: `{src.name}`（时长 {fmt_time(info['duration'])}；"
    source += f"音频 `{info['audio']}`，停顿按能量量" if info.get("audio") else "未用音频，停顿按逐字空隙"
    if info.get("dropped"):
        source += f"；忽略 Whisper 幻觉 {len(info['dropped'])} 句「{'」「'.join(d[:12] for d in info['dropped'][:4])}」"
    source += "）"
    lines = [f"# 剪切清单 — {info['media_name']}", "", "- 状态: 草稿", source,
             f"- 规则: 句末停顿 > {p['pause']:.2f}s 压到 {PAUSE_KEEP:.2f}s，逗号 / 句内停顿 > {p['clause_pause']:.2f}s 压到 {CLAUSE_KEEP:.2f}s；"
             f"重说 {p['window']:.0f}s 窗内前缀相似度 ≥ {p['similarity']:.2f} 留最后一遍，接点留 {JOIN_BEFORE + JOIN_AFTER:.2f}s；"
             f"开口前留 {HEAD_LEAD:.2f}s，说完留 {TAIL_KEEP:.2f}s；章与章之间留 {CH_BEFORE + CH_AFTER:.2f}s 给章节卡",
             "- 段落接缝: " + (" / ".join(fmt_time(s) for s in info["seams"]) if info["seams"] else "无（章节卡位置要手动加行）")
             + "".join(f"；{w}" for w in extras.get("warnings", []))]
    if extras.get("inner_cuts"):
        lines.append(f"- 句内剪点 {len(extras['inner_cuts'])} 处（第 {' / '.join(map(str, extras['inner_cuts']))} 行）：剪点两边不是整句，剪完听一下接缝")
    unc = extras.get("uncertain", [])
    if unc:
        lines.append(f"- 拿不准 {len(unc)} 处（见表后「拿不准」；行里标了 U 代号的默认处理照表，不同意就改那行）")
    lines += [f"- 提议 {len(items)} 处，合计约 {total:.1f}s，成片约 {fmt_time(max(0.0, info['duration'] - total))}。"
              f"`处理` 列：`删` 执行，`留` 跳过；时间可直接改（mm:ss.sss 或秒）。"
              + ("剪点已按能量留好余量，cut.py 加 `--snap 0 --margin 0`。" if info.get("audio") else "cut.py 用默认吸附。"),
              "", *TABLE_HEAD, *(row_line(it) for it in items)]
    if unc:
        lines += ["", "## 拿不准", ""]
        for u in unc:
            where = f"第 {u['row']} 行" if u.get("row") else "没有剪点"
            lines.append(f"- {u['code']} {fmt_time(u['start'])}（{where}）：{u['text']}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- --merge
def table_rows(lines: list[str]) -> list[dict]:
    """清单的表格数据行 {i 行号, n, start, end, type, note, action}；时间解析不了的 start/end 记 None（照样原样保留）。"""
    rows = []
    for i, line in enumerate(lines):
        cells = cutlist_cells(line)
        if cells is None:
            continue
        try:
            start, end = parse_time(cells[1]), parse_time(cells[2])
        except ValueError:
            start = end = None
        rows.append({"i": i, "n": int(cells[0]), "start": start, "end": end, "type": cells[4], "note": cells[5],
                     "action": cells[6]})
    return rows


def already_listed(it: dict, rows: list[dict]) -> bool:
    """新提议在已有清单里有没有对应的行：整段落在某一行里（不管类型和处理——删掉的或决定留的地方都不再提），
    或类型相同且起点差 ≤ MERGE_TOL，或类型相同且两段重叠超过较短一段的一半。"""
    for r in rows:
        if r["start"] is None:
            continue
        if r["start"] - 0.01 <= it["start"] and it["end"] <= r["end"] + 0.01:
            return True
        if r["type"] != it["type"]:
            continue
        overlap_ = min(it["end"], r["end"]) - max(it["start"], r["start"])
        if abs(it["start"] - r["start"]) <= MERGE_TOL or overlap_ > 0.5 * min(it["end"] - it["start"], r["end"] - r["start"]):
            return True
    return False


def merge_md(text: str, items: list[dict]) -> tuple[str, list[dict]]:
    """把已有清单里没有的新提议插进表格：按起点插到时间位置，序号接着已有的最大号往后编，状态改回草稿；
    已有的每一行（含表头说明、手改的处理和时间、手加的行）原样不动。返回 (新文本, 新增的行)，没有新增时原文返回。"""
    lines = text.splitlines()
    rows = table_rows(lines)
    fresh = [dict(it) for it in items if not already_listed(it, rows)]
    if not fresh:
        return text, []
    n0 = max((r["n"] for r in rows), default=0) + 1
    for k, it in enumerate(fresh):
        it["n"] = n0 + k
    timed = [r for r in rows if r["start"] is not None]
    before: dict[int, list[str]] = {}
    tail: list[str] = []
    for it in fresh:
        nxt = next((r for r in timed if r["start"] > it["start"]), None)
        (before.setdefault(nxt["i"], []) if nxt else tail).append(row_line(it))
    if rows:
        anchor = rows[-1]["i"]
    else:  # 表是空的：接在表头分隔行后面；连表头都没有就在文末补一张表
        anchor = next((i for i, s in enumerate(lines) if s.strip().startswith("|") and "---" in s), None)
        if anchor is None:
            lines += ["", *TABLE_HEAD]
            anchor = len(lines) - 1
    out: list[str] = []
    for i, line in enumerate(lines):
        out += before.get(i, [])
        out.append(line)
        if i == anchor:
            out += tail
    span = f"#{n0}" if len(fresh) == 1 else f"#{n0}–#{n0 + len(fresh) - 1}"
    return set_status("\n".join(out) + "\n", f"草稿（--merge 新增 {len(fresh)} 处：{span}）"), fresh


def summary(items: list[dict], extras: dict | None = None) -> str:
    counts: dict[str, int] = {}
    for it in items:
        counts[it["type"]] = counts.get(it["type"], 0) + 1
    total = sum(it["end"] - it["start"] for it in items if it.get("action", "删") == "删")
    s = f"{len(items)} 处（{'，'.join(f'{k} {v}' for k, v in counts.items()) or '无'}），合计 {total:.1f}s"
    if extras and extras.get("uncertain"):
        s += f"；拿不准 {len(extras['uncertain'])} 处"
    return s


# ---------------------------------------------------------------- 输入
def basename(path: str) -> str:
    """两种分隔符都认：Windows 写的 words.json 在 Mac 上读，Path().name 不会拆反斜杠。"""
    return re.split(r"[\\/]", str(path))[-1]


def resolve_media(words_json: Path, data: dict, override: Path | None) -> Path | None:
    """源音频：--audio 指定的；words.json 里的 media（相对 words.json 所在文件夹，绝对路径原样）；同文件夹同名的 mp4 / mov / wav。"""
    if override is not None:
        return override if override.is_file() else None
    cands: list[Path] = []
    media = data.get("media")
    if media:
        cands.append(Path(os.path.join(str(words_json.parent), str(media))))
    stem = re.sub(r"\.words$", "", words_json.stem)
    cands += [words_json.with_name(stem + ext) for ext in (".mp4", ".mov", ".m4v", ".mkv", ".wav", ".m4a", ".mp3", ".flac")]
    return next((c for c in cands if c.is_file()), None)


def seams_from_report(path: Path, duration: float) -> list[float]:
    """同步报告.json 各段时长累加 = 拼接文件里的段落接缝（去掉落在片尾 1s 内的：那一段没拼进去）。"""
    rep = load_json(path)
    seams, t = [], 0.0
    for seg in (rep.get("segments") or [])[:-1]:
        t += float(seg.get("duration") or 0)
        if 1.0 < t < duration - 1.0:
            seams.append(t)
    return seams


def parse_seams(text: str, words_json: Path, duration: float) -> list[float]:
    p = Path(text)
    if p.suffix.lower() == ".json":
        return seams_from_report(p if p.is_absolute() else words_json.parent / p, duration)
    return [parse_time(x) for x in text.replace("，", ",").split(",") if x.strip()]


def main() -> None:
    ensure_venv()  # 读音频要 numpy：在 venv 里跑（Mac 的系统 python3 多半没装，没装就只能按逐字空隙剪）
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("words_json", type=Path)
    ap.add_argument("--audio", type=Path, help="源音频 / 视频；默认 words.json 里的 media 或同文件夹同名 mp4")
    ap.add_argument("--no-audio", action="store_true", help="不读音频，停顿按逐字空隙")
    ap.add_argument("--seams", help="段落接缝：逗号分隔的时间（mm:ss.sss 或秒）或一份 同步报告.json；默认同文件夹的 同步报告.json")
    ap.add_argument("--no-seams", action="store_true", help="不找段落接缝（单段录的）")
    ap.add_argument("--pause", type=float, default=PAUSE_MIN, help=f"句末停顿超过多少秒就压（默认 {PAUSE_MIN}）")
    ap.add_argument("--clause-pause", type=float, default=CLAUSE_PAUSE_MIN, help=f"逗号 / 句内停顿超过多少秒就压（默认 {CLAUSE_PAUSE_MIN}）")
    ap.add_argument("--window", type=float, default=RETAKE_WINDOW, help=f"重说检测窗口秒数（默认 {RETAKE_WINDOW:.0f}）")
    ap.add_argument("--similarity", type=float, default=SIM_AUTO, help=f"重说前缀相似度阈值（默认 {SIM_AUTO}）")
    ap.add_argument("--out", type=Path, help="默认与 words.json 同目录的 剪切清单.md")
    ap.add_argument("--merge", action="store_true", help="清单已存在时把新提议并进去（原有的行一字不动）")
    args = ap.parse_args()

    data = load_json(args.words_json)
    words, dropped = flat_words(data)
    duration = float(data.get("duration") or 0.0)
    sil, media = None, None
    if not args.no_audio:
        media = resolve_media(args.words_json, data, args.audio)
        if media is None:
            print("[propose] 找不到源音频（words.json 的 media 不在、同文件夹也没有同名 mp4），停顿按逐字空隙；可用 --audio 指定")
        else:
            try:
                sil = Silence.from_media(media)
                duration = duration or sil.duration
            except Exception as e:  # numpy / ffmpeg 不在
                print(f"[propose] 读不了音频（{e}），停顿按逐字空隙")
                sil, media = None, None
    if not duration:
        duration = (words[-1]["end"] + 1.0) if words else 0.0
    seams: list[float] = []
    if not args.no_seams:
        if args.seams:
            seams = parse_seams(args.seams, args.words_json, duration)
        elif (args.words_json.parent / "同步报告.json").is_file():
            seams = seams_from_report(args.words_json.parent / "同步报告.json", duration)
    params = {"pause": args.pause, "clause_pause": args.clause_pause, "window": args.window, "similarity": args.similarity}
    items, extras = propose(words, sil=sil, duration=duration, seams=seams, **params)
    info = {"media_name": basename(data.get("media") or args.words_json.name), "duration": duration, "params": params,
            "audio": media.name if media else None, "seams": seams, "dropped": dropped}

    out_md = args.out or args.words_json.parent / "剪切清单.md"
    if out_md.exists() and args.merge:
        text, fresh = merge_md(out_md.read_text(encoding="utf-8"), items)
        if not fresh:
            print(f"[propose] 新提议 {len(items)} 处都已在 {out_md.name} 里，清单没动")
            return
        write_text(out_md, text)
        print(f"[propose] 并进 {out_md.name}：新增 {summary(fresh)}；原有的行原样保留 → {out_md}")
        for it in fresh:
            print(f"  #{it['n']} {fmt_time(it['start'])}–{fmt_time(it['end'])} {it['type']} {it['note']}")
        return
    if out_md.exists():
        new_md = out_md.with_name(out_md.stem + ".new.md")
        print(f"[propose] 已有 {out_md.name}（可能有手改），不覆盖，新提议写到 {new_md.name}；"
              f"要把新提议并进原清单（手改的都保留）就加 --merge")
        out_md = new_md
    write_text(out_md, render_md(items, extras, args.words_json, info))
    print(f"[propose] {summary(items, extras)} → {out_md}")
    for w in extras["warnings"]:
        print(f"[propose] {w}")


if __name__ == "__main__":
    main()
