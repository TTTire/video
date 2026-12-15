"""faster-whisper 转写（字级时间戳）。输出 <名>.words.json 与 <名>.转写.txt。

用法: python scripts/transcribe.py <视频或音频> [--hotwords "词1,词2"] [--model large-v3]
      [--device auto|cuda|cpu] [--out-dir 目录] [--no-vad] [--language zh]
（Mac 上用 python3。--device auto：Windows 有 N 卡走 cuda/float16，否则 CPU int8；Mac 没有 CUDA，一律 CPU。）
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (add_cuda_dlls, ensure_venv, fmt_time, pick_device, read_audio, rel_path, set_hf_env,  # noqa: E402
                     write_json, write_text)
from propose_cuts import (FRAME, HOP, SIL_DB, SR, Silence, is_hallucination, norm,  # noqa: E402
                          repair_words_with_silence, runs_below)

INITIAL_PROMPT = "以下是普通话的句子。"
RETRANSCRIBE_LEAD = 0.12
RETRANSCRIBE_TAIL = 2.5


def silence_from_audio(audio) -> Silence:
    """直接从已解码的 16kHz float32 音频计算静音段，不二次调用 ffmpeg。"""
    import numpy as np
    x = audio
    n, h = int(SR * FRAME), int(SR * HOP)
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    cs = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    starts = np.arange(0, len(x) - n + 1, h)
    db = 10 * np.log10((cs[starts + n] - cs[starts]) / n + 1e-12)
    return Silence(runs_below(db, SIL_DB, 0.05), len(x) / SR, db)


def splice_retranscribed_word(words: list[dict], idx: int, local_words: list[dict], sil_end: float) -> list[dict] | None:
    """把局部重转写出来的词（从静音结束后开口处起）拼回 words[idx] 位置：
    只在局部结果非幻觉、包含更多正文字符、且能对齐到 words[idx] 或紧邻后续词（不丢不乱）时替换；否则返回 None。"""
    if not local_words:
        return None
    full_text = "".join(w["word"] for w in local_words)
    if is_hallucination(full_text):
        return None
    orig_w = words[idx]
    orig_norm = norm(orig_w["word"])
    # 尝试在 local_words 里找到原词（或后一个词）作为右锚点，只保留静音后到锚点之间的新增词 + 锚点词
    next_norm = norm(words[idx + 1]["word"]) if idx + 1 < len(words) else ""
    cut_local = None
    for k in range(len(local_words) - 1, -1, -1):
        lk = norm(local_words[k]["word"])
        if not lk:
            continue
        if orig_norm and (lk == orig_norm or lk.endswith(orig_norm)) and local_words[k]["start"] >= sil_end - 0.08:
            # 若下一词也紧跟在 k+1 且匹配，确认锚点准确
            if not next_norm or (k + 1 < len(local_words) and norm(local_words[k + 1]["word"]).startswith(next_norm[:1])):
                cut_local = k + 1
                break
        if cut_local is None and orig_norm and lk == orig_norm and local_words[k]["end"] <= orig_w["end"] + 0.35:
            cut_local = k + 1
            break
    if cut_local is None:
        # 退而按时间窗口截取落在 [sil_end - 0.05, orig_w["end"] - 0.02] 内的局部词，避免吃进下一词
        sub = [w for w in local_words if w["end"] > sil_end - 0.05 and w["start"] < orig_w["end"] - 0.02]
    else:
        sub = local_words[:cut_local]
    if not sub:
        return None
    if len(norm("".join(w["word"] for w in sub))) <= len(orig_norm):
        return None
    seg_id = orig_w.get("seg")
    cleaned = []
    for w in sub:
        nw = {"word": w["word"], "start": round(max(sil_end, w["start"]), 3),
              "end": round(max(w["end"], max(sil_end, w["start"]) + 0.02), 3),
              "prob": round(float(w.get("prob", 1.0)), 3)}
        if seg_id is not None:
            nw["seg"] = seg_id
        cleaned.append(nw)
    return words[:idx] + cleaned + words[idx + 1:]


def postprocess_segments(segments: list[dict], audio=None, model=None, *,
                         language: str = "zh", beam_size: int = 5, hotwords: str | None = None) -> tuple[list[dict], int, int]:
    """转写后处理：
    1. 结合音频静音修复跨长静音拉长字与静音前幻影首字；
    2. 对仍疑似吞掉重说起头的跨静音超长字，仅切静音后的短片段做局部重转写，恢复被 Whisper 合并掉的重复起头。
    返回 (处理后的 segments, 时间戳修正数, 局部重转写恢复数)。"""
    if not segments:
        return segments, 0, 0
    sil = silence_from_audio(audio) if audio is not None else None
    flat = [{**w, "seg": s["id"]} for s in segments for w in s.get("words", [])]
    if sil is None or not flat:
        # 无音频时的兜底：保持原有的段首字拉偏修正
        glitches = 0
        for s in segments:
            words = s.get("words", [])
            if len(words) >= 2 and words[1]["start"] - words[0]["end"] > 0.5 and len(words[0]["word"].strip()) <= 2:
                words[0]["end"] = round(words[1]["start"] - 0.02, 3)
                words[0]["start"] = round(words[0]["end"] - 0.28, 3)
                s["start"] = words[0]["start"]
                glitches += 1
        return segments, glitches, 0

    repaired, stretched = repair_words_with_silence(flat, sil)
    glitches = sum(1 for a, b in zip(flat, repaired) if a["start"] != b["start"] or a["end"] != b["end"])
    recovered = 0
    if model is not None and stretched:
        audio_sec = len(audio) / SR
        # 从后往前替换，避免下标偏移
        for st in reversed(stretched):
            idx = st["idx"]
            sa, sb = st["sil"]
            clip_start = max(sa, sb - RETRANSCRIBE_LEAD)
            clip_end = min(audio_sec, st["orig_end"] + RETRANSCRIBE_TAIL)
            # 若后面有 ≥ 0.35s 的静音，在静音里收尾，避免拉进下一句
            after_sils = [b for a, b in sil.overlapping(st["orig_end"], clip_end) if b - a >= 0.35]
            if after_sils:
                clip_end = min(clip_end, after_sils[0])
            i0, i1 = int(clip_start * SR), int(clip_end * SR)
            if i1 - i0 < int(0.3 * SR):
                continue
            loc_iter, _ = model.transcribe(
                audio[i0:i1], language=language, beam_size=beam_size, word_timestamps=True,
                vad_filter=False, initial_prompt=INITIAL_PROMPT, hotwords=hotwords,
                condition_on_previous_text=False)
            local_words = [
                {"word": w.word, "start": round(clip_start + w.start, 3),
                 "end": round(clip_start + w.end, 3), "prob": round(w.probability, 3)}
                for ls in loc_iter for w in (ls.words or [])
            ]
            spliced = splice_retranscribed_word(repaired, idx, local_words, sb)
            if spliced is not None:
                repaired = spliced
                recovered += 1

    # 按 seg id 重组回 segments（保持原有段结构与字段格式）
    by_seg: dict[int, list[dict]] = {s["id"]: [] for s in segments}
    for w in repaired:
        sid = w.pop("seg", segments[0]["id"])
        by_seg.setdefault(sid, []).append(w)
    out_segs = []
    for s in segments:
        ws = by_seg.get(s["id"], [])
        if not ws and s.get("words"):
            continue
        out_segs.append({
            "id": len(out_segs),
            "start": round(ws[0]["start"] if ws else s["start"], 3),
            "end": round(ws[-1]["end"] if ws else s["end"], 3),
            "text": "".join(w["word"] for w in ws).strip() if ws else s.get("text", ""),
            "words": ws,
        })
    return out_segs, glitches, recovered


def main() -> None:
    ensure_venv()
    set_hf_env()
    add_cuda_dlls()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("media", type=Path)
    ap.add_argument("--hotwords", default="", help="逗号分隔的专有名词，提高识别率")
    ap.add_argument("--model", default="large-v3")
    ap.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    ap.add_argument("--language", default="zh")
    ap.add_argument("--beam-size", type=int, default=5)
    ap.add_argument("--no-vad", action="store_true", help="关闭 VAD 过滤")
    ap.add_argument("--out-dir", type=Path, help="默认与媒体同目录")
    args = ap.parse_args()

    from faster_whisper import WhisperModel

    media = args.media.resolve()
    out_dir = (args.out_dir or media.parent).resolve()
    import ctranslate2
    device, compute = pick_device(args.device, ctranslate2.get_cuda_device_count(),
                                  ctranslate2.get_supported_compute_types("cpu"))

    t0 = time.time()
    audio = read_audio(media, 16000)  # 不走 faster-whisper 的 decode_audio（与当前 av 版本不兼容）
    audio_sec = len(audio) / 16000
    t_audio = time.time() - t0

    t0 = time.time()
    model = WhisperModel(args.model, device=device, compute_type=compute)
    t_load = time.time() - t0
    print(f"[transcribe] 设备 {device}/{compute}，模型 {args.model}，加载 {t_load:.1f}s，音频 {fmt_time(audio_sec)}（解码 {t_audio:.1f}s）")

    hotwords = ",".join(w.strip() for w in args.hotwords.split(",") if w.strip()) or None
    t0 = time.time()
    seg_iter, info = model.transcribe(
        audio, language=args.language, beam_size=args.beam_size, word_timestamps=True,
        vad_filter=not args.no_vad, vad_parameters={"min_silence_duration_ms": 300, "speech_pad_ms": 200},
        initial_prompt=INITIAL_PROMPT, hotwords=hotwords, condition_on_previous_text=False)
    segments = []
    for s in seg_iter:
        words = [{"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3), "prob": round(w.probability, 3)}
                 for w in (s.words or [])]
        segments.append({"id": len(segments), "start": round(words[0]["start"] if words else s.start, 3),
                         "end": round(s.end, 3), "text": s.text.strip(), "words": words})
    segments, glitches, recovered = postprocess_segments(
        segments, audio=audio, model=model, language=args.language, beam_size=args.beam_size, hotwords=hotwords)
    t_asr = time.time() - t0
    notes = []
    if glitches:
        notes.append(f"修正跨静音时间戳 {glitches} 处")
    if recovered:
        notes.append(f"局部重转写恢复重说 {recovered} 处")
    glitch_note = ("，" + "、".join(notes)) if notes else ""
    print(f"[transcribe] 转写 {t_asr:.1f}s（{audio_sec / max(t_asr, 1e-6):.1f}x 实时），{len(segments)} 段{glitch_note}，"
          f"语言 {info.language}（p={info.language_probability:.2f}）")

    base = out_dir / media.stem
    write_json(f"{base}.words.json", {
        "media": rel_path(media, out_dir), "duration": round(audio_sec, 3), "model": args.model,
        "device": f"{device}/{compute}", "language": info.language, "hotwords": hotwords,
        "load_seconds": round(t_load, 2), "transcribe_seconds": round(t_asr, 2), "segments": segments})
    write_text(f"{base}.转写.txt", "\n".join(f"[{fmt_time(s['start'], 1)}] {s['text']}" for s in segments) + "\n")
    print(f"[transcribe] 写出 {base}.words.json / {base}.转写.txt")


if __name__ == "__main__":
    main()
