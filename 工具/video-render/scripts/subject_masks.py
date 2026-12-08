"""底图的主体遮罩（试验「字压在主体后面」用）：public/<ep>/photos/<图>.jpg → public/<ep>/masks/<图>.png（RGBA，alpha = 主体）。
用法（在 工具/video-render 下）：python scripts/subject_masks.py <期号> S03 S08 …   |   python scripts/subject_masks.py <期号> --all
  --model <onnx>     抠像模型，默认 $PB_MODELS/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx（PB_MODELS 默认 E:\\models\\pixel-breath；用纯英文路径）
  --feather 1.5      边缘羽化（像素，按 2560 宽的图算；0 = 不羽化）
  --preview          另存 out/_masks/<期号>-<图>.jpg：主体染色叠在照片上，肉眼核一遍抠得对不对
模型：BiRefNet 通用轻量版（swin_v1_tiny，MIT），rembg 导出的 ONNX，输入 1×3×1024×1024（ImageNet 均值方差），输出 logits；CPU 一张图几秒。
遮罩和入库的照片同尺寸（≤ 2560×1440），引擎按推拉同步缩放；换过图要重跑。masks/ 不进 git。
"""
import os, sys, time

import numpy as np
from PIL import Image, ImageFilter

from common import ROOT, write_text

MODEL_NAME = "BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx"
MODELS_DIR = os.environ.get("PB_MODELS") or r"E:\models\pixel-breath"
SIDE = 1024
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)


def load_session(path):
    import onnxruntime as ort
    if not os.path.exists(path):
        sys.exit(f"没有抠像模型 {path}：下载 rembg 的 {MODEL_NAME}（github.com/danielgatis/rembg/releases/tag/v0.0.0）放到 {MODELS_DIR}，或 --model 指定")
    so = ort.SessionOptions()
    so.log_severity_level = 3
    return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])


def predict(sess, im):
    """PIL RGB → 0–1 的主体概率图（原图尺寸）"""
    x = np.asarray(im.resize((SIDE, SIDE), Image.BILINEAR), np.float32) / 255.0
    x = ((x - MEAN) / STD).transpose(2, 0, 1)[None]
    out = sess.run(None, {sess.get_inputs()[0].name: x})[0]
    pred = out[0, 0] if out.ndim == 4 else out[0]
    pred = 1.0 / (1.0 + np.exp(-pred))                      # logits → 概率
    lo, hi = pred.min(), pred.max()
    if hi > lo: pred = (pred - lo) / (hi - lo)
    return np.asarray(Image.fromarray((pred * 255).astype(np.uint8)).resize(im.size, Image.BILINEAR), np.float32) / 255.0


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args: sys.exit(__doc__)
    ep = args[0]
    model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else os.path.join(MODELS_DIR, MODEL_NAME)
    feather = float(sys.argv[sys.argv.index("--feather") + 1]) if "--feather" in sys.argv else 1.5
    preview = "--preview" in sys.argv
    photos = f"{ROOT}/public/{ep}/photos"
    codes = sorted(os.path.splitext(f)[0] for f in os.listdir(photos) if f.lower().endswith(".jpg")) if "--all" in sys.argv else args[1:]
    if not codes: sys.exit("要哪几张图的遮罩？写编号（S03 S08）或 --all")
    out = f"{ROOT}/public/{ep}/masks"
    os.makedirs(out, exist_ok=True)
    if preview: os.makedirs(f"{ROOT}/out/_masks", exist_ok=True)
    sess = load_session(model)
    for c in codes:
        src = f"{photos}/{c}.jpg"
        if not os.path.exists(src): print(f"  ⚠ 没有 {os.path.relpath(src, ROOT)}（先入库）"); continue
        t0 = time.time()
        im = Image.open(src).convert("RGB")
        m = predict(sess, im)
        mask = Image.fromarray((m * 255).astype(np.uint8), "L")
        if feather > 0: mask = mask.filter(ImageFilter.GaussianBlur(feather * im.width / 2560))
        rgba = Image.new("RGBA", im.size, (255, 255, 255, 0))
        rgba.putalpha(mask)
        tmp = f"{out}/{c}.png.tmp"
        rgba.save(tmp, "PNG", optimize=True)
        os.replace(tmp, f"{out}/{c}.png")
        a = np.asarray(mask) > 127
        ys, xs = np.where(a)
        box = f"x {xs.min() / im.width:.2f}–{xs.max() / im.width:.2f}, y {ys.min() / im.height:.2f}–{ys.max() / im.height:.2f}" if len(xs) else "空"
        print(f"  {c}: 主体占 {a.mean():.1%}（{box}），{time.time() - t0:.1f} 秒 → public/{ep}/masks/{c}.png")
        if preview:
            tint = Image.new("RGB", im.size, (255, 80, 40))
            Image.composite(Image.blend(im, tint, 0.55), im, mask).resize((1280, 720)).save(f"{ROOT}/out/_masks/{ep}-{c}.jpg", quality=85)
    write_text(f"{out}/来源.txt", f"{os.path.basename(model)}\nfeather {feather}\n")


if __name__ == "__main__":
    main()
