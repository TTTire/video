"""按剪切清单剪成片：边界吸附到音频最安静处、再对齐到整帧，一条 ffmpeg filter_complex 输出；可选把字幕重定时。

用法: python scripts/cut.py <同步后视频> <剪切清单.md> [--words words.json] [--out 成片路径]
      [--height 1080] [--fps 30] [--snap 0.3] [--margin 0.08] [--encoder auto|h264_nvenc|h264_videotoolbox|libx264]
（Mac 上用 python3。--encoder auto：Windows 试 h264_nvenc、Mac 试 h264_videotoolbox，试编不成就 libx264。）

剪完把清单头部的状态行改成 `状态: 已执行（成片 mm:ss.sss）`。剪辑映射.json 里的路径都相对它自己所在的文件夹（换机器也认）。
"""
from __future__ import annotations

import argparse
import math
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (ENCODERS, cutlist_cells, ensure_venv, ffmpeg_bin, ffprobe_json, fmt_srt_time, fmt_time,  # noqa: E402
                     h264_args, load_json, media_duration, parse_time, pick_h264_encoder, read_audio, rel_path, run,
                     set_status, write_json, write_text)

ensure_venv()
import numpy as np  # noqa: E402

DELETE_WORDS = {"删", "删除", "剪", "cut", "x", "✓"}
EXACT_TYPES = {"审看"}   # edit_cuts.py 按用户的话、对着音频量好的范围：不吸附，只对齐到整帧
MERGE_GAP = 0.25
FRAME = 0.02  # RMS 帧长（秒）


# ---------------------------------------------------------------- 清单解析
def parse_cutlist(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = cutlist_cells(line)
        if cells is None:
            continue
        try:
            start, end = parse_time(cells[1]), parse_time(cells[2])
        except ValueError as e:
            print(f"[cut] 跳过第 {cells[0]} 行：{e}")
            continue
        action = cells[6].strip().lower()
        rows.append({"n": int(cells[0]), "start": start, "end": end, "type": cells[4], "note": cells[5],
                     "delete": action in DELETE_WORDS})
    return rows


# ---------------------------------------------------------------- 边界吸附
def rms_db(audio: np.ndarray, sr: int) -> np.ndarray:
    n = int(sr * FRAME)
    frames = len(audio) // n
    x = audio[:frames * n].reshape(frames, n)
    return 20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1e-7)


QUIET_BAND_DB = 10.0  # 比窗内最低 RMS 高不超过这么多的帧算"安静区"


def quiet_run(t: float, db: np.ndarray, radius: float) -> tuple[float, float]:
    """边界 t ±radius 内，包含最低 RMS 帧的连续安静区 [l, r]（秒）。"""
    lo = max(0, int((t - radius) / FRAME))
    hi = min(len(db) - 1, int((t + radius) / FRAME))
    if hi <= lo:
        return t, t
    seg = db[lo:hi + 1]
    i = int(seg.argmin())
    thr = seg[i] + QUIET_BAND_DB
    l = i
    while l > 0 and seg[l - 1] <= thr:
        l -= 1
    r = i
    while r < len(seg) - 1 and seg[r + 1] <= thr:
        r += 1
    return (lo + l) * FRAME, (lo + r + 1) * FRAME


def snap_start(t: float, db: np.ndarray, radius: float, margin: float) -> tuple[float, float, float]:
    """删除段起点：落在安静区里，离前面保留的话音至少 margin；提议值本身在安静区内就尊重提议。
    返回 (吸附值, 允许下限, 允许上限)，对齐整帧时尽量不出这个范围。"""
    l, r = quiet_run(t, db, radius)
    lo_ok, hi_ok = l + margin, max(l + margin, r - margin)
    return min(max(t, lo_ok), hi_ok), lo_ok, hi_ok


def snap_end(t: float, db: np.ndarray, radius: float, margin: float) -> tuple[float, float, float]:
    """删除段终点：落在安静区里，离后面保留的话音起点至少 margin。返回值同 snap_start。"""
    l, r = quiet_run(t, db, radius)
    hi_ok, lo_ok = r - margin, min(l, r - margin)
    return min(max(t, lo_ok), hi_ok), lo_ok, hi_ok


def on_frame(t: float, lo: float, hi: float, fps: int) -> float:
    """t 取到最近的整帧（1/fps 的整数倍）；最近的整帧出了 [lo, hi] 就改取范围里离 t 最近的整帧，范围里没有整帧才只管最近。"""
    k = round(t * fps)
    k_lo, k_hi = math.ceil(lo * fps - 1e-6), math.floor(hi * fps + 1e-6)
    if k_lo <= k_hi:
        k = min(max(k, k_lo), k_hi)
    return k / fps


