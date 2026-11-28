"""把 工具/音效库/ 里的音效整理进工程。
规则：文件名里包含类型词即可，例如 whoosh_1.wav、轻-whoosh.mp3、重击- impact.mp3；同一类型可以放多个版本，渲染时会轮流使用。
处理：裁掉首尾静音 → 按类型限制最长时长并淡出 → 统一电平 → 转成 48k 双声道 wav → 写入 public/sfx/ 和 src/sfx-manifest.json
用法：python scripts/import_sfx.py
"""
import json, os, re, subprocess

from common import ROOT, write_text
SRC, OUT = os.path.join(os.path.dirname(ROOT), "音效库"), f"{ROOT}/public/sfx"
TYPES = ["whoosh", "pop", "impact", "swipe", "tick", "ding", "riser", "flip", "cash", "error", "typing", "notify", "boom", "shutter", "ambience",
         "stamp", "page", "click", "drop", "bell", "crowd", "machine"]
# 缺的类型和要补的音效见 工具/音效库/补充音效清单.md
# 铺底、上扬、连续的打字 / 嘀嗒按响度对齐（LUFS），环境声和上扬音压低一些
LOUD = {"ambience": -32, "riser": -24, "tick": -26, "typing": -26, "crowd": -30, "machine": -28}
# 其余短促的音效按采样峰值对齐到 PEAK dBFS。同一类有几个版本，渲染时按帧号随机挑；以前按响度对齐，峰值跟着波形走，
# 同一类里差到 8 dB（impact −2.3 ~ −8.3、whoosh −2.0 ~ −10.3），不到 0.4 秒的 loudnorm 量不出响度、直接顶到 −2，
# 混音（mix.py）一个增益就放不进 −18 ~ −12 dBFS。峰值对齐以后同一类每个版本一样响，各处的轻重只由 photo.json 的 vol 定
PEAK = -3.0
# 每类最长保留多少秒（超过的部分淡出裁掉）
MAXLEN = {"whoosh": 1.2, "pop": 0.8, "impact": 1.6, "swipe": 1.0, "tick": 3.0, "ding": 2.0, "riser": 3.0, "flip": 0.8,
          "cash": 1.6, "error": 1.2, "typing": 3.0, "notify": 1.6, "boom": 2.5, "shutter": 0.8, "ambience": 60.0,
          "stamp": 0.8, "page": 1.0, "click": 0.5, "drop": 1.0, "bell": 2.0, "crowd": 6.0, "machine": 6.0}


def peak_db(path):
    out = subprocess.run(["ffmpeg", "-v", "info", "-i", path, "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.search(r"max_volume: (-?[\d.]+) dB", out).group(1))


os.makedirs(OUT, exist_ok=True)
manifest, skipped = {}, []
for f in sorted(os.listdir(SRC)):
    if f.startswith(".") or f.endswith(".md"): continue
    found = [t for t in TYPES if t in f.lower()]
    t = found[0] if found else ""
    if not t:
        skipped.append(f); continue
    i = len(manifest.get(t, [])) + 1
    name = f"{t}_{i}.wav"
    L = MAXLEN[t]
    # riser 要保留结尾的高潮，所以从尾部往前截；其他类型从开头截
    trim = "areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse"
    cut = f"areverse,atrim=0:{L},areverse,afade=t=in:d=0.05" if t == "riser" else f"atrim=0:{L},afade=t=out:st={max(0, L - 0.25)}:d=0.25"
    shape = f"silenceremove=start_periods=1:start_threshold=-50dB,{trim},{cut}"
    dst = f"{OUT}/{name}"
    if t in LOUD:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{SRC}/{f}", "-af", f"{shape},loudnorm=I={LOUD[t]}:TP=-2", "-ar", "48000", "-ac", "2", dst], check=True)
    else:
        tmp = dst + ".tmp.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{SRC}/{f}", "-af", shape, "-ar", "48000", "-ac", "2", tmp], check=True)
        pk = peak_db(tmp)
        if pk < -60:
            os.remove(tmp); skipped.append(f); continue
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-af", f"volume={PEAK - pk:.2f}dB", dst], check=True)
        os.remove(tmp)
    d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", dst]))
    # variant：文件名里类型词以外的词，比如 ambience-奶茶店.mp3 → 奶茶店；代码里可按它指定用哪一个
    variant = re.sub(r"[\s_\-]+", "", re.sub(r"\.[^.]+$", "", f).lower().replace(t, "")).strip() or None
    manifest.setdefault(t, []).append({"file": name, "dur": round(d, 2), "from": f, "variant": variant})
    print(f"  {f:22s} → {name:14s} {d:.2f}s")
write_text(f"{ROOT}/src/sfx-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
for t in TYPES:
    print(f"{t:9s} {len(manifest.get(t, []))} 个")
if skipped: print("未识别类型、已跳过：", skipped)
