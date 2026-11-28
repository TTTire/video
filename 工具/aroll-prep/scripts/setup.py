"""建 .venv 并装依赖（清华镜像），最后校验 import、转写设备和 auto 编码器。幂等，可重复跑。

用法: python scripts/setup.py [--cpu-only] [--force]          （Windows）
      python3 scripts/setup.py [--force]                     （Mac：没有 CUDA，自动只装 CPU 版）
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from _common import (PIP_INDEX, TOOL_ROOT, VENV_DIR, VENV_PY, encoder_order, ffmpeg_bin, first_working,  # noqa: E402
                     python_cmd)

GPU_PKGS = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12"]
BASE_PKGS = ["numpy", "faster-whisper==1.2.1", "ctranslate2==4.8.4"]

# 在 venv 里跑：import 齐不齐、转写会用什么设备（和 transcribe.py 同一个 pick_device）
CHECK = r"""
import sys
sys.path.insert(0, %r)
from _common import add_cuda_dlls, pick_device
add_cuda_dlls()
import numpy, faster_whisper, ctranslate2
print('numpy', numpy.__version__, '| faster-whisper', faster_whisper.__version__, '| ctranslate2', ctranslate2.__version__)
n = ctranslate2.get_cuda_device_count()
cpu = ctranslate2.get_supported_compute_types('cpu')
dev, ct = pick_device('auto', n, cpu)
print('CUDA 设备数:', n, '| CPU 支持', '/'.join(sorted(cpu)), '-> 转写用', f'{dev}/{ct}')
""" % str(SCRIPTS)


def packages(platform: str, cpu_only: bool) -> list[str]:
    """要装的包。CUDA 运行库 nvidia-*-cu12 只在 Windows 装：Mac 没有 CUDA（等于自动 --cpu-only），ctranslate2 的
    macOS arm64 轮子自带 CPU 后端。"""
    return BASE_PKGS + (GPU_PKGS if platform == "win32" and not cpu_only else [])


def import_check(pkgs: list[str]) -> str:
    """判断依赖齐不齐的那句 import。"""
    mods = ["numpy", "faster_whisper", "ctranslate2"] + (["nvidia.cublas", "nvidia.cudnn"] if GPU_PKGS[0] in pkgs else [])
    return "import " + ", ".join(mods)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cpu-only", action="store_true", help="不装 nvidia-*-cu12（Windows 上没有 NVIDIA 显卡时；Mac 自动）")
    ap.add_argument("--force", action="store_true", help="即使已装也重新 pip install")
    args = ap.parse_args()

    if not VENV_PY.exists():
        print(f"[setup] 创建 venv: {VENV_DIR}（{sys.executable}，Python {sys.version.split()[0]}）")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True)
    else:
        print(f"[setup] venv 已存在: {VENV_DIR}")

    pkgs = packages(sys.platform, args.cpu_only)
    need_install = args.force or subprocess.run([str(VENV_PY), "-c", import_check(pkgs)],
                                                capture_output=True).returncode != 0
    if need_install:
        print(f"[setup] pip install {' '.join(pkgs)}  (index: {PIP_INDEX})")
        subprocess.run([str(VENV_PY), "-m", "pip", "install", "-q", "--upgrade", "pip", "-i", PIP_INDEX], check=True)
        subprocess.run([str(VENV_PY), "-m", "pip", "install", "-i", PIP_INDEX, *pkgs], check=True)
    else:
        print("[setup] 依赖已齐，跳过安装（--force 可强制）")

    print("[setup] 校验 import / 转写设备:")
    if subprocess.run([str(VENV_PY), "-c", CHECK]).returncode != 0:
        sys.exit("[setup] 校验失败")
    enc = first_working(encoder_order())
    print(f"[setup] ffmpeg: {ffmpeg_bin()}；auto 编码器: {enc}"
          + ("（硬件编码器试编不成，cut.py / sync.py 会用 libx264，慢一些但画质一样）" if enc == "libx264" else ""))
    print(f"[setup] 完成。其余脚本直接 `{python_cmd()} scripts/xxx.py` 即可，会自动切到 {VENV_PY.relative_to(TOOL_ROOT)}")


if __name__ == "__main__":
    main()