def plan_cuts(rows: list[dict], db: np.ndarray, duration: float, radius: float, margin: float,
              fps: int) -> list[dict]:
    """删除段：吸附到安静区，再对齐到整帧（离话音 ≥ margin 的范围里取最近的整帧），相距 < MERGE_GAP 的合并。
    片头（≤ 0.05s）对齐到 0，片尾（离结尾 ≤ 0.05s）对齐到源结尾。「审看」行不吸附，只取最近的整帧。"""
    cuts = []
    for r in rows:
        if not r["delete"]:
            continue
        if r["type"] in EXACT_TYPES:
            a, b = round(r["start"] * fps) / fps, round(r["end"] * fps) / fps
        else:
            a = on_frame(*snap_start(r["start"], db, radius, margin), fps)
            b = on_frame(*snap_end(r["end"], db, radius, margin), fps)
        if r["start"] <= 0.05:
            a = 0.0
        if r["end"] >= duration - 0.05:
            b = duration
        if b - a < 0.04:
            print(f"[cut] 第 {r['n']} 行吸附后太短（{b - a:.3f}s），跳过")
            continue
        cuts.append({"n": [r["n"]], "orig": [r["start"], r["end"]], "start": max(0.0, a), "end": min(duration, b)})
    cuts.sort(key=lambda c: c["start"])
    merged: list[dict] = []
    for c in cuts:
        if merged and c["start"] - merged[-1]["end"] < MERGE_GAP:
            merged[-1]["end"] = max(merged[-1]["end"], c["end"])
            merged[-1]["n"] += c["n"]
            merged[-1]["orig"] = [merged[-1]["orig"][0], max(merged[-1]["orig"][1], c["orig"][1])]
        else:
            merged.append(c)
    return merged


def keep_segments(cuts: list[dict], duration: float, fps: int) -> list[dict]:
    """保留段：源区间 → 成片区间。按帧号算，src/dst 都是 1/fps 的整数倍；源结尾不在整帧上就截到最后一个整帧。"""
    last = math.floor(duration * fps + 1e-6)
    spans, pos, t = [], 0, 0
    for c in cuts:
        a, b = round(c["start"] * fps), min(round(c["end"] * fps), last)
        if a > pos:
            spans.append((pos, a, t))
            t += a - pos
        pos = max(pos, b)
    if last > pos:
        spans.append((pos, last, t))
    return [{"src_start": a / fps, "src_end": b / fps, "dst_start": d / fps, "dst_end": (d + b - a) / fps}
            for a, b, d in spans]


