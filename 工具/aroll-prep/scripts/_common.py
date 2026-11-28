"""aroll-prep 共用工具：venv 切换、CUDA DLL 注入、转写设备、ffmpeg/ffprobe 封装、音频读 numpy、编码器自动选择、时间格式、
原子写文件、剪切清单表格行与状态行。Windows 和 macOS（Apple Silicon）都能跑：平台相关的地方都收在带 platform 参数的函数里。"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parent.parent
VENV_DIR = TOOL_ROOT / ".venv"
PIP_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
HF_ENDPOINT = "https://hf-mirror.com"

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".flac", ".aac", ".ogg"}


# ---------------------------------------------------------------- 平台 / venv / CUDA
def venv_python(venv_dir: Path = VENV_DIR, platform: str = sys.platform) -> Path:
    """venv 里的 python：Windows 是 Scripts\\python.exe，macOS / Linux 是 bin/python。"""
    return venv_dir / "Scripts" / "python.exe" if platform == "win32" else venv_dir / "bin" / "python"


def python_cmd(platform: str = sys.platform) -> str:
    """提示里怎么叫系统 Python：Windows 是 python，Mac 上是 python3（macOS 没有 python 这个命令）。"""
    return "python" if platform == "win32" else "python3"


VENV_PY = venv_python()


def ensure_venv() -> None:
    """若当前解释器不是 .venv 的，就用 .venv 的 python 重新运行当前脚本并退出。"""
    if Path(sys.prefix).resolve() == VENV_DIR.resolve():
        return
    if not VENV_PY.exists():
        sys.exit(f"[aroll-prep] 未找到 {VENV_PY}，先运行: {python_cmd()} scripts/setup.py")
    code = subprocess.call([str(VENV_PY), *sys.argv])
    sys.exit(code)


def add_cuda_dlls(platform: str = sys.platform) -> list[str]:
    """Windows：把 pip 装的 nvidia-*-cu12 的 bin 目录注入 DLL 搜索路径（ctranslate2 需要 cublas64_12 / cudnn64_9）。
    别的平台不用（macOS 没有 CUDA），什么都不做。"""
    if platform != "win32":
        return []
    added = []
    site = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    for sub in ("cublas", "cudnn", "cuda_nvrtc", "cuda_runtime"):
        d = site / sub / "bin"
        if d.is_dir():
            os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
            added.append(str(d))
    return added


def pick_device(want: str, cuda_devices: int, cpu_types, platform: str = sys.platform) -> tuple[str, str]:
    """转写的 (device, compute_type)。auto：看得到 CUDA 设备用 cuda/float16，否则 CPU（Mac 一律 CPU）；
    CPU 优先 int8（x86 和 Apple Silicon 的 ctranslate2 都支持，cpu_types 是 get_supported_compute_types('cpu')），没有才 float32。
    要求 cuda 却看不到设备就退出并说明原因。"""
    if want != "cpu" and cuda_devices > 0:
        return "cuda", "float16"
    if want == "cuda":
        hint = ("Mac 上没有 CUDA，用 --device auto 或 cpu" if platform == "darwin"
                else "cublas64_12 / cudnn64_9 DLL 是否在 .venv 里？运行 python scripts/setup.py")
        sys.exit(f"[transcribe] 要求 cuda 但 ctranslate2 看不到 CUDA 设备（{hint}）")
    return "cpu", "int8" if "int8" in cpu_types else "float32"


def set_hf_env() -> None:
    os.environ.setdefault("HF_ENDPOINT", HF_ENDPOINT)
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


# ---------------------------------------------------------------- ffmpeg
def ffmpeg_bin(name: str = "ffmpeg") -> str:
    p = shutil.which(name)
    if not p:
        sys.exit(f"[aroll-prep] PATH 里找不到 {name}" + ("（Mac：brew install ffmpeg）" if sys.platform == "darwin" else ""))
    return p


def run(cmd: list[str], *, capture: bool = False, check: bool = True, quiet: bool = True) -> subprocess.CompletedProcess:
    """跑外部命令。ffmpeg 默认加 -hide_banner -loglevel error -y。"""
    if cmd and Path(cmd[0]).stem.lower() == "ffmpeg":
        cmd = [cmd[0], "-hide_banner", "-y", "-loglevel", "error" if quiet else "info", *cmd[1:]]
    return subprocess.run(cmd, capture_output=capture, text=capture, encoding="utf-8" if capture else None,
                          errors="replace", check=check)


def ffprobe_json(path: Path | str) -> dict:
    out = subprocess.run(
        [ffmpeg_bin("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout
    return json.loads(out)


def media_duration(path: Path | str) -> float:
    info = ffprobe_json(path)
    d = info.get("format", {}).get("duration")
    if d is None:
        for s in info.get("streams", []):
            if s.get("duration"):
                d = s["duration"]
                break
    return float(d or 0.0)


def stream_kinds(path: Path | str) -> set[str]:
    try:
        info = ffprobe_json(path)
    except subprocess.CalledProcessError:
        return set()
    kinds = set()
    for s in info.get("streams", []):
        # 封面图之类的附件图片不算视频流
        if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic"):
            continue
        if s.get("codec_type") == "video" and s.get("codec_name") in ("mjpeg", "png"):
            continue
        kinds.add(s.get("codec_type"))
    return kinds


def video_params(path: Path | str) -> dict:
    info = ffprobe_json(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    return {
        "vcodec": v and v.get("codec_name"), "width": v and v.get("width"), "height": v and v.get("height"),
        "fps": v and v.get("r_frame_rate"), "pix_fmt": v and v.get("pix_fmt"),
        "acodec": a and a.get("codec_name"), "sr": a and a.get("sample_rate"), "ch": a and a.get("channels"),
    }


def read_audio(path: Path | str, sr: int = 16000, start: float | None = None, duration: float | None = None):
    """用 ffmpeg 把任意媒体的音轨解码成单声道 float32 numpy 数组（不走 av/decode_audio）。"""
    import numpy as np
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin"]
    if start is not None:
        cmd += ["-ss", f"{start:.6f}"]
    cmd += ["-i", str(path)]
    if duration is not None:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-vn", "-sn", "-dn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


# ---------------------------------------------------------------- 编码器
ENCODERS = ("h264_nvenc", "h264_videotoolbox", "libx264")


def encoder_order(platform: str = sys.platform) -> list[str]:
    """auto 时按顺序试的编码器：macOS 先试 h264_videotoolbox（Apple Silicon 的媒体引擎），别的平台先试 h264_nvenc（NVIDIA），
    最后都是 libx264。"""
    return ["h264_videotoolbox" if platform == "darwin" else "h264_nvenc", "libx264"]


def h264_args(enc: str) -> list[str]:
    """各编码器的画质参数，都对着 libx264 crf 18（肉眼无损）定：
    - h264_nvenc：vbr + cq 19；
    - h264_videotoolbox：没有 crf，用 -q:v（1–100，越大越好；只有 Apple Silicon 认，Intel Mac 试编失败会退到 libx264）。
      公开实测（Apple Silicon、ffmpeg 8.1、1080p 实拍，VMAF）：q:v 70 ≈ x264 crf 22，q:v 80 比 crf 16 只低 0.16，取 80；
      关键帧最多隔 250 帧，和 x264 默认一样（不写的话 ffmpeg 给 VideoToolbox 每 12 帧一个关键帧，文件白白变大）。"""
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"]
    if enc == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-q:v", "80", "-profile:v", "high", "-g", "250", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]


def encoder_works(enc: str) -> bool:
    """带着实际要用的画质参数真编 1 秒测试帧：列在 -encoders 里不代表能用（没 N 卡 / 驱动太旧时 nvenc 照样列出来，
    Intel Mac 的 videotoolbox 不认 -q:v）。"""
    r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=256x256:r=30:d=1", *h264_args(enc), "-f", "null", "-"], capture_output=True)
    return r.returncode == 0


def first_working(order: list[str], works=encoder_works) -> str:
    """按顺序返回第一个试编成功的编码器；libx264 是兜底，不用试。"""
    return next((e for e in order if e == "libx264" or works(e)), "libx264")


_ENC_CACHE: str | None = None


def pick_h264_encoder() -> str:
    """auto 编码器：按本机平台的 encoder_order 试，一个进程只试一次。"""
    global _ENC_CACHE
    if _ENC_CACHE is None:
        _ENC_CACHE = first_working(encoder_order())
    return _ENC_CACHE


# ---------------------------------------------------------------- 时间格式
def fmt_time(sec: float, ms_digits: int = 3) -> str:
    """秒 -> mm:ss.sss（超过 1 小时写成 h:mm:ss.sss）。"""
    sec = round(max(0.0, float(sec)), ms_digits)  # 先按精度取整，否则 119.96 会写成 01:60.0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    body = f"{m:02d}:{s:0{3 + ms_digits}.{ms_digits}f}"
    return f"{h}:{body}" if h else body


def fmt_srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


_TIME_RE = re.compile(r"^\s*(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)\s*$")


def parse_time(text: str) -> float:
    """接受 `mm:ss.sss`、`h:mm:ss.sss` 或纯秒。"""
    text = text.strip().replace("：", ":")
    m = _TIME_RE.match(text)
    if not m:
        raise ValueError(f"无法解析时间: {text!r}")
    a, b, s = m.groups()
    total = float(s)
    parts = [p for p in (a, b) if p is not None]
    for i, p in enumerate(reversed(parts)):
        total += float(p) * (60 ** (i + 1))
    return total


def write_text(path: Path | str, text: str, newline: str = "\n") -> None:
    """先写 .tmp 再 os.replace：中途断了不会留下写一半的文件（剪切清单是手改过的，坏了找不回来）。
    换行默认一律 LF（Windows 上也不转成 CRLF），两台机器写出来的文件一样；srt 传 newline="\\r\\n"。"""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    os.replace(tmp, path)


def write_json(path: Path | str, data) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def rel_path(path: Path | str, base: Path | str) -> str:
    """path 相对 base 文件夹的写法，分隔符一律 '/'。写进 json 的路径都这样记，Windows 和 Mac 之间换着用都认：
    读的时候 os.path.join(json 所在文件夹, 值)（老的绝对路径照样能用）。Windows 上跨盘没有相对写法，只能记绝对路径。"""
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:
        return Path(path).as_posix()


def load_json(path: Path | str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 剪切清单
_STATUS_RE = re.compile(r"^\s*[-*]?\s*状态\s*[:：]")


def cutlist_cells(line: str) -> list[str] | None:
    """剪切清单的表格数据行（`| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |`，# 是整数）→ 单元格列表；别的行 → None。"""
    s = line.strip()
    if not s.startswith("|"):
        return None
    cells = [c.strip() for c in s.strip("|").split("|")]
    return cells if len(cells) >= 7 and cells[0].isdigit() else None


def set_status(text: str, status: str) -> str:
    """把剪切清单表格前的 `- 状态: …` 行改成 status；没有这行就插在标题下面。"""
    lines = text.splitlines()
    new = f"- 状态: {status}"
    head_end = next((i for i, s in enumerate(lines) if s.strip().startswith("|")), len(lines))
    for i in range(head_end):
        if _STATUS_RE.match(lines[i]):
            lines[i] = new
            break
    else:
        title = next((i for i in range(head_end) if lines[i].startswith("#")), None)
        j = 0 if title is None else title + 1
        while j < head_end and not lines[j].strip():
            j += 1
        lines[j:j] = [new, ""] if j >= head_end else [new]
    return "\n".join(lines) + ("\n" if text.endswith("\n") or not text else "")
