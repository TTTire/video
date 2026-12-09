"""字踩在重音词上：photo.json 里的字写 "word": "<词>"（这条要点里这个词出现不止一次时加 "nth": 第几次），
这条字就在那个词开口的时候出现；脚本从粗剪的逐字时间里找到词、把 delay（帧）写回 photo.json，引擎照旧只读 delay。
用法（在 工具/video-render 下）：
  python scripts/word_delays.py <期号> [--words <粗剪.words.json>] [--dry]
不写 word 的字不动。recut.py 重剪以后会按新的 words.json 重新对一遍（剪掉的词会报出来）；check_ep.py 查每条挂了词的字：
词找不到、delay 和词对不上都拦。
出字提前 LEAD = 3 帧（100 毫秒）：字是 10 帧 easeOut 渐显（motion.ts DUR.fade），提前 3 帧到词开口时已显出约 2/3，
画面比声音早 100 毫秒在 ITU-R BT.1359 的察觉阈（画面早 ≤ 125 毫秒）之内，而 Whisper 的逐字时间本身也有几十毫秒的抖动。
砸入（slam）第 7 帧撞上、盖章（stamp）第 6 帧落定：这两种提前 7 / 6 帧，落定那一帧就是词开口（音效也对在那一帧）。
粗剪的 words.json：photo.json 写了 roughcut 就先找它旁边的同名 .words.json，再找 粗剪/<选题名>-粗剪.words.json。
"""
import json, os, re, sys

from common import FPS, ROOT, package_dir, package_file, write_json

LEAD = {"slam": 7, "stamp": 6}   # 其余 3（fx.tsx 的 Slam / STAMP_LAND）
LEAD_DEFAULT = 3
PLAIN = re.compile(r"[^0-9A-Za-z\u3400-\u9fff\uf900-\ufaff]")
SLACK = 0.25   # 要点起点 = 开口前 0.1 秒，再放宽一点，别把要点第一个词漏在窗口外


def words_file(folder, spec, card):
    """本期粗剪的 words.json 路径（存在的那个；都不存在返回 粗剪/ 下的默认路径，给报错用）"""
    name = os.path.basename(card)[:-len("-讲稿卡.md")]
    cands = []
    if spec.get("roughcut"): cands.append(os.path.join(folder, os.path.splitext(spec["roughcut"])[0] + ".words.json"))
    cands.append(os.path.join(folder, "粗剪", f"{name}-粗剪.words.json"))
    return next((p for p in cands if os.path.exists(p)), cands[-1])


def load_words(path):
    """words.json → 逐字 [(字, 开口秒)]：一个 token 里有几个字就按时长平分；标点、空格丢掉"""
    data = json.load(open(path, encoding="utf-8"))
    out = []
    for seg in data["segments"]:
        for w in seg["words"]:
            chars = PLAIN.sub("", w["word"])
            if not chars: continue
            step = (w["end"] - w["start"]) / len(chars)
            out.extend((c, w["start"] + i * step) for i, c in enumerate(chars))
    return out


def find_word(words, word, t0, t1, nth=1):
    """在 [t0, t1) 秒里找词的第 nth 次出现 → (开口秒, 出现次数)；没找够返回 (None, 次数)"""
    chars = [(c, t) for c, t in words if t0 <= t < t1]
    text = "".join(c for c, _ in chars)
    hits, pos = [], 0
    while True:
        i = text.find(word, pos)
        if i < 0: break
        hits.append(chars[i][1]); pos = i + 1
    return (hits[nth - 1] if len(hits) >= nth else None), len(hits)


def resolve_item(it, words, p0, p1):
    """一条挂了词的字 → (该写的 delay, 错误说明)。p0 / p1 是这条要点和下一条要点的全片帧"""
    word = PLAIN.sub("", str(it["word"]))
    nth = int(it.get("nth") or 1)
    if not word: return None, "word 是空的"
    t, n = find_word(words, word, p0 / FPS - SLACK, p1 / FPS, nth)
    if t is None:
        return None, (f"这条要点（{p0 / FPS:.1f}–{p1 / FPS:.1f} 秒）的转写里没有「{word}」" if n == 0
                      else f"「{word}」在这条要点里只出现 {n} 次，nth 写的是 {nth}")
    return max(0, round(t * FPS) - LEAD.get(it.get("type"), LEAD_DEFAULT) - p0), None


def resolve(spec, tl, words):
    """photo.json 里所有挂了词的字按 words 重算 delay（原地改）→ (改动 [(场景, 字, 词, 旧 delay, 新 delay)], 错误 [(场景, 字, 词, 说明)])"""
    by_id = {sc["id"]: sc for sc in spec.get("scenes", [])}
    changes, errors = [], []
    for sc_t in tl["scenes"]:
        sc = by_id.get(sc_t["scene"])
        if sc is None or sc_t["scene"] == "chapter": continue
        f0, dur, steps = sc_t["from"], sc_t["dur"], sc_t["steps"]
        for it in sc.get("items") or []:
            if it.get("word") is None: continue
            s = it.get("at") or 0
            if s > len(steps) - 1: continue   # 下标越界 check_ep 会拦
            p0 = f0 + steps[s]
            p1 = f0 + (steps[s + 1] if s + 1 < len(steps) else dur)
            want, err = resolve_item(it, words, p0, p1)
            label = (it.get("text") or it.get("name") or "")[:12]
            if err: errors.append((sc["id"], label, it["word"], err)); continue
            if it.get("delay") != want:
                changes.append((sc["id"], label, it["word"], it.get("delay"), want))
                it["delay"] = want
    return changes, errors


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args: sys.exit(__doc__)
    ep = args[0]
    src = f"{ROOT}/src/{ep}"
    spec = json.load(open(f"{src}/photo.json", encoding="utf-8"))
    tl_path = f"{src}/timeline.json"
    if not os.path.exists(tl_path): sys.exit(f"没有 {tl_path}：先跑 make_timeline.py")
    tl = json.load(open(tl_path, encoding="utf-8"))
    if tl.get("source") != "starts": sys.exit("时间轴还是录前按字数估的：挂词要等粗剪和起点表（make_timeline.py --starts）")
    folder = package_dir(ep, spec)
    card = folder and package_file(folder, "讲稿卡")
    if not card: sys.exit("找不到选题文件夹或讲稿卡：photo.json 写上 \"folder\"")
    path = sys.argv[sys.argv.index("--words") + 1] if "--words" in sys.argv else words_file(folder, spec, card)
    if not os.path.exists(path): sys.exit(f"没有粗剪的逐字时间：{path}")
    n_word = sum(1 for sc in spec.get("scenes", []) for it in sc.get("items") or [] if it.get("word") is not None)
    changes, errors = resolve(spec, tl, load_words(path))
    for sid, label, word, old, new in changes: print(f"  {sid} 「{label}」挂「{word}」：delay {old} → {new}")
    for sid, label, word, err in errors: print(f"  ✗ {sid} 「{label}」挂「{word}」：{err}")
    if changes and "--dry" not in sys.argv: write_json(f"{src}/photo.json", spec)
    print(f"{ep}: 挂词的字 {n_word} 条，改了 {len(changes)} 处 delay{'（--dry，没写）' if '--dry' in sys.argv and changes else ''}，找不到的 {len(errors)} 条")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
