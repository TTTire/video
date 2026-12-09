"""渲染快捷命令（在 工具/video-render 下运行）。
用法：
  python scripts/render.py <epN> sheet              关键帧拼图（一张 jpg，10 秒出图）→ out/<epN>-sheet.jpg
  python scripts/render.py <epN> phonesheet         手机拼图：每一帧按抖音里的实际大小（0.5625 倍，1080 px 宽）排开 → out/<epN>-phone-sheet.jpg（有出镜层就带出镜层）
  python scripts/render.py <epN> check [秒数]       带字幕的核对版，默认只渲前 40 秒 → out/<epN>-check.mp4
  python scripts/render.py <epN> full               正式版（只有音效，剪辑用）→ out/<epN>-photo.mp4
                                                    走交付版流程 scripts/render_seq.py：并行出图片序列 → 自动修花屏帧 → 编码 → 合音频
                                                    中途崩了直接重跑同一条命令会接着渲（改过 photo.json、代码、换过图会自己从头渲；--fresh 强制从头）
  python scripts/render.py <epN> fullcheck          全片带字幕核对版 → out/<epN>-check-full.mp4（同样走交付版流程）
  python scripts/render.py <epN> still <帧号>        单帧 → out/_check/<epN>-<帧号>.jpg
  --- 有 A-roll（photo.json 顶层写了 aroll）时多三个：---
  python scripts/render.py <epN> aroll              B-roll + 出镜层成片（只有音效，A-roll 静音）→ out/<epN>-full.mp4
  python scripts/render.py <epN> arollcheck [秒数]   同上带字幕，默认前 40 秒 → out/<epN>-full-check.mp4
  python scripts/render.py <epN> arollsheet         出镜层拼图 → out/<epN>-full-sheet.jpg
  python scripts/render.py <epN> arollclip <起帧> <止帧>   切换片段核对 → out/_check/<epN>-aroll-<起>-<止>.mp4
合成 id 由期号推出：ep7 → Ep7Photo / Ep7PhotoCheck / Ep7Sheet；ai01 → Ai01Photo…
渲之前先跑 scripts/check_ep.py：拼图、小样按时间轴的阶段查，全片（full / fullcheck / aroll）按录后标准查；有「拦」就停。--skip-check 跳过（只在排查问题时用）。
"""
import os, re, subprocess, sys

from common import ROOT, comp_of, free_port
skip_check = "--skip-check" in sys.argv
# --props=<json 文件或字符串>：给合成传输入参数（出样张的覆盖参数 {"fx": {"style": …}}，见 src/photo/register.tsx），只对直接走 npx remotion 的模式有用
props = [a for a in sys.argv if a.startswith("--props=")]
sys.argv = [a for a in sys.argv if a != "--skip-check" and not a.startswith("--props=")]
ep, mode = sys.argv[1], sys.argv[2]
arg = sys.argv[3] if len(sys.argv) > 3 else None
comp = comp_of(ep)
os.makedirs(f"{ROOT}/out/_check", exist_ok=True)
base = ["npx", "remotion"]
if mode in ("arollcheck", "arollsheet", "arollclip"):   # 出镜层合成先确认脸轨（aroll 走 render_seq.py，在那边查）
    import aroll_face
    aroll_face.ensure(ep)
if not skip_check and mode in ("sheet", "phonesheet", "check", "full", "fullcheck", "aroll", "arollcheck", "arollsheet"):
    import check_ep
    if not check_ep.gate(ep, "final" if mode in ("full", "fullcheck", "aroll") else None):
        sys.exit("检查有「拦」，改完再渲（python scripts/check_ep.py %s 看全部）" % ep)
if mode == "sheet":
    cmd = base + ["still", "src/index.ts", f"{comp}Sheet", f"out/{ep}-sheet.jpg", "--frame=0", "--jpeg-quality=85"]
elif mode == "phonesheet":
    import json
    import phone_sheet
    has_aroll = bool(json.load(open(f"{ROOT}/src/{ep}/photo.json", encoding="utf-8")).get("aroll"))
    if has_aroll:
        import aroll_face
        aroll_face.ensure(ep)
    raw = f"out/_check/{ep}-phone-raw.jpg"
    cmd = base + ["still", "src/index.ts", f"{comp}{'FullSheet' if has_aroll else 'Sheet'}", raw, "--frame=0", "--jpeg-quality=90", f"--scale={phone_sheet.SCALE}", f"--port={free_port()}"]
    print(" ".join(cmd))
    if subprocess.call(cmd, cwd=ROOT, shell=(os.name == "nt")): sys.exit(1)
    print(f"out/{ep}-phone-sheet.jpg {phone_sheet.build(f'{ROOT}/{raw}', f'{ROOT}/out/{ep}-phone-sheet.jpg', phone_sheet.thumbs_of(ep))}")
    sys.exit(0)
elif mode == "still":
    cmd = base + ["still", "src/index.ts", f"{comp}PhotoCheck", f"out/_check/{ep}-{arg}.jpg", f"--frame={arg}", "--jpeg-quality=85"]
elif mode == "check":
    sec = int(arg or 40)
    cmd = base + ["render", "src/index.ts", f"{comp}PhotoCheck", f"out/{ep}-check.mp4", "--codec=h264", "--crf=22", f"--frames=0-{sec * 30 - 1}"]
elif mode == "full":
    cmd = [sys.executable, "scripts/render_seq.py", ep, "--comp", f"{comp}Photo", "--out", f"out/{ep}-photo.mp4", *sys.argv[3:]]
elif mode == "fullcheck":
    cmd = [sys.executable, "scripts/render_seq.py", ep, "--comp", f"{comp}PhotoCheck", "--out", f"out/{ep}-check-full.mp4", *sys.argv[3:]]
elif mode == "aroll":
    cmd = [sys.executable, "scripts/render_seq.py", ep, "--comp", f"{comp}Full", "--out", f"out/{ep}-full.mp4", *sys.argv[3:]]
elif mode == "arollcheck":
    sec = int(arg or 40)
    cmd = base + ["render", "src/index.ts", f"{comp}FullCheck", f"out/{ep}-full-check.mp4", "--codec=h264", "--crf=22", f"--frames=0-{sec * 30 - 1}"]
elif mode == "arollsheet":
    cmd = base + ["still", "src/index.ts", f"{comp}FullSheet", f"out/{ep}-full-sheet.jpg", "--frame=0", "--jpeg-quality=85"]
elif mode == "arollclip":
    a, b = sys.argv[3], sys.argv[4]
    cmd = base + ["render", "src/index.ts", f"{comp}FullCheck", f"out/_check/{ep}-aroll-{a}-{b}.mp4", "--codec=h264", "--crf=22", f"--frames={a}-{b}"]
else:
    sys.exit(__doc__)
if cmd[:2] == base:
    cmd.append(f"--port={free_port()}")   # Windows 常把 Remotion 默认的 3000–3100 端口整段保留，换一个空闲的
    cmd += props
print(" ".join(cmd))
sys.exit(subprocess.call(cmd, cwd=ROOT, shell=(os.name == "nt")))
