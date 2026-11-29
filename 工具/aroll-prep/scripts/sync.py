"""把录音笔音频对齐到相机视频：互相关找偏移 + 钟漂，换音轨、响度归一，输出同步片段与报告。

用法: python scripts/sync.py <选题文件夹 或 原片文件夹> [--out 输出目录] [--concat] [--dry-run]
      [--pair 相机=录音笔 ...] [--recorder 指定录音笔文件] [--allow-jumps]
      [--win 60] [--drift-threshold-ms 20] [--no-loudnorm]
（Mac 上用 python3。）给选题文件夹就用它下面的 原片/；输出默认在原片文件夹旁边的 同步/（= <选题>/同步/）。

多段相机 + 多条录音笔时自动配对：每段相机对每条录音笔做全长互相关，取最像的一条；最像的也拿不准
（主/次峰 < 2）或者第二像的也差不多像，就停下列出候选，用 --pair 手动指定。配好后逐窗核对偏移，
前后不一致（录音笔丢样）也停下，确认能接受再加 --allow-jumps。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (AUDIO_EXT, VIDEO_EXT, ensure_venv, ffmpeg_bin, ffprobe_json, fmt_time, h264_args,  # noqa: E402
                     media_duration, pick_h264_encoder, python_cmd, read_audio, rel_path, run, stream_kinds,
                     video_params, write_json, write_text)

ensure_venv()
import numpy as np  # noqa: E402

SR = 8000               # 分析采样率
BAND = (300.0, 3000.0)  # 人声带通
MAX_PPM = 500.0         # 钟漂物理上限（超过视为误匹配）
MIN_CONF, MIN_PEAK = 2.0, 0.05  # 首窗 主/次峰、峰值低于这个算拿不准，要人工确认
SCAN_WIN, SCAN_SEARCH = 10.0, 0.1  # 逐窗核对：10s 窗，在对齐结果预测的位置 ±100ms 内找局部偏移
JUMP_MS = 5.0           # 逐窗残差（3 窗中值平滑后）最大最小相差超过这么多 ms 算前后不一致（录音笔丢样会这样）


# ---------------------------------------------------------------- 信号处理
def bandpass(x: np.ndarray, sr: int, lo: float, hi: float, chunk: int = 1 << 20, pad: int = 4096) -> np.ndarray:
    """分块 FFT 掩膜带通（块间留 pad 重叠，取中段），避免整条 1 小时音频一次 FFT 吃内存。"""
    x = x.astype(np.float64, copy=False)
    out = np.empty_like(x)
    n = len(x)
    for s in range(0, n, chunk):
        a, b = max(0, s - pad), min(n, s + chunk + pad)
        seg = x[a:b]
        X = np.fft.rfft(seg)
        f = np.fft.rfftfreq(len(seg), 1.0 / sr)
        X[(f < lo) | (f > hi)] = 0
        y = np.fft.irfft(X, n=len(seg))
        out[s:min(n, s + chunk)] = y[s - a: s - a + min(chunk, n - s)]
    return out


def preprocess(x: np.ndarray, sr: int) -> np.ndarray:
    y = bandpass(x, sr, *BAND)
    y -= y.mean()
    peak = np.abs(y).max()
    return y / peak if peak > 0 else y


def xcorr_ncc(short: np.ndarray, long: np.ndarray, lag_lo: int | None = None, lag_hi: int | None = None):
    """归一化互相关（overlap-save）。返回 (lags, ncc)。lag = short[0] 对齐到 long 的下标，可为负。"""
    L = len(short)
    if lag_lo is None:
        lag_lo = -(L - 1)
    if lag_hi is None:
        lag_hi = len(long) - 1
    lag_lo = max(lag_lo, -(L - 1))
    lag_hi = min(lag_hi, len(long) - 1)
    nlags = lag_hi - lag_lo + 1
    if nlags <= 0:
        return np.array([0]), np.array([0.0])
    # y[k] 对应 long[k + lag_lo]
    front = max(0, -lag_lo)
    src = long[max(0, lag_lo): lag_hi + L]
    y = np.zeros(nlags + L - 1, dtype=np.float64)
    y[front:front + len(src)] = src[:len(y) - front]

    B = 1 << max(16, math.ceil(math.log2(4 * L)))
    step = B - L + 1
    S = np.conj(np.fft.rfft(short, B))
    corr = np.empty(nlags, dtype=np.float64)
    for s in range(0, nlags, step):
        blk = y[s: s + B]
        c = np.fft.irfft(np.fft.rfft(blk, B) * S, B)
        m = min(step, nlags - s)
        corr[s:s + m] = c[:m]
    # 局部能量归一
    cs = np.concatenate([[0.0], np.cumsum(y * y)])
    e_long = cs[L:L + nlags] - cs[:nlags]
    e_short = float(np.dot(short, short))
    floor = 0.05 * float(e_long.mean()) + 1e-12
    ncc = corr / np.sqrt(e_short * np.maximum(e_long, floor))
    return np.arange(lag_lo, lag_hi + 1), ncc


def find_peak(lags: np.ndarray, ncc: np.ndarray, sr: int, excl_ms: float = 50.0):
    """主峰（亚采样抛物线插值）与 主峰/次峰 置信度。"""
    a = np.abs(ncc)
    i = int(a.argmax())
    peak = float(a[i])
    if 0 < i < len(a) - 1 and peak > 0:
        y0, y1, y2 = a[i - 1], a[i], a[i + 1]
        den = y0 - 2 * y1 + y2
        frac = 0.5 * (y0 - y2) / den if den != 0 else 0.0
        frac = float(np.clip(frac, -1, 1))
    else:
        frac = 0.0
    excl = int(excl_ms / 1000 * sr)
    mask = a.copy()
    mask[max(0, i - excl): i + excl + 1] = 0
    second = float(mask.max()) if mask.size else 0.0
    conf = peak / second if second > 1e-9 else float("inf")
    return (lags[i] + frac) / sr, peak, conf


def pick_window(x: np.ndarray, sr: int, lo: float, hi: float, win: float) -> float:
    """在 [lo, hi] 秒范围内选能量最大的 win 秒窗口，返回窗口起点（秒）。"""
    if hi - lo <= win:
        return lo
    best, best_e = lo, -1.0
    for st in np.arange(lo, hi - win + 1e-6, 5.0):
        seg = x[int(st * sr): int((st + win) * sr)]
        e = float(np.dot(seg, seg))
        if e > best_e:
            best, best_e = st, e
    return float(best)


# ---------------------------------------------------------------- 对齐
def stretch(seg: np.ndarray, d: float) -> np.ndarray:
    """按钟漂 d（ppm×1e-6）拉伸一段相机音频，让它和录音笔同速。"""
    if d == 0.0:
        return seg
    n_new = int(round(len(seg) * (1 + d)))
    return np.interp(np.arange(n_new) / (1 + d), np.arange(len(seg)), seg)


def align(cam: np.ndarray, rec: np.ndarray, sr: int, win: float) -> dict:
    """返回 offset0（相机 t=0 对应录音笔的秒数）、ppm、置信度等。"""
    dur = len(cam) / sr
    windows: list[float] = []
    if dur <= win * 1.6:
        windows = [0.0]
        win_eff = dur
    else:
        win_eff = win
        windows.append(pick_window(cam, sr, 0.0, min(dur * 0.3, dur - win), win))
        if dur >= win * 3.5:
            windows.append(pick_window(cam, sr, dur * 0.4, dur * 0.6 + win, win))
        windows.append(pick_window(cam, sr, max(dur * 0.7, windows[0] + win), dur, win))
    windows = sorted(set(round(w, 3) for w in windows))

    def one(ws: float, d_est: float, coarse: float | None) -> dict:
        seg = stretch(cam[int(ws * sr): int((ws + win_eff) * sr)], d_est)
        if coarse is None:
            lags, ncc = xcorr_ncc(seg, rec)
        else:
            exp = (coarse + ws * (1 + d_est)) * sr
            tol = int((MAX_PPM * 1e-6 * dur + 0.5) * sr)
            lags, ncc = xcorr_ncc(seg, rec, int(exp - tol), int(exp + tol))
        lag_s, peak, conf = find_peak(lags, ncc, sr)
        return {"win_start": ws, "win_len": win_eff, "offset": lag_s - ws * (1 + d_est), "peak": peak, "conf": conf}

    def fit(res: list[dict]):
        good = [r for r in res if r["conf"] >= 1.5 and r["peak"] >= 0.03]
        if len(good) < 2 or res[0] not in good:
            return None, good
        t = np.array([r["win_start"] + r["win_len"] / 2 for r in good])
        o = np.array([r["offset"] for r in good])
        slope, inter = np.polyfit(t, o, 1)
        return (float(slope), float(inter)), good

    # 1) 粗搜：首窗在全长录音笔里找偏移。钟漂会把长窗的峰抹平（300ppm×60s=18ms），
    #    所以按 ±MAX_PPM 的网格预先拉伸首窗，取峰值最高的一档作为钟漂初值。
    grid = [0.0] + [s * k * 1e-4 for k in range(1, int(MAX_PPM / 100) + 1) for s in (1, -1)]
    coarse_tries = [(d, one(windows[0], d, None)) for d in (grid if win_eff >= 20 else [0.0])]
    d_est, base = max(coarse_tries, key=lambda t: t[1]["peak"] * min(t[1]["conf"], 10.0))
    results = [base]
    out = {"windows": results, "offset0": base["offset"], "ppm": 0.0, "drift_ok": False,
           "conf": base["conf"], "peak": base["peak"], "warnings": [], "iterations": 0,
           "coarse_grid": [{"ppm": d * 1e6, "peak": r["peak"], "conf": r["conf"]} for d, r in coarse_tries]}
    if len(windows) < 2:
        if d_est != 0.0:
            out["warnings"].append(f"段太短无法测钟漂（粗搜网格最佳档 {d_est * 1e6:+.0f} ppm，未修正）")
    else:
        # 2) 以钟漂初值测全部窗口，线性拟合 偏移~时间 得残余钟漂，叠加后重测，收敛到 1ppm 以内
        for _ in range(4):
            results = [one(ws, d_est, base["offset"]) for ws in windows]
            out["iterations"] += 1
            fitted, good = fit(results)
            if fitted is None:
                bad = [f"{fmt_time(r['win_start'])}(主/次峰 {r['conf']:.2f})" for r in results if r not in good]
                out["warnings"].append("部分窗口置信度低，无法测钟漂: " + ", ".join(bad))
                break
            slope, inter = fitted
            if abs((d_est + slope) * 1e6) > MAX_PPM:
                out["warnings"].append(f"窗口间偏移差异过大（{(d_est + slope) * 1e6:.0f} ppm），不像钟漂，按首窗偏移、不修正")
                break
            d_est += slope
            base = results[0]
            out.update(offset0=inter, ppm=d_est * 1e6, drift_ok=True, windows=results,
                       conf=base["conf"], peak=base["peak"])
            if abs(slope * 1e6) < 1.0:
                break
        else:
            out["warnings"].append("钟漂迭代 4 次没收敛（几个窗口的偏移连不成一条直线，可能有跳变）")
    if base["conf"] < MIN_CONF or base["peak"] < MIN_PEAK:
        out["warnings"].insert(0, f"首窗置信度低（主/次峰 {base['conf']:.2f}，峰值 {base['peak']:.3f}），偏移可能不可靠")
    return out


# ---------------------------------------------------------------- 配对 / 逐窗核对
def score(res: dict) -> float:
    """配对得分 = 峰值 × 主/次峰（封顶 10），和粗搜挑钟漂档用的一样。"""
    return res["peak"] * min(res["conf"], 10.0)


def rank_recorders(cam: np.ndarray, recs: dict, sr: int, win: float) -> list[dict]:
    """相机段对每条录音笔各跑一次 align（全长互相关），按得分从高到低排；每项是 align 的结果加 rec（录音笔键）。"""
    return sorted(({"rec": k, **align(cam, x, sr, win)} for k, x in recs.items()), key=score, reverse=True)


def pairing_problem(cands: list[dict]) -> str | None:
    """自动配对拿不准的原因：最佳的置信度低（不像同一场录音），或者次选也像。没问题返回 None。"""
    best = cands[0]
    if best["conf"] < MIN_CONF or best["peak"] < MIN_PEAK:
        return (f"最佳 {Path(str(best['rec'])).name} 主/次峰 {best['conf']:.2f}、峰值 {best['peak']:.3f}"
                f"（要 ≥ {MIN_CONF:g} 和 ≥ {MIN_PEAK:g}），不像同一场录音")
    if len(cands) > 1:
        sec = cands[1]
        if (sec["conf"] >= MIN_CONF and sec["peak"] >= MIN_PEAK) or score(sec) >= 0.5 * score(best):
            return (f"次选 {Path(str(sec['rec'])).name}（主/次峰 {sec['conf']:.2f}、峰值 {sec['peak']:.3f}）"
                    f"和最佳 {Path(str(best['rec'])).name}（{best['conf']:.2f}、{best['peak']:.3f}）一样像")
    return None


def scan_windows(cam: np.ndarray, rec: np.ndarray, sr: int, offset0: float, ppm: float) -> dict:
    """逐窗核对：按对齐结果（偏移 + 钟漂）在录音笔覆盖的相机时间里每隔 hop 秒取 SCAN_WIN 秒窗，在预测位置
    ±SCAN_SEARCH 内找局部偏移，残差 = 局部偏移 − 预测。可信窗（峰值够、没顶到搜索边）的残差做 3 窗中值平滑，
    最大最小差 > JUMP_MS 就算前后不一致：录音笔丢样会让残差在丢样处跳一下（AI07 的 0.wav 跳了两次各约 7ms）。"""
    d = ppm * 1e-6
    dur, rec_dur = len(cam) / sr, len(rec) / sr
    hop = max(5.0, dur / 120)
    lo, hi = max(0.0, -offset0 / (1 + d)), min(dur, (rec_dur - offset0) / (1 + d))
    tol = int(SCAN_SEARCH * sr)
    wins = []
    ws = lo
    while ws + SCAN_WIN <= hi + 1e-9:
        seg = stretch(cam[int(ws * sr): int((ws + SCAN_WIN) * sr)], d)
        exp = (offset0 + ws * (1 + d)) * sr
        lags, ncc = xcorr_ncc(seg, rec, int(exp) - tol, int(exp) + tol)
        lag_s, peak, _ = find_peak(lags, ncc, sr)
        wins.append({"t": round(float(ws) + SCAN_WIN / 2, 3), "res_ms": round(float(lag_s - exp / sr) * 1000, 3),
                     "peak": round(peak, 3), "edge": bool(abs(lag_s * sr - exp) >= tol - 2)})
        ws += hop
    thr = max(0.08, 0.4 * float(np.median([w["peak"] for w in wins]))) if wins else 0.0
    for w in wins:
        w["ok"] = w["peak"] >= thr and not w["edge"]
    ok = [w for w in wins if w["ok"]]
    out = {"win": SCAN_WIN, "hop": hop, "n": len(wins), "n_ok": len(ok), "flagged": False, "windows": wins}
    if len(ok) < 3:
        return out
    r = np.array([w["res_ms"] for w in ok])
    n = len(r)
    sm = np.array([np.median(r[min(max(i - 1, 0), n - 3): min(max(i - 1, 0), n - 3) + 3]) for i in range(n)])
    j = int(np.abs(np.diff(sm)).argmax())
    out.update(lo_ms=float(sm.min()), hi_ms=float(sm.max()), spread_ms=float(sm.max() - sm.min()),
               step_ms=float(sm[j + 1] - sm[j]), step_at=[ok[j]["t"], ok[j + 1]["t"]],
               flagged=bool(sm.max() - sm.min() > JUMP_MS))
    return out


# ---------------------------------------------------------------- ffmpeg 产出
def audio_chain(offset0: float, ppm: float, cam_dur: float, correct_drift: bool) -> str:
    parts = ["aresample=48000"]
    if offset0 >= 0:
        parts.append(f"atrim=start={offset0:.6f},asetpts=PTS-STARTPTS")
    else:
        parts.append(f"adelay=delays={int(round(-offset0 * 48000))}S:all=1")
    if correct_drift:
        d = ppm * 1e-6
        hi = 384000
        parts.append(f"aresample={hi},asetrate={int(round(hi * (1 + d)))},aresample=48000")
    parts.append(f"apad,atrim=end={cam_dur:.6f},asetpts=PTS-STARTPTS")
    return ",".join(parts)


def loudnorm_measure(rec: Path, chain: str) -> dict | None:
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-i", str(rec), "-af",
           chain + ",loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if not m:
        return None
    return json.loads(m.group(0))


TARGET_I, TARGET_TP = -16.0, -1.5


def loudnorm_stage(measured: dict | None) -> tuple[str, str]:
    """第二遍：能线性增益就用 loudnorm linear；线性增益会顶破 TP 时改用 volume + 前视限制器（loudnorm 会
    悄悄退回 dynamic 模式，语气词多的口播会被压得忽大忽小，且常达不到目标响度）。返回 (filter, 说明)。"""
    if not measured:
        return "", "未归一"
    mi, mtp, mlra = float(measured["input_i"]), float(measured["input_tp"]), float(measured["input_lra"])
    gain = TARGET_I - mi
    if mtp + gain <= TARGET_TP + 0.05:
        lra = max(11.0, math.ceil(mlra) + 1.0)  # linear 模式要求目标 LRA ≥ 源 LRA，否则退回 dynamic
        f = (f"loudnorm=I={TARGET_I}:TP={TARGET_TP}:LRA={lra:g}:linear=true:"
             f"measured_I={measured['input_i']}:measured_LRA={measured['input_lra']}:"
             f"measured_TP={measured['input_tp']}:measured_thresh={measured['input_thresh']}:"
             f"offset={measured['target_offset']}")
        return f, f"loudnorm linear（{mi:.1f}→{TARGET_I:.0f} LUFS，增益 {gain:+.1f}dB）"
    lim = 10 ** ((TARGET_TP - 1.0) / 20)  # 采样峰限制器 + AAC 过冲，留 1dB 余量
    f = f"volume={gain:.2f}dB,alimiter=limit={lim:.4f}:attack=5:release=50:level=false:latency=true"
    return f, (f"volume {gain:+.1f}dB + alimiter {TARGET_TP - 1.0}dBTP（源 {mi:.1f} LUFS / TP {mtp:.1f}，"
               f"线性增益会顶破真峰值，峰被压约 {mtp + gain - TARGET_TP:.1f}dB，成品响度会略低于目标）")


def write_synced(video: Path, rec: Path, out: Path, chain: str, loud: str) -> None:
    if loud:
        chain = chain + "," + loud
    run([ffmpeg_bin(), "-nostdin", "-i", str(video), "-i", str(rec),
         "-filter_complex", f"[1:a]{chain}[a]", "-map", "0:v:0", "-map", "[a]",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
         "-movflags", "+faststart", str(out)])


def first_speech(x: np.ndarray, sr: int) -> float:
    """第一段响度明显处（1 秒窗 RMS 比最大值低不超过 12dB）。"""
    n = len(x) // sr
    if n < 2:
        return 0.0
    rms = np.sqrt((x[:n * sr].reshape(n, sr) ** 2).mean(axis=1)) + 1e-9
    db = 20 * np.log10(rms)
    idx = np.nonzero(db >= db.max() - 12)[0]
    return float(idx[0]) if idx.size else 0.0


def write_lipcheck(synced: Path, start: float, out: Path) -> None:
    run([ffmpeg_bin(), "-nostdin", "-ss", f"{start:.3f}", "-t", "10", "-i", str(synced),
         "-vf", "scale=-2:1080", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
         "-c:a", "copy", str(out)])


def concat_all(files: list[Path], out: Path) -> str:
    params = [video_params(f) for f in files]
    same = all(p == params[0] for p in params)
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{f.resolve().as_posix()}'\n" for f in files), encoding="utf-8")
    if same:
        # 视频走 concat demuxer 直接 copy；音频不能跟着 copy：每段 AAC 开头的 priming 采样在接缝处不会被跳过，
        # 每过一个接缝音频就比画面晚约 21ms（AI04 四段拼完，第 4 段晚 94ms）。音频逐段解码，按该段视频时长补齐/截断后再拼，只编一次码。
        durs = [float(next(s for s in ffprobe_json(f)["streams"] if s["codec_type"] == "video")["duration"]) for f in files]
        # concat demuxer 输入按全部流里最早的时间戳（AAC priming，-0.0213s）整体平移，拿出来的视频因此从 +0.0213s 开始；音频补同样的延迟
        probe = json.loads(subprocess.run([ffmpeg_bin("ffprobe"), "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                                           "-show_entries", "stream=codec_type,start_time", "-of", "json"],
                                          capture_output=True, text=True, check=True).stdout)["streams"]
        st = {s["codec_type"]: float(s.get("start_time") or 0.0) for s in probe}
        shift = max(0.0, st.get("video", 0.0) - min(st.values()))
        fc = ";".join(f"[{i + 1}:a]aresample=48000,apad,atrim=end={d:.6f},asetpts=N/SR/TB[a{i}]" for i, d in enumerate(durs))
        fc += ";" + "".join(f"[a{i}]" for i in range(len(files))) + f"concat=n={len(files)}:v=0:a=1"
        fc += f",adelay=delays={round(shift * 48000)}S:all=1[a]" if shift > 0 else "[a]"
        run([ffmpeg_bin(), "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst),
             *[x for f in files for x in ("-i", str(f))], "-filter_complex", fc, "-map", "0:v:0", "-map", "[a]",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
        mode = "视频 copy + 音频逐段对齐后重编码（编码参数一致）"
    else:
        enc = pick_h264_encoder()
        h = params[0]["height"] or 1080
        inputs, fc = [], []
        for i, f in enumerate(files):
            inputs += ["-i", str(f)]
            fc.append(f"[{i}:v]scale=-2:{h},fps=30,setsar=1[v{i}];[{i}:a]aresample=48000[a{i}]")
        fc.append("".join(f"[v{i}][a{i}]" for i in range(len(files))) + f"concat=n={len(files)}:v=1:a=1[v][a]")
        run([ffmpeg_bin(), "-nostdin", *inputs, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]",
             *h264_args(enc), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
        mode = f"重编码 {enc}（编码参数不一致）"
    lst.unlink(missing_ok=True)
    return mode


# ---------------------------------------------------------------- 主流程
FOOTAGE = "原片"                             # 选题文件夹里放相机视频和录音笔的子文件夹（AGENTS.md）
OLD_FOOTAGE = ("粗剪素材", "未剪辑", "粗剪")   # 以前几期用过的名字


def footage_dir(folder: Path) -> Path:
    """给的是选题文件夹（下面有 原片/）就用 原片/；否则就当它本身是原片文件夹。选题文件夹（有 *-讲稿卡.md /
    *-发布清单.md）却没有 原片/ 时停下，不往顶层找：那里的成片、粗剪 mp4 也是有画面有声音的，会被当成相机段。"""
    if (folder / FOOTAGE).is_dir():
        return folder / FOOTAGE
    if any(folder.glob("*-讲稿卡.md")) or any(folder.glob("*-发布清单.md")):
        old = [n for n in OLD_FOOTAGE if (folder / n).is_dir()]
        hint = f"；以前几期放在 {old[0]}/ 的，直接给它：{python_cmd()} scripts/sync.py \"{folder / old[0]}\"" if old else ""
        sys.exit(f"[sync] {folder} 是选题文件夹，下面没有 {FOOTAGE}/：相机视频和录音笔放进 {FOOTAGE}/ 再跑{hint}")
    return folder


def classify(folder: Path) -> tuple[list[Path], list[Path]]:
    """原片文件夹里有画面又有声音的 = 相机段，只有声音的 = 录音笔；都按文件名排序。"""
    videos, audios = [], []
    for p in sorted(folder.iterdir(), key=lambda q: q.name.lower()):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext in VIDEO_EXT or ext in AUDIO_EXT:
            kinds = stream_kinds(p)
            if "video" in kinds and "audio" in kinds:
                videos.append(p)
            elif kinds == {"audio"}:
                audios.append(p)
    return videos, audios


def parse_pairs(specs: list[str], videos: list[Path], audios: list[Path]) -> dict[Path, Path]:
    """--pair 相机=录音笔 → {相机: 录音笔}。相机写文件名（带不带扩展名都行）；录音笔写原片文件夹里的文件名或路径。"""
    pairs = {}
    for spec in specs:
        cam, sep, rec = (s.strip() for s in spec.partition("="))
        if not sep or not cam or not rec:
            sys.exit(f"[sync] --pair 要写成 相机=录音笔（例如 --pair MVI_9131.MOV=0.wav），收到: {spec}")
        v = next((p for p in videos if cam.lower() in (p.name.lower(), p.stem.lower())), None)
        if v is None:
            sys.exit(f"[sync] --pair {spec}：没有叫 {cam} 的相机段；有: {', '.join(p.name for p in videos)}")
        a = next((p for p in audios if rec.lower() in (p.name.lower(), p.stem.lower())), None)
        if a is None and Path(rec).is_file():
            a = Path(rec).resolve()
        if a is None:
            sys.exit(f"[sync] --pair {spec}：找不到录音笔 {rec}；原片文件夹里有: {', '.join(p.name for p in audios) or '无'}")
        pairs[v] = a
    return pairs


def scan_desc(scan: dict | None) -> str:
    if not scan:
        return "-"
    if "spread_ms" not in scan:
        return f"可信窗不到 3 个（{scan['n_ok']}/{scan['n']}），没核对"
    return f"{scan['lo_ms']:+.1f} ~ {scan['hi_ms']:+.1f}ms（可信 {scan['n_ok']}/{scan['n']} 窗）"


def verdict(p: dict, allow_jumps: bool) -> str:
    if p["problem"]:
        return "✗ 配对拿不准"
    if p["scan"] and p["scan"]["flagged"]:
        return "! 前后不一致（--allow-jumps 放行）" if allow_jumps else "✗ 前后不一致"
    best = p["cands"][0]
    if best["conf"] < MIN_CONF or best["peak"] < MIN_PEAK:
        return f"! 置信度低（{p['how']} 指定，照常输出，看口型核对）"
    return "✓" if p["how"] == "自动" else f"✓（{p['how']}）"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="选题文件夹（用它下面的 原片/）或原片文件夹（相机 mp4/mov + 录音笔 wav/mp3/m4a/flac，可多条）")
    ap.add_argument("--out", type=Path, help="输出目录，默认原片文件夹旁边的 同步/（给选题文件夹时就是 <选题>/同步/）")
    ap.add_argument("--recorder", type=Path, help="全部相机段都用这条录音笔（不自动配对、不因置信度停）")
    ap.add_argument("--pair", action="append", metavar="相机=录音笔",
                    help="手动指定某段相机配哪条录音笔，可写多个；没写的段照常自动配对")
    ap.add_argument("--allow-jumps", action="store_true", help="逐窗偏移前后不一致（疑似录音笔丢样）也照常输出")
    ap.add_argument("--dry-run", action="store_true", help="只配对、打印配对表，不写任何文件")
    ap.add_argument("--concat", action="store_true", help="把全部同步段按文件名顺序拼成 A-roll-同步-全部.mp4")
    ap.add_argument("--win", type=float, default=60.0, help="互相关窗口秒数（默认 60）")
    ap.add_argument("--drift-threshold-ms", type=float, default=20.0, help="段尾累计钟漂超过多少 ms 才修正（默认 20）")
    ap.add_argument("--no-loudnorm", action="store_true", help="跳过响度归一")
    args = ap.parse_args()

    given = args.folder.resolve()
    folder = footage_dir(given)
    if folder != given:
        print(f"[sync] 原片: {given.name}/{FOOTAGE}/")
    out_dir = (args.out or folder.parent / "同步").resolve()
    videos, audios = classify(folder)
    if not videos:
        sys.exit(f"[sync] {folder} 里没有带音轨的相机视频")
    manual = parse_pairs(args.pair or [], videos, audios)
    pool = [args.recorder.resolve()] if args.recorder else audios
    if not pool and any(v not in manual for v in videos):
        sys.exit(f"[sync] {folder} 里没有纯音频的录音笔文件（可用 --recorder 指定）")
    mode = "--recorder" if args.recorder else "自动"

    t0 = time.time()
    rec_x: dict[Path, np.ndarray] = {}
    for r in [*pool, *manual.values()]:
        if r not in rec_x:
            rec_x[r] = preprocess(read_audio(r, SR), SR)
    rec_dur = {r: media_duration(r) for r in rec_x}
    print(f"[sync] 录音笔 {len(rec_x)} 条：{'、'.join(f'{r.name}（{fmt_time(rec_dur[r])}）' for r in rec_x)}；"
          f"相机段 {len(videos)} 个；读取+带通 {time.time() - t0:.1f}s")

    # 1) 配对：每段相机对候选录音笔逐条全长互相关，取得分最高的；再按对齐结果逐窗核对偏移前后是否一致
    t0 = time.time()
    plan = []
    for v in videos:
        cam_dur = media_duration(v)
        cam_raw = read_audio(v, SR)
        cam_x = preprocess(cam_raw, SR)
        if v in manual:
            how, cands = "--pair", rank_recorders(cam_x, {manual[v]: rec_x[manual[v]]}, SR, args.win)
        else:
            how, cands = mode, rank_recorders(cam_x, {r: rec_x[r] for r in pool}, SR, args.win)
        problem = pairing_problem(cands) if how == "自动" else None
        best = cands[0]
        scan = None if problem else scan_windows(cam_x, rec_x[best["rec"]], SR, best["offset0"], best["ppm"])
        lip = scan["step_at"][1] if scan and scan["flagged"] else first_speech(cam_raw, SR)   # 带着丢样放过的：取跳变之后那 10 秒
        plan.append({"video": v, "duration": cam_dur, "lip_start": min(lip, max(0.0, cam_dur - 10)),
                     "how": how, "cands": cands, "problem": problem, "scan": scan})
    print(f"[sync] 配对（{mode}{'，部分 --pair' if manual else ''}；用时 {time.time() - t0:.1f}s）：")
    for p in plan:
        b = p["cands"][0]
        alt = (f"次选 {p['cands'][1]['rec'].name} {p['cands'][1]['conf']:.2f}/{p['cands'][1]['peak']:.3f}"
               if len(p["cands"]) > 1 else "无次选")
        print(f"  {p['video'].name} → {b['rec'].name}  偏移 {b['offset0']:+.3f}s  钟漂 {b['ppm']:+.1f}ppm  "
              f"主/次峰 {b['conf']:.2f}  峰值 {b['peak']:.3f} | {alt} | 逐窗残差 {scan_desc(p['scan'])} | "
              f"{verdict(p, args.allow_jumps)}")

    bad_pair = [p for p in plan if p["problem"]]
    bad_jump = [p for p in plan if p["scan"] and p["scan"]["flagged"]]
    if bad_pair:
        print("[sync] 下面几段自动配对拿不准：")
        for p in bad_pair:
            print(f"  {p['video'].name}：{p['problem']}")
            print("    候选：" + "；".join(f"{c['rec'].name} 偏移 {c['offset0']:+.3f}s 主/次峰 {c['conf']:.2f} "
                                       f"峰值 {c['peak']:.3f}" for c in p["cands"]))
        hint = " ".join(f"--pair {p['video'].name}={p['cands'][0]['rec'].name}" for p in bad_pair)
        print(f"  听一下确认是哪条录音笔，再手动指定配对重跑：{python_cmd()} scripts/sync.py \"{folder}\" {hint}")
        print("  （--pair 可写多个，没写的段照常自动配对；全部相机都用同一条录音笔就用 --recorder 文件。"
              "不是正式口播的片段——调机位、试录、录音笔还没开——请移出原片文件夹）")
    if bad_jump and not args.allow_jumps:
        print("[sync] 下面几段逐窗偏移前后不一致（像录音笔丢样）：")
        for p in bad_jump:
            s, b = p["scan"], p["cands"][0]
            k = 1 + b["ppm"] * 1e-6
            t1, t2 = s["step_at"]
            print(f"  {p['video'].name} ↔ {b['rec'].name}：残差 {s['lo_ms']:+.1f} ~ {s['hi_ms']:+.1f}ms"
                  f"（相差 {s['spread_ms']:.1f}ms，容差 {JUMP_MS:g}ms），最大一跳 {s['step_ms']:+.1f}ms，"
                  f"在相机 {fmt_time(t1, 1)}–{fmt_time(t2, 1)}"
                  f"（录音笔 {fmt_time(b['offset0'] + t1 * k, 1)}–{fmt_time(b['offset0'] + t2 * k, 1)}）")
        print("  处理：在录音笔跳变处的句间停顿里补回丢掉的采样（复制一小段底噪，AI07 的 0.wav 就是这么补的）后重跑；"
              "确认能接受（几毫秒的差，口型看不出来）就加 --allow-jumps。")
    if bad_pair or (bad_jump and not args.allow_jumps):
        sys.exit("[sync] 停下了，没写任何文件")
    if args.dry_run:
        print("[sync] --dry-run：只配对，不写文件")
        return

    # 2) 产出：按配对结果换音轨、响度归一、口型核对
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, synced_files = [], []
    for p in plan:
        t1 = time.time()
        v, cam_dur, res = p["video"], p["duration"], p["cands"][0]
        rec = res["rec"]
        off, ppm = res["offset0"], res["ppm"]
        acc_ms = ppm * 1e-6 * cam_dur * 1000
        correct = res["drift_ok"] and abs(acc_ms) > args.drift_threshold_ms
        warns = list(res["warnings"])
        if p["scan"] and p["scan"]["flagged"]:
            warns.append(f"逐窗偏移前后相差 {p['scan']['spread_ms']:.1f}ms，疑似录音笔丢样（--allow-jumps 放行）")
        if off < 0:
            warns.append(f"录音笔比相机晚开机 {-off:.3f}s，开头补静音")
        if off + cam_dur * (1 + ppm * 1e-6) > rec_dur[rec] + 0.05:
            warns.append(f"录音笔比相机早停 {off + cam_dur - rec_dur[rec]:.1f}s，结尾补静音")

        chain = audio_chain(off, ppm, cam_dur, correct)
        measured = None if args.no_loudnorm else loudnorm_measure(rec, chain)
        if not args.no_loudnorm and measured is None:
            warns.append("loudnorm 第一遍测量失败，已跳过响度归一")
        loud_f, loud_desc = loudnorm_stage(measured)
        out_v = out_dir / f"{v.stem}-同步.mp4"
        write_synced(v, rec, out_v, chain, loud_f)
        write_lipcheck(out_v, p["lip_start"], out_dir / f"{v.stem}-口型核对.mp4")
        synced_files.append(out_v)

        row = {"file": v.name, "recorder": rel_path(rec, out_dir), "pairing": p["how"], "duration": cam_dur, "offset": off,
               "ppm": ppm, "acc_ms": acc_ms, "corrected": correct, "conf": res["conf"], "peak": res["peak"],
               "windows": res["windows"], "iterations": res["iterations"], "coarse_grid": res["coarse_grid"],
               "candidates": [{"recorder": rel_path(c["rec"], out_dir), "offset": c["offset0"], "ppm": c["ppm"], "conf": c["conf"],
                               "peak": c["peak"]} for c in p["cands"]],
               "scan": p["scan"], "warnings": warns, "lipcheck_start": p["lip_start"], "loudnorm": loud_desc,
               "loudnorm_measured": measured, "seconds": time.time() - t1}
        rows.append(row)
        print(f"[sync] {v.name} ← {rec.name}: 偏移 {off:+.3f}s  钟漂 {ppm:+.1f}ppm（段尾 {acc_ms:+.1f}ms，"
              f"{'已修正' if correct else '未修正'}） 置信度 {res['conf']:.2f}  响度: {loud_desc}  用时 {row['seconds']:.1f}s")
        for w in warns:
            print(f"        警告: {w}")

    concat_mode = None
    if args.concat and synced_files:
        concat_mode = concat_all(synced_files, out_dir / "A-roll-同步-全部.mp4")
        print(f"[sync] 已拼接 A-roll-同步-全部.mp4（{concat_mode}）")

    used = list(dict.fromkeys(p["cands"][0]["rec"] for p in plan))
    lines = ["# 同步报告", "",
             f"- 录音笔: {'、'.join(f'`{r.name}`（{fmt_time(rec_dur[r])}）' for r in used)}"
             f"（配对: {mode}{'，部分 --pair' if manual else ''}，见下表「录音笔」列）",
             f"- 原片文件夹: `{rel_path(folder, out_dir)}`（相对本报告；json 里的录音笔路径也都相对本报告）",
             f"- 分析: {SR}Hz 单声道，带通 {int(BAND[0])}–{int(BAND[1])}Hz，归一化互相关，窗口 {args.win:.0f}s；"
             f"钟漂修正阈值 {args.drift_threshold_ms:.0f}ms/段；逐窗核对 {SCAN_WIN:.0f}s 窗，残差相差 > {JUMP_MS:g}ms 算前后不一致", ""]
    if concat_mode:
        lines += [f"- 拼接: `A-roll-同步-全部.mp4`（{concat_mode}）", ""]
    lines += ["| 文件 | 录音笔 | 时长 | 偏移(s) | 钟漂(ppm) | 段尾累计(ms) | 修正 | 置信度(主/次峰) | 峰值 | 逐窗残差 | 警告 |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r, p in zip(rows, plan):
        lines.append(f"| {r['file']} | {Path(r['recorder']).name} | {fmt_time(r['duration'])} | {r['offset']:+.3f} | "
                     f"{r['ppm']:+.1f} | {r['acc_ms']:+.1f} | {'是' if r['corrected'] else '否'} | {r['conf']:.2f} | "
                     f"{r['peak']:.3f} | {scan_desc(p['scan'])} | {'；'.join(r['warnings']) or '-'} |")
    lines += ["", "## 配对", ""]
    for r, p in zip(rows, plan):
        lines.append(f"- **{r['file']}** → `{Path(r['recorder']).name}`（{r['pairing']}）。候选: "
                     + "；".join(f"{c['rec'].name} 偏移 {c['offset0']:+.3f}s 主/次峰 {c['conf']:.2f} 峰值 {c['peak']:.3f}"
                                for c in p["cands"]))
    lines += ["", "## 各窗口", ""]
    for r in rows:
        lines.append(f"- **{r['file']}**（口型核对片段起点 {fmt_time(r['lipcheck_start'])}；响度: {r['loudnorm']}；"
                     f"钟漂迭代 {r['iterations']} 次）")
        for w in r["windows"]:
            lines.append(f"  - 窗 {fmt_time(w['win_start'])}+{w['win_len']:.0f}s: 偏移 {w['offset']:+.4f}s，"
                         f"峰值 {w['peak']:.3f}，主/次峰 {w['conf']:.2f}")
        s = r["scan"]
        if s and "spread_ms" in s:
            lines.append(f"  - 逐窗核对（{s['win']:.0f}s 窗、每 {s['hop']:.0f}s）：可信 {s['n_ok']}/{s['n']} 窗，残差 "
                         f"{s['lo_ms']:+.1f} ~ {s['hi_ms']:+.1f}ms，最大一跳 {s['step_ms']:+.1f}ms"
                         f"（{fmt_time(s['step_at'][0], 1)}–{fmt_time(s['step_at'][1], 1)}）")
    lines += ["", "偏移 = 相机 t=0 对应录音笔的时间（正数表示录音笔先开机）。置信度 < 2 要人工用「口型核对」片段确认。", ""]
    write_text(out_dir / "同步报告.md", "\n".join(lines))
    write_json(out_dir / "同步报告.json", {"recorders": [rel_path(r, out_dir) for r in used], "segments": rows,
                                         "concat": concat_mode})
    print(f"[sync] 报告: {out_dir / '同步报告.md'}")


if __name__ == "__main__":
    main()
