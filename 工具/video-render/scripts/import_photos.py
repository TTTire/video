"""把你出好的图入库：校验编号齐不齐 → 统一裁成 16:9 → 统一命名 → 写到 public/<epN>/photos/
用法：python scripts/import_photos.py <图片文件夹> <期号如 ep7> [--need 发布清单.md] [--min 2560]

- 文件名里有 S01 / S20A 这种编号即可（大小写、前后缀都行），比如 "S03 封口机特写.png"、"s20b.jpg"；编号后面别紧跟字母（"S06new.jpg" 不认）。
- 一个编号只能有一个文件：换图时旧的没删、新旧并存，就先停下来列出来（不然用的是哪一张说不准）。
- --need 给发布清单时，会对照「画面与素材清单」里出现的编号，列出还缺哪几张；库里只有占位图（placeholder_photos.py 出的）的也算缺，另列「还是占位图」。
- 非 16:9 的图按中心裁切；宽度不足 --min（默认 2560，和收料、check_ep.py 的要求一样）的会警告。
- 输出统一为 JPG（质量 92），长边不超过 2560。
"""
import os, re, sys
from PIL import Image

from common import IMG_EXT, code_of, duplicate_note, note_sources, raw_images, still_missing

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def needed_codes(md):
    txt = open(md, encoding="utf-8").read()
    i = txt.find("## 画面与素材清单")
    sec = txt[i:] if i >= 0 else txt
    j = sec.find("\n## ", 5)
    sec = sec[:j] if j > 0 else sec
    return sorted({code_of(x, "S") for x in re.findall(r"S\d{1,2}[A-Za-z]?", sec) if code_of(x, "S")})


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src, ep = args[0], args[1]
    need = sys.argv[sys.argv.index("--need") + 1] if "--need" in sys.argv else None
    mn = int(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 2560
    out = f"{ROOT}/public/{ep}/photos"
    os.makedirs(out, exist_ok=True)
    files, dups = raw_images(src, "S")
    if dups: sys.exit("同一个编号有几个文件，先留一个再入库：" + duplicate_note(dups))
    for f in sorted(os.listdir(src)):
        if f.lower().endswith(IMG_EXT) and not code_of(f, "S"):
            near = re.search(r"(?<![A-Za-z0-9])S\d{1,2}[A-Za-z]{2,}", f, re.I)
            print(f"  跳过（没有编号）: {f}" + ("（编号后面紧跟着字母，没认成编号：改成「S06.jpg」或在编号后加空格）" if near else ""))
    seen = {}
    for c, f in sorted(files.items()):
        im = Image.open(f"{src}/{f}").convert("RGB")
        w, h = im.size
        warn = " ⚠ 分辨率偏低" if w < mn else ""
        tw, th = (w, round(w * 9 / 16)) if w / h >= 16 / 9 else (round(h * 16 / 9), h)
        if w / h > 16 / 9 + 0.01: tw, th = round(h * 16 / 9), h
        if abs(w / h - 16 / 9) > 0.01:
            left, top = (w - tw) // 2, (h - th) // 2
            im = im.crop((left, top, left + tw, top + th))
        if im.width > 2560: im = im.resize((2560, 1440), Image.LANCZOS)
        im.save(f"{out}/{c}.jpg", quality=92)
        seen[c] = f
        print(f"  {f:40s} → {c}.jpg  {w}×{h} → {im.width}×{im.height}{warn}")
    note_sources(out, seen, src)
    print(f"\n入库 {len(seen)} 张 → {out}")
    if need:
        want = needed_codes(need)
        missing, held = still_missing(want, seen, out)
        extra = [c for c in seen if c not in want]
        print(f"清单需要 {len(want)} 张：{' '.join(want)}")
        print("还缺：" + (" ".join(missing) if missing else "无 ✓"))
        if held: print("还是占位图：" + " ".join(held) + "（算在还缺里：换成真图再入库）")
        if extra: print("清单里没有但入库了：" + " ".join(extra))


if __name__ == "__main__":
    main()
