"""aroll-prep 冒烟测试：现造测试素材 → 跑 sync / transcribe / propose_cuts / cut → 核对关键数字 → 删临时文件。

用法: python tests/smoke.py [--keep] [--skip-asr]          （Mac 上用 python3）
依赖: ffmpeg（对齐用的「口播」全用 ffmpeg 现造：粉噪按音节开关、句间停顿）、
      中文合成语音（转写链路用：Windows 用 SAPI，Mac 用 say；没有就跳过）。不用 video-render 的任何产物。
有一项对不上就列出来并以退出码 1 结束。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TMP = ROOT / "tests" / "_tmp"
PY = sys.executable
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
sys.path.insert(0, str(SCRIPTS))
from _common import cutlist_cells  # noqa: E402

# 转写链路的合成口播：(句子, 句后停顿 ms)。一句读两遍、中间 3s 静音、一处句首「呃」
SPEECH = [
    ("大家好，今天我们聊一个很多人都遇到过的问题：为什么海底捞涨价之后，还要专门出来道歉。", 600),
    ("答案藏在一个经济学概念里，叫做需求价格弹性。", 900),
    ("答案藏在一个经济学概念里，叫做需求价格弹性。", 3000),
    ("呃，", 250),
    ("简单说，弹性就是价格变动一点，销量会跟着变多少。", 500),
    ("如果一涨价顾客就跑光，那就是弹性大；如果涨了价大家还是照样来，那就是弹性小。", 500),
    ("火锅这个品类，替代品太多了，隔壁就是另一家火锅店，所以它的弹性天然就大。", 500),
    ("这就解释了为什么海底捞涨价六个点，就被骂上了热搜。", 500),
    ("下期我们再聊，为什么有些东西越涨价越多人买。", 0),
]

TTS_PS1 = r'''
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | ? { $_.VoiceInfo.Culture.Name -like "zh*" } | Select -First 1
if (-not $v) { Write-Output "NO_ZH_VOICE"; exit 0 }
$s.SelectVoice($v.VoiceInfo.Name)
$s.SetOutputToWaveFile("%OUT%")
$s.SpeakSsml(@"
%SSML%
"@)
$s.Dispose()
Write-Output $v.VoiceInfo.Name
'''


def ssml() -> str:
    """Windows SAPI 用的 SSML。"""
    body = "\n".join(t + (f'<break time="{ms}ms"/>' if ms else "") for t, ms in SPEECH)
    return f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="zh-CN">\n{body}\n</speak>'


def say_text() -> str:
    """macOS say 用的文本：停顿写成 [[slnc 毫秒]]。"""
    return "".join(t + (f"[[slnc {ms}]]" if ms else "") for t, ms in SPEECH)


def mac_zh_voice(listing: str) -> str | None:
    """从 `say -v ?` 的输出里挑普通话（zh_CN）声音，有婷婷（Tingting / Ting-Ting）就用她。"""
    voices = [m.group(1).strip() for m in re.finditer(r"^(.+?)\s+zh_CN\s", listing, re.M)]
    return next((v for v in voices if v.replace("-", "").lower().startswith("tingting")), voices[0] if voices else None)


def tts(base: Path) -> tuple[str, Path] | None:
    """合成转写链路的口播，返回 (声音名, 音频文件)；这台机器没有中文语音就返回 None。
    Windows 用 SAPI（PowerShell，出 wav），Mac 用 say（出 aiff，后面 ffmpeg 照读）。"""
    if sys.platform == "win32":
        wav, ps1 = base.with_suffix(".wav"), base.with_suffix(".ps1")
        script = TTS_PS1.replace("%OUT%", str(wav)).replace("%SSML%", ssml())
        ps1.write_bytes(b"\xef\xbb\xbf" + script.encode("utf-8"))  # 带 BOM 否则 PS5 按 ANSI 读
        voice = sh("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, capture=True).strip()
        return (voice, wav) if "NO_ZH_VOICE" not in voice and wav.exists() else None
    if sys.platform == "darwin":
        voice = mac_zh_voice(sh("say", "-v", "?", capture=True))
        if not voice:
            return None
        aiff = base.with_suffix(".aiff")
        sh("say", "-v", voice, "-o", aiff, say_text())
        return (voice, aiff) if aiff.exists() else None
    return None


# 音节约 4Hz、长短不一；句间停顿 0.5–3s
SPEECH_ENV = ("gt(sin(2*PI*4.1*t+3*sin(2*PI*0.53*t)),-0.2)"
              "*gt(sin(2*PI*0.13*t)+0.6*sin(2*PI*0.071*t+1),-0.7)")
FAILS: list[str] = []


def sh(*cmd: str, capture: bool = False) -> str:
    r = subprocess.run([str(c) for c in cmd], check=True, capture_output=capture, text=capture,
                       encoding="utf-8" if capture else None, errors="replace", env=ENV)
    return r.stdout if capture else ""


def ff(*args) -> None:
    sh("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args)


def duration(p: Path) -> float:
    out = sh("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p, capture=True)
    return float(out.strip())


def check(ok: bool, what: str) -> None:
    if not ok:
        FAILS.append(what)
        print(f"[smoke] ✗ {what}")


def speech(out: Path, dur: float, seed: int) -> None:
    """现造一段「口播」：粉噪按音节开关 + 句间停顿；seed 不同内容就不同。"""
    ff("-f", "lavfi", "-i", f"anoisesrc=color=pink:seed={seed}:amplitude=0.3:r=48000:d={dur}",
       "-af", f"highpass=f=150,lowpass=f=4000,volume='{SPEECH_ENV}':eval=frame", "-c:a", "pcm_s16le", out)


def camera(out: Path, talk: Path, start: float, dur: float) -> None:
    """相机段：纯色画面 + talk 的 [start, start+dur]；机内麦离得远，加一点回声和底噪。"""
    ff("-f", "lavfi", "-i", "color=c=0x202830:s=640x360:r=30", "-ss", start, "-t", dur, "-i", talk,
       "-f", "lavfi", "-i", f"anoisesrc=color=white:seed=5:amplitude=0.01:r=48000:d={dur}",
       "-filter_complex", "[1:a]aecho=0.8:0.6:23:0.3,highpass=f=200[c];[c][2:a]amix=inputs=2:normalize=0[a]",
       "-map", "0:v", "-map", "[a]", "-t", dur, "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", out)


def recorder(out: Path, talk: Path, start: float, dur: float, delay_ms: int = 0) -> None:
    """录音笔：talk 的 [start, start+dur]（可先垫 delay_ms 静音），EQ 和相机不同，粉噪 -30dB。"""
    ff("-ss", start, "-t", dur, "-i", talk, "-f", "lavfi",
       "-i", f"anoisesrc=color=pink:amplitude=0.0316:seed=9:r=48000:d={dur + delay_ms / 1000 + 1}",
       "-filter_complex", f"[0:a]adelay=delays={delay_ms}:all=1,equalizer=f=200:t=q:w=1:g=-6,"
                          f"equalizer=f=4000:t=q:w=1:g=3,apad,atrim=end={dur + delay_ms / 1000}[a];"
                          f"[1:a]atrim=end={dur + delay_ms / 1000}[n];[a][n]amix=inputs=2:normalize=0[o]",
       "-map", "[o]", "-ar", "48000", out)


def report(out_dir: Path) -> list[dict]:
    return json.loads((out_dir / "同步报告.json").read_text(encoding="utf-8"))["segments"]


def sync_case(name: str, drift_af: str | None, package: bool = False) -> dict:
    """一段相机 + 一条录音笔（录音笔先开机 2.345s）。package=True 时给 sync.py 的是选题文件夹（自动用 原片/）。"""
    d = TMP / name / "原片"
    d.mkdir(parents=True, exist_ok=True)
    talk = TMP / name / "talk.wav"
    speech(talk, 200, seed=1)
    camera(d / "cam01.mp4", talk, 0, 180)
    recorder(d / "recorder0.wav", talk, 0, 190, delay_ms=2345)
    if drift_af:
        ff("-i", d / "recorder0.wav", "-af", drift_af, d / "recorder.wav")
        (d / "recorder0.wav").unlink()
    else:
        (d / "recorder0.wav").rename(d / "recorder.wav")
    sh(PY, SCRIPTS / "sync.py", TMP / name if package else d, "--concat")
    rep = report(TMP / name / "同步")[0]
    return {"offset": rep["offset"], "ppm": rep["ppm"], "acc_ms": rep["acc_ms"], "corrected": rep["corrected"],
            "conf": rep["conf"], "loudnorm": rep["loudnorm"], "scan": rep["scan"]}


def multi_case() -> None:
    """两段相机 + 两条录音笔（录音笔每段都停过），外加一段对不上任何录音笔的试录。"""
    d = TMP / "multi" / "原片"
    d.mkdir(parents=True, exist_ok=True)
    talk = TMP / "multi" / "talk.wav"
    speech(talk, 330, seed=11)
    camera(d / "camA.mp4", talk, 20, 120)
    camera(d / "camB.mp4", talk, 190, 120)
    recorder(d / "r0.wav", talk, 15, 135)    # camA 偏移 +5
    recorder(d / "r1.wav", talk, 195, 105)   # camB 偏移 -5：录音笔晚开 5s、早停 10s
    junk = TMP / "multi" / "junk.wav"
    speech(junk, 20, seed=99)
    camera(d / "camC.mp4", junk, 0, 20)      # 试录：哪条录音笔里都没有

    r = subprocess.run([PY, str(SCRIPTS / "sync.py"), str(d), "--dry-run"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=ENV)
    log = r.stdout + r.stderr
    check(r.returncode != 0, "多录音笔：有一段对不上时应该停下")
    check("--pair camC.mp4=" in log, "多录音笔：停下时要提示 --pair camC.mp4=…")
    check(not (TMP / "multi" / "同步").exists(), "多录音笔：停下时不该写任何文件")
    print(f"[smoke] 多录音笔（含一段试录）停下了，退出码 {r.returncode}；提示: "
          + next((ln.strip() for ln in log.splitlines() if "--pair camC.mp4=" in ln), "（没有）"))

    out = sh(PY, SCRIPTS / "sync.py", d, "--pair", "camC.mp4=r0.wav", "--concat", capture=True)
    print("".join(ln + "\n" for ln in out.splitlines() if ln.startswith("  cam")), end="")
    segs = {s["file"]: s for s in report(TMP / "multi" / "同步")}
    a, b, c = segs["camA.mp4"], segs["camB.mp4"], segs["camC.mp4"]
    check(Path(a["recorder"]).name == "r0.wav" and a["pairing"] == "自动", f"camA 应自动配 r0.wav，实际 {a['recorder']}")
    check(Path(b["recorder"]).name == "r1.wav" and b["pairing"] == "自动", f"camB 应自动配 r1.wav，实际 {b['recorder']}")
    check(Path(c["recorder"]).name == "r0.wav" and c["pairing"] == "--pair", "camC 应按 --pair 配 r0.wav")
    check(abs(a["offset"] - 5.0) < 0.005, f"camA 偏移 {a['offset']:.4f}，期望 +5.000")
    check(abs(b["offset"] + 5.0) < 0.005, f"camB 偏移 {b['offset']:.4f}，期望 -5.000")
    check(any("晚开机" in w for w in b["warnings"]) and any("早停" in w for w in b["warnings"]),
          f"camB 应警告录音笔晚开、早停: {b['warnings']}")
    check(any("置信度低" in w for w in c["warnings"]), f"camC 应警告置信度低: {c['warnings']}")
    check((TMP / "multi" / "同步" / "A-roll-同步-全部.mp4").exists(), "多录音笔 --concat 没出拼接文件")
    print(f"[smoke] 多录音笔: camA→r0 偏移 {a['offset']:+.3f}s（期望 +5.000）置信度 {a['conf']:.2f}；"
          f"camB→r1 偏移 {b['offset']:+.3f}s（期望 -5.000）置信度 {b['conf']:.2f}；camC 按 --pair 照常输出")


def asr_case() -> dict | None:
    d = TMP / "asr" / "原片"
    d.mkdir(parents=True, exist_ok=True)
    got = tts(TMP / "asr" / "tts")
    if got is None:
        print("[smoke] 这台机器没有中文合成语音（Windows SAPI / Mac say），跳过转写链路")
        return None
    voice, wav = got
    ff("-f", "lavfi", "-i", "color=c=0x202830:s=1920x1080:r=30", "-i", wav, "-filter_complex",
       "[1:a]aresample=48000,aformat=channel_layouts=stereo,highpass=f=120,lowpass=f=5000,volume=-8dB[a]",
       "-map", "0:v", "-map", "[a]", "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", d / "talk01.mp4")
    ff("-i", wav, "-af", "aresample=48000,adelay=delays=1234:all=1,volume=-3dB", d / "rec.wav")
    sh(PY, SCRIPTS / "sync.py", d)
    out = TMP / "asr" / "同步"
    synced = out / "talk01-同步.mp4"
    asr_log = sh(PY, SCRIPTS / "transcribe.py", synced, "--hotwords", "海底捞,需求价格弹性", capture=True)
    print(asr_log, end="")
    words = out / "talk01-同步.words.json"
    prop_log = sh(PY, SCRIPTS / "propose_cuts.py", words, capture=True)
    print(prop_log, end="")
    rows = [cells for cells in map(cutlist_cells, (out / "剪切清单.md").read_text(encoding="utf-8").splitlines()) if cells]
    cut_log = sh(PY, SCRIPTS / "cut.py", synced, out / "剪切清单.md", "--words", words, capture=True)
    print(cut_log, end="")
    final = out / "talk01-同步-成片.mp4"
    src_dur, dst_dur = duration(synced), duration(final)
    srt = (out / "talk01-同步-成片.srt").read_text(encoding="utf-8")
    cues = [(int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000, int(h2) * 3600 + int(m2) * 60 + int(s2) + int(ms2) / 1000)
            for h, m, s, ms, h2, m2, s2, ms2 in re.findall(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)", srt)]
    mono = all(a < b for a, b in cues) and all(cues[i][1] <= cues[i + 1][0] for i in range(len(cues) - 1)) \
        and (not cues or cues[-1][1] <= dst_dur + 0.01)
    check(mono, "转写链路：srt 不单调或超出成片时长")
    check("- 状态: 已执行" in (out / "剪切清单.md").read_text(encoding="utf-8"), "转写链路：剪完清单状态没改成已执行")
    return {"voice": voice, "transcript": (out / "talk01-同步.转写.txt").read_text(encoding="utf-8"),
            "types": sorted({cells[4] for cells in rows}), "items": len(rows),
            "src_dur": src_dur, "dst_dur": dst_dur, "cues": len(cues), "srt_monotonic": mono,
            "asr_log": asr_log}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="跑完保留 tests/_tmp")
    ap.add_argument("--skip-asr", action="store_true")
    args = ap.parse_args()
    if TMP.exists():
        shutil.rmtree(TMP)
    TMP.mkdir(parents=True)
    try:
        r1 = sync_case("sync1", None, package=True)  # 给选题文件夹：自动用它下面的 原片/
        print(f"[smoke] 对齐（无钟漂）: 偏移 {r1['offset']:.3f}s（期望 2.345）置信度 {r1['conf']:.2f}"
              f" 逐窗残差 {r1['scan']['lo_ms']:+.2f} ~ {r1['scan']['hi_ms']:+.2f}ms")
        check(abs(r1["offset"] - 2.345) < 0.005, f"无钟漂偏移 {r1['offset']:.4f}，期望 2.345")
        check(r1["conf"] >= 5, f"无钟漂置信度 {r1['conf']:.2f} 偏低")
        r2 = sync_case("sync2", "aresample=480000,asetrate=480144,aresample=48000")  # 精确 ×1.0003
        print(f"[smoke] 对齐（×1.0003）: 偏移 {r2['offset']:.3f}s 钟漂 {r2['ppm']:.1f}ppm（期望 -300）"
              f" 段尾 {r2['acc_ms']:.1f}ms（期望 -54）修正={r2['corrected']} 置信度 {r2['conf']:.2f}")
        check(abs(r2["ppm"] + 300) < 5 and abs(r2["acc_ms"] + 54) < 2 and r2["corrected"],
              f"钟漂 {r2['ppm']:.1f}ppm / 段尾 {r2['acc_ms']:.1f}ms / 修正={r2['corrected']}，期望 -300 / -54 / True")
        check(not r2["scan"]["flagged"], f"钟漂段逐窗核对误报: {r2['scan'].get('spread_ms')}")
        multi_case()
        if not args.skip_asr:
            ra = asr_case()
            if ra:
                print(f"[smoke] 转写链路: 语音 {ra['voice']}；提议 {ra['items']} 处 {ra['types']}；"
                      f"时长 {ra['src_dur']:.2f}s → {ra['dst_dur']:.2f}s；srt {ra['cues']} 条，单调且在时长内={ra['srt_monotonic']}")
    finally:
        if not args.keep and TMP.exists():
            shutil.rmtree(TMP, ignore_errors=True)
            print("[smoke] 已清理 tests/_tmp")
    if FAILS:
        sys.exit(f"[smoke] {len(FAILS)} 项不通过：" + "；".join(FAILS))
    print("[smoke] 全部通过")


if __name__ == "__main__":
    main()
