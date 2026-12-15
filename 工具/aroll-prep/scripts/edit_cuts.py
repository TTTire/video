"""按粗剪上的时间改剪切清单：用户看粗剪说「几分几秒删 / 留」，换算回同步素材的时间写进 剪切清单.md，然后重剪。
用法（在 工具/aroll-prep 下，不用 venv）：
  python scripts/edit_cuts.py <剪辑映射.json> 看 01:46.5-01:49.5                          先看那一段（只读）
  python scripts/edit_cuts.py <剪辑映射.json> 删 01:47.900-01:48.467 [删 …] [留 03:26.0 …] [--list 剪切清单.md]
    看 a-b   列出粗剪上 a 到 b 的字（逐字时间）、停顿（低于 −45 dB 的静音，连同中间夹着的没字的短响：咂嘴、吸气）和已有的剪点；
             长停顿再给出压到正常气口的删法（句末留 0.35、句内留 0.25 秒，短响一起删，和提剪点的规则一样）。
             用户说的时间只是大概，删之前先看：逐字时间在停顿边上会差零点几秒，删哪一段以静音为准
    删 a-b   粗剪上 a 到 b 这段删掉：换算成同步素材的时间，在清单末尾加一行（类型「审看」，处理 = 删）。
             审看行重剪时不吸附，删的就是写的这段（取到整帧）；离已有剪点不到 0.25 秒会并成一个剪点。
             会让粗剪字幕少掉字的（一个字的逐字时间一大半落在这段里、又伸出去），打 ⚠ 说怎么改那一行
    留 t     粗剪上 t 前后 0.6 秒内的那个剪点不剪了：把合成这个剪点的清单行都改成「留」
  时间都是粗剪（剪辑映射.json 的 output）上的：mm:ss.s、h:mm:ss.s 或秒。清单默认是剪辑映射里记的那份。
改完重剪：在 工具/video-render 下 python scripts/recut.py <期号>（重剪粗剪，起点表、字的出现时间、字幕、时间轴跟着挪）。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ffmpeg_bin, fmt_time, load_json, parse_time  # noqa: E402
from propose_cuts import BURST_MAX, BURST_SIDE, CLAUSE_KEEP, PAUSE_KEEP, SENT_END, has_word_in_island  # noqa: E402

NEAR = 0.6        # 「留 t」找剪点的范围（秒）
EPS = 1e-6
SIL_DB, SIL_MIN = -45, 0.1   # 「看」：低于 −45 dB、连续 0.1 秒以上算一段停顿（剪点规则用的同一个阈值）
SHORT_SIL = 0.05             # 「看」：找停顿里夹着的短响时，静音只要这么长（和 propose_cuts 量静音一样）
GAP = 0.15                   # 「看」：字和字隔不到 0.15 秒连成一句显示


def to_src(t: float, keeps: list[dict], side: str) -> float:
    """粗剪时间 → 同步素材时间。正好落在剪点上时：side='start' 取剪点后面那段的开头，'end' 取前面那段的结尾"""
    for k in keeps:
        lo, hi = k["dst_start"], k["dst_end"]
        if (lo - EPS <= t < hi - EPS) if side == "start" else (lo + EPS < t <= hi + EPS):
            return k["src_start"] + (t - lo)
    if t <= keeps[0]["dst_start"] + EPS:
        return keeps[0]["src_start"]
    if t >= keeps[-1]["dst_end"] - EPS:
        return keeps[-1]["src_end"]
    raise ValueError(f"{fmt_time(t)} 不在粗剪里")


def cut_positions(mapping: dict) -> list[tuple[float, dict]]:
    """每个剪点在粗剪上的位置：[(秒, cut)]"""
    out = []
    for c in mapping["cuts"]:
        pos = next((k["dst_end"] for k in mapping["keeps"] if abs(k["src_end"] - c["start"]) < 1e-3), None)
        if pos is None and c["start"] <= mapping["keeps"][0]["src_start"] + 1e-3:
            pos = 0.0
        if pos is not None:
            out.append((pos, c))
    return out


def row_cells(line: str) -> list[str] | None:
    if not line.strip().startswith("|"):
        return None
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    return cells if len(cells) >= 7 and cells[0].isdigit() else None


def edit(md: str, mapping: dict, dels: list[tuple[float, float]], keeps_at: list[float],
         words: list[dict] | None = None) -> tuple[str, list[str]]:
    """→ (改过的清单全文, 每处改动的说明)。words = 粗剪的逐字时间，用来提醒会被重定时去掉的字"""
    lines = md.splitlines()
    rows = {int(c[0]): i for i, line in enumerate(lines) if (c := row_cells(line))}
    if not rows:
        raise ValueError("清单里没有表格行")
    notes = []
    for t in keeps_at:
        pos = cut_positions(mapping)
        if not pos:
            raise ValueError("这条粗剪没有剪点")
        p, c = min(pos, key=lambda x: abs(x[0] - t))
        if abs(p - t) > NEAR:
            near = "、".join(fmt_time(q, 1) for q, _ in sorted(pos, key=lambda x: abs(x[0] - t))[:3])
            raise ValueError(f"粗剪 {fmt_time(t, 1)} 前后 {NEAR} 秒内没有剪点（最近的在 {near}）")
        hit = [n for n in c["n"] if n in rows]
        for n in hit:
            cells = row_cells(lines[rows[n]])
            cells[6] = "留"
            lines[rows[n]] = "| " + " | ".join(cells) + " |"
        notes.append(f"留 粗剪 {fmt_time(p, 2)} 的剪点：清单第 {'、'.join(map(str, hit))} 行改成「留」，"
                     f"同步素材 {fmt_time(c['start'])}–{fmt_time(c['end'])}（{c['end'] - c['start']:.2f} 秒）放回来")
    last, n_next = max(rows.values()), max(rows) + 1
    add, fps = [], mapping.get("fps", 30)
    for a, b in dels:
        if b <= a:
            raise ValueError(f"删 {fmt_time(a, 2)}-{fmt_time(b, 2)}：结束要晚于开始")
        sa, sb = to_src(a, mapping["keeps"], "start"), to_src(b, mapping["keeps"], "end")
        add.append(f"| {n_next} | {fmt_time(sa)} | {fmt_time(sb)} | {sb - sa:.2f} | 审看 | 粗剪 {fmt_time(a, 2)}–{fmt_time(b, 2)} 删 | 删 |")
        notes.append(f"删 粗剪 {fmt_time(a, 2)}–{fmt_time(b, 2)}：清单加第 {n_next} 行，同步素材 {fmt_time(sa)}–{fmt_time(sb)}"
                     + (f"（跨过 {round(sb - sa - (b - a), 2)} 秒已经剪掉的）" if sb - sa - (b - a) > 0.05 else ""))
        for w in dropped(words or [], a, b):
            m = (w["start"] + w["end"]) / 2
            fix = (f"把第 {n_next} 行的「结束」改成 {fmt_time(to_src(m - 1 / fps, mapping['keeps'], 'end'))}" if w["end"] > b
                   else f"把第 {n_next} 行的「开始」改成 {fmt_time(to_src(m + 1 / fps, mapping['keeps'], 'start'))}")
            notes.append(f"⚠ 「{w['word']}」（逐字时间 {fmt_time(w['start'], 2)}–{fmt_time(w['end'], 2)}）一大半在这段里，"
                         f"重剪后粗剪字幕会少这个字：该删就不用管，声音其实留着的话{fix}")
        n_next += 1
    lines[last + 1:last + 1] = add
    text = "\n".join(lines) + "\n"
    text = re.sub(r"^(\s*[-*]?\s*状态\s*[:：]\s*).*$", r"\g<1>草稿（审看改过，待重剪）", text, count=1, flags=re.M)
    return text, notes


def dropped(words: list[dict], a: float, b: float) -> list[dict]:
    """删 a-b 以后粗剪字幕里会没有、声音却还留着一截的字：中点在 a-b 里，又伸出去 ≥ 0.05 秒（cut.py 重定时按中点去字）"""
    return [w for w in words if a < (w["start"] + w["end"]) / 2 < b and (w["start"] < a - 0.05 or w["end"] > b + 0.05)]


def silences(media: Path, a: float, b: float, min_len: float = SIL_MIN) -> list[tuple[float, float]]:
    """粗剪 a–b 秒里 ≥ min_len 的静音段（ffmpeg silencedetect，只读）"""
    r = subprocess.run([ffmpeg_bin(), "-nostdin", "-v", "info", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(media), "-vn",
                        "-af", f"silencedetect=n={SIL_DB}dB:d={min_len}", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", r.stderr)]
    return [(a + max(0.0, s), a + (ends[i] if i < len(ends) else b - a)) for i, s in enumerate(starts)]


def pause_groups(sil: list[tuple[float, float]], words: list[dict]) -> list[list[tuple[float, float]]]:
    """静音段连成停顿：两段之间只夹一下 ≤ BURST_MAX、没有字的短响（咂嘴、吸气），而且前面已经静音 ≥ BURST_SIDE
    （避免清辅音 50–150ms 成阻间隙把后面的韵母误当短响），就算同一个停顿（和 propose_cuts 一样）。只要里面有一段 ≥ SIL_MIN 的。"""
    sorted_words = sorted(words, key=lambda w: (w["start"], w["end"]))
    mids = sorted((w["start"] + w["end"]) / 2 for w in sorted_words)
    groups: list[list[tuple[float, float]]] = []
    for s, e in sil:
        if groups:
            grp_start = groups[-1][0][0]
            _, pe = groups[-1][-1]
            if (s - pe <= BURST_MAX and pe - grp_start >= BURST_SIDE
                    and not has_word_in_island(sorted_words, mids, pe, s, e)):
                groups[-1].append((s, e))
                continue
        groups.append([(s, e)])
    return [g for g in groups if any(e - s >= SIL_MIN for s, e in g)]


def suggest(group: list[tuple[float, float]], words: list[dict], fps: int) -> tuple[float, float, float, bool] | None:
    """把这个停顿压到正常气口的删法，和 propose_cuts 的规则一样：句末留 PAUSE_KEEP、句内留 CLAUSE_KEEP，两边各一半；
    最后一下短响贴着开口的，短响整下删掉、气口留在前面。两头别过前后两个字的中点（不然重定时会去掉那个字），取到整帧。
    → (起, 止, 留, 句末?)；本来就不长的返回 None"""
    a, e = group[0][0], group[-1][1]
    prev = [w for w in words if w["start"] < a - 0.02]
    sent = bool(prev) and prev[-1]["word"].strip()[-1:] in SENT_END
    keep = PAUSE_KEEP if sent else CLAUSE_KEEP
    if e - a <= keep + 0.1:
        return None
    tail = e - group[-1][0]
    x, y = (a + keep - tail, group[-1][0]) if len(group) > 1 and tail < keep / 2 else (a + keep / 2, e - keep / 2)
    mid = lambda w: (w["start"] + w["end"]) / 2
    if prev:
        x = max(x, mid(prev[-1]) + 1 / fps)
    nxt = next((w for w in words if w["end"] > e + 0.02), None)
    if nxt:
        y = min(y, mid(nxt) - 1 / fps)
    f = lambda v: round(v * fps) / fps
    return (f(x), f(y), keep, sent) if f(y) - f(x) >= 1 / fps else None


def phrases(words: list[dict], a: float, b: float) -> list[tuple[float, float, str]]:
    """a–b 里的字，隔不到 GAP 秒的连成一句：[(起, 止, 字)]"""
    out: list[list] = []
    for w in words:
        if w["end"] <= a or w["start"] >= b:
            continue
        if out and w["start"] - out[-1][1] < GAP:
            out[-1][1], out[-1][2] = w["end"], out[-1][2] + w["word"]
        else:
            out.append([w["start"], w["end"], w["word"]])
    return [tuple(p) for p in out]


def rough_words(mapping: dict, at_map) -> list[dict]:
    """粗剪的逐字时间（cut.py 按剪辑映射重定时的那份，粗剪旁边同名 .words.json）；没有就空"""
    media = at_map(mapping["output"])
    wj = media.with_name(media.stem + ".words.json")
    return [w for s in load_json(wj)["segments"] for w in s["words"]] if wj.exists() else []


def look(mapping: dict, at_map, a: float, b: float) -> list[str]:
    """「看 a-b」要打印的几行"""
    media = at_map(mapping["output"])
    words = rough_words(mapping, at_map)
    t = lambda x: fmt_time(x, 2)
    lines = [f"[看] 粗剪 {t(a)}–{t(b)}（{media.name}）"]
    ph = phrases(words, a, b)
    lines += [f"  {'字' if i == 0 else '  '}   {t(s)}–{t(e)}  {w}" for i, (s, e, w) in enumerate(ph)] or ["  字   （这段没有逐字转写）"]
    groups = pause_groups(silences(media, a, b, SHORT_SIL), words)
    if not groups:
        lines.append("  静音 （没有 0.1 秒以上的停顿）")
    for i, g in enumerate(groups):
        s, e = g[0][0], g[-1][1]
        bursts = "、".join(f"{t(p[1])}–{t(q[0])}" for p, q in zip(g, g[1:]))
        desc = f"{t(s)}–{t(e)}（{e - s:.2f} 秒" + (f"，中间夹着没字的短响 {bursts}，像咂嘴、吸气；{t(e)} 开口）" if bursts else "）")
        edge = s <= a + 0.02 or e >= b - 0.02
        lines.append(f"  {'静音' if i == 0 else '    '} {desc}" + ("（贴着窗口边，放宽了再看）" if edge else ""))
        sug = None if edge else suggest(g, words, mapping.get("fps", 30))
        if sug:
            x, y, keep, sent = sug
            lines.append(f"       → 压到正常气口（{'句末' if sent else '句内'}留 {keep:.2f} 秒）：删 {fmt_time(x)}-{fmt_time(y)}")
    cuts = [(p, c) for p, c in cut_positions(mapping) if a <= p <= b]
    lines += [f"  {'剪点' if i == 0 else '    '} {t(p)}（清单第 {'、'.join(map(str, c['n']))} 行，那里剪掉了 {c['end'] - c['start']:.2f} 秒）" for i, (p, c) in enumerate(cuts)]
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mapping", type=Path, help="粗剪旁边的 剪辑映射.json")
    ap.add_argument("ops", nargs="+", help="看 a-b / 删 a-b / 留 t，可以写多组")
    ap.add_argument("--list", type=Path, help="剪切清单.md，默认剪辑映射里记的那份（老映射没记：同步素材旁边那份）")
    a = ap.parse_args()
    mapping = load_json(a.mapping)
    at_map = lambda p: a.mapping.parent / p   # 剪辑映射里的路径相对它自己的文件夹；老映射写的绝对路径照样认
    md_path = a.list or (at_map(mapping["cutlist"]) if mapping.get("cutlist") else at_map(mapping["source"]).parent / "剪切清单.md")
    if len(a.ops) % 2:
        sys.exit("操作要成对写：看 a-b / 删 a-b / 留 t")
    def span(arg):
        parts = re.split(r"\s*[-–—~]\s*(?=\d)", arg, maxsplit=1)
        if len(parts) != 2: raise ValueError("要写成 起-止，比如 01:48.1-01:48.5")
        return parse_time(parts[0]), parse_time(parts[1])
    dels, keeps_at, looks = [], [], []
    for op, arg in zip(a.ops[::2], a.ops[1::2]):
        try:
            if op == "删":
                dels.append(span(arg))
            elif op == "留":
                keeps_at.append(parse_time(arg))
            elif op == "看":
                looks.append(span(arg))
            else:
                sys.exit(f"不认识的操作「{op}」：只有 看 / 删 / 留")
        except ValueError as e:
            sys.exit(f"「{op} {arg}」：{e}")
    if looks:
        if dels or keeps_at: sys.exit("「看」和「删 / 留」分两次跑：先看，定好再改")
        for x, y in looks:
            print("\n".join(look(mapping, at_map, x, y)))
        return
    try:
        text, notes = edit(md_path.read_text(encoding="utf-8"), mapping, dels, keeps_at, rough_words(mapping, at_map))
    except ValueError as e:
        sys.exit(str(e))
    tmp = md_path.with_name(md_path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, md_path)
    print(f"[edit_cuts] {md_path}")
    for n in notes:
        print("  " + n)
    print("接着重剪：在 工具/video-render 下 python scripts/recut.py <期号>")


if __name__ == "__main__":
    main()