# ---------------------------------------------------------------- 渲染
def render(src: Path, keeps: list[dict], out: Path, height: int, fps: int, enc: str) -> None:
    """先把视频转成 fps 帧/秒再按整帧边界 trim：每段画面帧数 = 段长 × fps，和音频一样长，接缝处不错位。"""
    parts, labels = [], []
    for i, k in enumerate(keeps):
        a, b = k["src_start"], k["src_end"]
        parts.append(f"[0:v]fps={fps}:start_time=0,trim=start={a:.6f}:end={b:.6f},setpts=PTS-STARTPTS[v{i}]")
        parts.append(f"[0:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    parts.append("".join(labels) + f"concat=n={len(keeps)}:v=1:a=1[vc][ac]")
    parts.append(f"[vc]scale=-2:{height}:flags=lanczos,fps={fps},format=yuv420p[v]")
    parts.append("[ac]aresample=48000[a]")
    run([ffmpeg_bin(), "-nostdin", "-i", str(src), "-filter_complex", ";".join(parts),
         "-map", "[v]", "-map", "[a]", *h264_args(enc), "-c:a", "aac", "-b:a", "192k",
         "-movflags", "+faststart", str(out)])


# ---------------------------------------------------------------- 字幕重定时
REMAP_TOL = 1e-6


def find_keep(t: float, keeps: list[dict], tol: float = REMAP_TOL) -> dict | None:
    """找到覆盖源时间 t 的保留段（统一容差，避免整帧边界 1e-14 浮点误差漏判）。"""
    for k in keeps:
        if k["src_start"] - tol <= t <= k["src_end"] + tol:
            return k
    return None


def remap(t: float, keeps: list[dict]) -> float | None:
    k = find_keep(t, keeps)
    if k is None:
        return None
    clamped = min(max(t, k["src_start"]), k["src_end"])
    return k["dst_start"] + (clamped - k["src_start"])


UNSURE_RE = re.compile(r"^(- U\d+ )([\d:.]+)（(.*?)(?:，粗剪 [^）]*)?）：")


def rough_pos(cut: dict, keeps: list[dict]) -> float:
    """剪点在粗剪上的位置：剪点前面那段保留的结尾（从片头剪起的是 0）"""
    return next((k["dst_end"] for k in keeps if abs(k["src_end"] - cut["start"]) < 1e-3), 0.0)


def mark_unsure(md: str, cuts: list[dict], keeps: list[dict]) -> tuple[str, int]:
    """剪切清单「## 拿不准」一节每条注上它在粗剪上的位置（清单里的时间是同步素材的，问用户要说粗剪上的）→ (新清单, 注了几条)。
    这条的行剪掉了（或时间落在剪掉的段里）写「粗剪 mm:ss.s 处剪掉了」，没剪写「粗剪 mm:ss.s」；重剪再跑会换成新位置。"""
    head, sep, tail = md.partition("\n## 拿不准\n")
    if not sep:
        return md, 0
    n = 0

    def at(m: re.Match) -> str:
        nonlocal n
        t = parse_time(m.group(2))
        row = re.match(r"第 (\d+) 行", m.group(3))
        cut = next((c for c in cuts if (row and int(row.group(1)) in c["n"]) or c["start"] - 1e-3 <= t < c["end"] - 1e-3), None)
        if cut:
            where = f"粗剪 {fmt_time(rough_pos(cut, keeps), 1)} 处剪掉了"
        else:
            pos = remap(t, keeps)
            where = f"粗剪 {fmt_time(pos, 1)}" if pos is not None else "粗剪里没有"
        n += 1
        return f"{m.group(1)}{m.group(2)}（{m.group(3)}，{where}）："

    return head + sep + "\n".join(UNSURE_RE.sub(at, line, count=1) for line in tail.split("\n")), n


def retime_words(data: dict, keeps: list[dict]) -> dict:
    segs = []
    for s in data["segments"]:
        words = []
        for w in s["words"]:
            mid = (w["start"] + w["end"]) / 2
            k = find_keep(mid, keeps)
            if k is None:
                continue
            ns = remap(w["start"], keeps)
            ne = remap(w["end"], keeps)
            # 跨边界的词：被删掉的那半截裁掉（直接复用 mid 命中的保留段 k，避免二次无容差查找报 StopIteration）
            if ns is None:
                ns = k["dst_start"]
            if ne is None:
                ne = k["dst_end"]
            words.append({**w, "start": round(ns, 3), "end": round(max(ne, ns + 0.01), 3)})
        if not words:
            continue
        segs.append({"id": len(segs), "start": words[0]["start"], "end": words[-1]["end"],
                     "text": "".join(w["word"] for w in words).strip(), "words": words})
    return {**data, "segments": segs, "retimed_from": data.get("media")}


CUE_MAX_CHARS = 20
CUE_BREAK = "。？！；?!;，,、…"


def cues_from_segments(segs: list[dict]) -> list[dict]:
    """Whisper 的段常常 30–40 秒一条，字幕按标点切成 ≤ CUE_MAX_CHARS 字的小条。"""
    cues = []
    for s in segs:
        cur: list[dict] = []

        def flush():
            if cur:
                text = "".join(w["word"] for w in cur).strip().rstrip("，,、;；")
                cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": text})
                cur.clear()

        for w in s["words"]:
            cur.append(w)
            n = len(re.sub(r"[\s" + re.escape(CUE_BREAK) + "]", "", "".join(x["word"] for x in cur)))
            if w["word"].strip()[-1:] in CUE_BREAK and n >= 6:
                flush()
            elif n >= CUE_MAX_CHARS:
                flush()
        flush()
    return cues


def write_srt(cues: list[dict], path: Path) -> None:
    lines = []
    for i, s in enumerate(cues, 1):
        end = max(s["end"], s["start"] + 0.3)
        if i < len(cues) and end > cues[i]["start"]:
            end = max(cues[i]["start"] - 0.001, s["start"] + 0.1)
        lines += [str(i), f"{fmt_srt_time(s['start'])} --> {fmt_srt_time(end)}", s["text"], ""]
    write_text(path, "\n".join(lines), newline="\r\n")  # srt 按惯例用 CRLF，两台机器写出来一样


# ---------------------------------------------------------------- 主流程
def av_duration(path: Path) -> float:
    """画面和声音都有的那段多长：取音视频流时长的最小值。容器时长按最长的流算，画面常比声音早结束一帧，
    按容器时长剪会让最后一段少一帧、成片帧数对不上。"""
    durs = [float(s["duration"]) for s in ffprobe_json(path).get("streams", [])
            if s.get("codec_type") in ("video", "audio") and s.get("duration")]
    return min(durs) if durs else media_duration(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("cutlist", type=Path, help="剪切清单.md（只执行 处理=删 的行）")
    ap.add_argument("--words", type=Path, help="转写 words.json，给了就同时输出重定时的 words.json 与 srt")
    ap.add_argument("--out", type=Path, help="成片路径，默认 <视频目录>/<名>-成片.mp4")
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--snap", type=float, default=0.3, help="边界吸附搜索半径秒（默认 0.3）")
    ap.add_argument("--margin", type=float, default=0.08, help="吸附后各留多少秒余量（默认 0.08）")
    ap.add_argument("--encoder", default="auto", choices=["auto", *ENCODERS])
    args = ap.parse_args()

    video = args.video.resolve()
    out = (args.out or video.parent / f"{video.stem}-成片.mp4").resolve()
    duration = av_duration(video)
    rows = parse_cutlist(args.cutlist)
    dels = [r for r in rows if r["delete"]]
    print(f"[cut] 清单 {len(rows)} 行，执行 {len(dels)} 行；源时长 {fmt_time(duration)}")

    t0 = time.time()
    db = rms_db(read_audio(video, 16000), 16000)
    cuts = plan_cuts(dels, db, duration, args.snap, args.margin, args.fps)
    keeps = keep_segments(cuts, duration, args.fps)
    removed = sum(c["end"] - c["start"] for c in cuts)
    new_dur = keeps[-1]["dst_end"] if keeps else 0.0
    frames = round(new_dur * args.fps)
    for c in cuts:
        fa, fb = round(c["start"] * args.fps), round(c["end"] * args.fps)
        print(f"  删 #{','.join(map(str, c['n']))}: {fmt_time(c['orig'][0])}–{fmt_time(c['orig'][1])} "
              f"→ 实际 {fmt_time(c['start'])}–{fmt_time(c['end'])}"
              f"（第 {fa}–{'结尾' if c['end'] >= duration else fb} 帧，{c['end'] - c['start']:.3f}s；粗剪 {fmt_time(rough_pos(c, keeps), 1)} 处）")
    print(f"[cut] 删 {len(cuts)} 段共 {removed:.2f}s，保留 {len(keeps)} 段，成片 {fmt_time(new_dur)}"
          f"（{frames} 帧 @ {args.fps}fps，分析 {time.time() - t0:.1f}s）")

    enc = pick_h264_encoder() if args.encoder == "auto" else args.encoder
    t0 = time.time()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp" + out.suffix)   # 先编到临时文件：帧数对了才换掉旧粗剪（旧的可能正开在播放器里）
    render(video, keeps, tmp, args.height, args.fps, enc)
    print(f"[cut] 编码 {enc}，{time.time() - t0:.1f}s → {tmp.name}")
    got = int(next((s for s in ffprobe_json(tmp)["streams"] if s.get("codec_type") == "video"), {}).get("nb_frames", -1))
    if got != frames:   # 帧数不对，起点表、字幕、出镜层全都对不上；剪辑映射和清单状态都不写
        tmp.unlink(missing_ok=True)
        sys.exit(f"[cut] 成片 {got} 帧，应为 {frames}：剪辑映射没写。重跑一遍；还不对就加 --encoder libx264")
    try:
        tmp.replace(out)
    except PermissionError:
        sys.exit(f"[cut] {out.name} 被别的程序开着（播放器、剪映），换不了：关掉再重跑同一条命令（剪好的在 {tmp.name}，剪辑映射还没改）")
    print(f"[cut] → {out}")

    base = out.parent  # 剪辑映射.json 所在文件夹；路径都相对它记，Windows / Mac 换着用都认
    write_json(base / "剪辑映射.json", {
        "source": rel_path(video, base), "output": rel_path(out, base), "source_duration": duration,
        "output_duration": new_dur, "fps": args.fps, "output_frames": frames,
        "cutlist": rel_path(args.cutlist.resolve(), base),
        "words": rel_path(args.words.resolve(), base) if args.words else None,
        "params": {"snap": args.snap, "margin": args.margin, "height": args.height},   # 重剪（video-render 的 recut.py）照这几个参数剪，剪点才不会整体挪
        "cuts": cuts, "keeps": keeps})
    status = f"已执行（成片 {fmt_time(new_dur)}）"
    md, marked = mark_unsure(set_status(args.cutlist.read_text(encoding="utf-8"), status), cuts, keeps)
    write_text(args.cutlist, md)
    print(f"[cut] 清单状态 → {status}" + (f"；拿不准 {marked} 条注上了粗剪上的位置" if marked else ""))
    if args.words:
        data = load_json(args.words)
        retimed = retime_words(data, keeps)
        retimed["media"] = rel_path(out, out.parent)
        retimed["retimed_from"] = rel_path(video, out.parent)
        retimed["duration"] = round(new_dur, 3)
        write_json(out.with_name(out.stem + ".words.json"), retimed)
        cues = cues_from_segments(retimed["segments"])
        write_srt(cues, out.with_suffix(".srt"))
        print(f"[cut] 字幕重定时：{len(retimed['segments'])} 段 → {len(cues)} 条 srt → {out.with_suffix('.srt').name}")


if __name__ == "__main__":
    main()
