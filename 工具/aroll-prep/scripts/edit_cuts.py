"""按粗剪上的时间改剪切清单：用户看粗剪说「几分几秒删 / 留」，换算回同步素材的时间写进 剪切清单.md，然后重剪。
用法（在 工具/aroll-prep 下，不用 venv）：
  python scripts/edit_cuts.py <剪辑映射.json> 删 01:47.56-01:47.96 [删 …] [留 03:26.0 …] [--list 剪切清单.md]
    删 a-b   粗剪上 a 到 b 这段删掉：换算成同步素材的时间，在清单末尾加一行（类型「审看」，处理 = 删）
    留 t     粗剪上 t 前后 0.6 秒内的那个剪点不剪了：把合成这个剪点的清单行都改成「留」
  时间都是粗剪（剪辑映射.json 的 output）上的：mm:ss.s、h:mm:ss.s 或秒。清单默认是同步素材旁边的 剪切清单.md。
改完重剪：在 工具/video-render 下 python scripts/recut.py <期号>（重剪粗剪，起点表、字的出现时间、字幕、时间轴跟着挪）。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import fmt_time, load_json, parse_time  # noqa: E402

NEAR = 0.6        # 「留 t」找剪点的范围（秒）
EPS = 1e-6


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


def edit(md: str, mapping: dict, dels: list[tuple[float, float]], keeps_at: list[float]) -> tuple[str, list[str]]:
    """→ (改过的清单全文, 每处改动的说明)"""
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
    add = []
    for a, b in dels:
        if b <= a:
            raise ValueError(f"删 {fmt_time(a, 2)}-{fmt_time(b, 2)}：结束要晚于开始")
        sa, sb = to_src(a, mapping["keeps"], "start"), to_src(b, mapping["keeps"], "end")
        add.append(f"| {n_next} | {fmt_time(sa)} | {fmt_time(sb)} | {sb - sa:.2f} | 审看 | 粗剪 {fmt_time(a, 2)}–{fmt_time(b, 2)} 删 | 删 |")
        notes.append(f"删 粗剪 {fmt_time(a, 2)}–{fmt_time(b, 2)}：清单加第 {n_next} 行，同步素材 {fmt_time(sa)}–{fmt_time(sb)}"
                     + (f"（跨过 {round(sb - sa - (b - a), 2)} 秒已经剪掉的）" if sb - sa - (b - a) > 0.05 else ""))
        n_next += 1
    lines[last + 1:last + 1] = add
    text = "\n".join(lines) + "\n"
    text = re.sub(r"^(\s*[-*]?\s*状态\s*[:：]\s*).*$", r"\g<1>草稿（审看改过，待重剪）", text, count=1, flags=re.M)
    return text, notes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mapping", type=Path, help="粗剪旁边的 剪辑映射.json")
    ap.add_argument("ops", nargs="+", help="删 a-b / 留 t，可以写多组")
    ap.add_argument("--list", type=Path, help="剪切清单.md，默认同步素材旁边那份")
    a = ap.parse_args()
    mapping = load_json(a.mapping)
    md_path = a.list or Path(mapping["source"]).parent / "剪切清单.md"
    if len(a.ops) % 2:
        sys.exit("操作要成对写：删 a-b / 留 t")
    dels, keeps_at = [], []
    for op, arg in zip(a.ops[::2], a.ops[1::2]):
        try:
            if op == "删":
                x, y = re.split(r"\s*[-–—~]\s*(?=\d)", arg, maxsplit=1)
                dels.append((parse_time(x), parse_time(y)))
            elif op == "留":
                keeps_at.append(parse_time(arg))
            else:
                sys.exit(f"不认识的操作「{op}」：只有 删 / 留")
        except ValueError as e:
            sys.exit(f"「{op} {arg}」：{e}")
    try:
        text, notes = edit(md_path.read_text(encoding="utf-8"), mapping, dels, keeps_at)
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
