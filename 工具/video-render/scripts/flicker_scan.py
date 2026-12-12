"""查局部闪动：一行字跳 1–2 px 又跳回来、滤镜 / 镜头层某一块闪一下。glitch_check.py 比的是整帧，只抓得到整帧花屏，抓不到这种。
思路参考 xiaopu-ai/xiaopu-motion-generator 的 scripts/flicker_scan.py（MIT License）：
解成 480×270 灰度一帧一帧读（不在内存里攒整片），切成 12×12 像素的块（40×22 块，最下面 6 行不够一块、不看），
找某一块 A → B → A（闪一帧）或 A → B → B → A（闪两帧）：跳进、跳出都大（块内平均亮度差 > 5），
跳回来以后和跳之前差得少（< 跳变的 0.35），闪两帧的那两帧彼此也像（差 < 跳变的 0.5）。
另加两条把正常的动排除掉（12、13 期成片上校准过：口播小圆、全屏出镜说话、出镜切换、转场一条不报）：
  - 闪之前、闪完之后，这一块都是静的（和相邻帧差 < 跳变的 0.35）：嘴、手势、转场一直在动，不是一下
  - 周围 7×7 块也都回到了原样（差 < 跳变的 0.35）：脸、身体一动是一片，回不到原样
正常硬切只跳一次，渐显、匀速平移一路往前不回头，都不报。
命令行：python scripts/flicker_scan.py <视频.mp4> [--thr 5] [--strict]
  打印疑似闪动的时间段、在原片上的像素框、闪了几次、幅度（块内平均亮度差，0–255）；只是提醒，默认退出码 0，--strict 有疑似就退出 1
"""
import argparse, json, os, subprocess, sys, tempfile, time

import numpy as np

W, H, B = 480, 270, 12
NX, NY = W // B, H // B                  # 40 × 22 块
THR = 5.0                                # 跳进、跳出的块内平均亮度差都要大过它
BACK, HOLD, STILL = 0.35, 0.5, 0.35      # 跳回来以后剩的差、闪两帧那两帧之间的差、闪前闪后的差：都按跳变的比例
AROUND = 3                               # 周围 7×7 块也要回到原样
NEAR, MERGE = 2, 15                      # 相隔不到 2 块、前后不到 15 帧的闪动算同一处


def block_diff(a, b):
    """两帧 (H, W) 逐块的平均亮度差 → (NY, NX)"""
    return np.abs(a - b)[:NY * B].reshape(NY, B, NX, B).mean(axis=(1, 3))


def around(x, r=AROUND):
    """每一块连同周围 (2r+1)×(2r+1) 块里的最大值"""
    p = np.pad(x, r)
    rows = np.max([p[i:i + NY] for i in range(2 * r + 1)], axis=0)
    return np.max([rows[:, j:j + NX] for j in range(2 * r + 1)], axis=0)


def detect(frames, thr=THR):
    """frames：一帧一帧的 (H, W) 灰度图。→ 逐个 (闪的第一帧的帧号, 闪几帧, 闪的块 (NY, NX) bool, 幅度 (NY, NX))；幅度 = 跳进、跳出里小的那个"""
    F, D = [], []                        # 最近 6 帧；每一帧和前一帧的块差
    for n, f in enumerate(frames):
        f = f.astype(np.int16)
        D.append(block_diff(f, F[-1]) if F else None)
        F.append(f)
        del F[:-6], D[:-6]
        if len(F) < 6: continue
        for k in (1, 2):                 # F[a] = A，F[a + 1] … F[-3] = 闪的 k 帧，F[-2] = 跳回来的 A'，F[-1] = 再下一帧
            a = -3 - k
            amp = np.minimum(D[a + 1], D[-2])
            m = (amp > thr) & (D[a] < STILL * amp) & (D[-1] < STILL * amp)
            if k == 2: m &= D[-3] < HOLD * amp
            if m.any():
                m &= around(block_diff(F[-2], F[a])) < BACK * amp
                if m.any(): yield n - 1 - k, k, m, amp


def blobs(mask):
    """一帧里闪的块按远近分堆（相隔不到 NEAR 块算一堆）→ [[(行, 列)…]]"""
    left, out = set(map(tuple, np.argwhere(mask).tolist())), []
    while left:
        todo, cells = [left.pop()], []
        while todo:
            y, x = todo.pop()
            cells.append((y, x))
            close = {(v, u) for v, u in left if abs(v - y) <= NEAR and abs(u - x) <= NEAR}
            left -= close
            todo += close
        out.append(cells)
    return out


