"""各脚本共用：路径、期号 → 合成 id、选题文件夹、Remotion 用的空闲端口。在 工具/video-render 下跑的脚本都 import 它。"""
import glob, json, os, re, socket

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 工具/video-render
WORKSPACE = os.path.dirname(os.path.dirname(ROOT))                  # 工作区根目录（AGENTS.md 所在）
FPS = 30


def comp_of(ep):
    """期号 → 合成 id 前缀：ep7 → Ep7，ai01 → Ai01"""
    if ep.lower().startswith("ep"): return "Ep" + ep[2:].upper()
    if ep.lower().startswith("ai"): return "Ai" + ep[2:]
    return ep


def free_port():
    """给 Remotion 的本地服务要一个空闲端口。它默认只在 3000–3100 里找；Windows 开了 Hyper-V / WSL 时这一段常被系统整段保留，
    渲染就报 No available ports found。并行的几个进程各要各的。"""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def package_dir(ep, spec=None):
    """本期的选题文件夹（进行中/ 或 已完成/ 下）。photo.json 写了 folder 就按它找（发布后挪进 已完成/ 也认）；
    没写时按命名习惯找：ep12 → 12-100-…，ai07 → AI时事07-…。找不到返回 None。"""
    spec = spec if spec is not None else json.load(open(f"{ROOT}/src/{ep}/photo.json", encoding="utf-8"))
    name = spec.get("folder")
    if name:
        for top in ("进行中", "已完成"):
            p = os.path.join(WORKSPACE, top, name)
            if os.path.isdir(p): return p
        return None
    n = re.sub(r"\D", "", ep)
    pat = f"{int(n)}-100-*" if ep.lower().startswith("ep") else f"AI时事{n.zfill(2)}-*"
    for top in ("进行中", "已完成"):
        hit = sorted(p for p in glob.glob(os.path.join(WORKSPACE, top, pat)) if os.path.isdir(p))
        if hit: return hit[0]
    return None


def package_file(folder, suffix):
    """选题文件夹里的 *-讲稿卡.md / *-发布清单.md；没有返回 None"""
    hit = sorted(glob.glob(os.path.join(folder, f"*-{suffix}.md")))
    return hit[0] if hit else None