def segments(hits):
    """detect 的结果按位置、时间并成一处一处 → [{"from", "to": 帧号, "frames": {闪的帧}, "box": (列0, 行0, 列1, 行1) 含两端, "amp", "kinds": {1, 2}}]"""
    out = []
    for fr, k, mask, amp in hits:
        for cells in blobs(mask):
            ys, xs = zip(*cells)
            box, peak = (min(xs), min(ys), max(xs), max(ys)), max(float(amp[c]) for c in cells)
            s = next((s for s in out if fr - s["to"] <= MERGE and box[0] - NEAR <= s["box"][2] and s["box"][0] - NEAR <= box[2]
                      and box[1] - NEAR <= s["box"][3] and s["box"][1] - NEAR <= box[3]), None)
            if s is None:
                out.append({"from": fr, "to": fr, "frames": {fr}, "box": box, "amp": peak, "kinds": {k}})
                continue
            s.update({"from": min(s["from"], fr), "to": max(s["to"], fr), "amp": max(s["amp"], peak),
                      "box": (min(s["box"][0], box[0]), min(s["box"][1], box[1]), max(s["box"][2], box[2]), max(s["box"][3], box[3]))})
            s["frames"].add(fr)
            s["kinds"].add(k)
    return sorted(out, key=lambda s: s["from"])


def scan(frames, thr=THR):
    """→ (segments 的结果, 一共几帧)"""
    seen = 0
    def tally():
        nonlocal seen
        for f in frames:
            seen += 1
            yield f
    segs = segments(detect(tally(), thr))
    return segs, seen


def gray_frames(path):
    """ffmpeg 把视频解成 480×270 灰度（area 缩放），一帧一帧给出来"""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-vf", f"scale={W}:{H}:flags=area,format=gray",
                              "-fps_mode", "passthrough", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=err)
        while len(raw := p.stdout.read(W * H)) == W * H:
            yield np.frombuffer(raw, np.uint8).reshape(H, W)
        if p.wait():
            err.seek(0)
            sys.exit(f"ffmpeg 解不开 {path}：{err.read().decode(errors='replace').strip()}")


def probe(path):
    """→ (宽, 高, 帧率)"""
    s = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                                   "-of", "json", path], capture_output=True, text=True, check=True).stdout)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return s["width"], s["height"], int(num) / int(den)


def ts(fr, fps):
    s = fr / fps
    return f"{int(s // 60):02d}:{s % 60:04.1f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--thr", type=float, default=THR, help=f"跳进、跳出的块内平均亮度差要大过多少才算（默认 {THR:g}）")
    ap.add_argument("--strict", action="store_true", help="有疑似闪动就退出码 1")
    a = ap.parse_args()
    if not os.path.isfile(a.video): sys.exit(f"没有这个文件：{a.video}")
    t0 = time.time()
    w, h, fps = probe(a.video)
    segs, n = scan(gray_frames(a.video), a.thr)
    print(f"{os.path.basename(a.video)}  {n} 帧（{ts(n, fps)}）· {w}×{h} · 扫描 {time.time() - t0:.1f} 秒")
    print(f"疑似局部闪动 {len(segs)} 处（时间、帧号、原片上的像素框；照帧号去看，是字跳、某一块闪就改）：" if segs else "没有疑似局部闪动")
    sx, sy = w / W * B, h / H * B
    for s in segs:
        x0, y0, x1, y1 = s["box"]
        one = s["from"] == s["to"]
        when = ts(s["from"], fps) if one else f"{ts(s['from'], fps)}–{ts(s['to'], fps)}"
        fr = str(s["from"]) if one else f"{s['from']}–{s['to']}"
        kinds = "、".join({1: "闪一帧", 2: "闪两帧"}[k] for k in sorted(s["kinds"]))
        print(f"  {when:<15}  帧 {fr:<11}  x {x0 * sx:.0f}–{(x1 + 1) * sx:.0f}  y {y0 * sy:.0f}–{(y1 + 1) * sy:.0f}  {len(s['frames'])} 次（{kinds}）  幅度 {s['amp']:.0f}")
    sys.exit(1 if a.strict and segs else 0)


if __name__ == "__main__":
    main()
