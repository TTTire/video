"""阶段 4.4：全程自动跑之前先修的坑（旧方案 P0-1 / 3 / 7 / 8 / 9），每条一个能复现的小测试。
在 工具/video-render 下跑：python -m pytest tests/test_p0.py
都在 tmp_path 里搭最小的一期（讲稿卡、发布清单、src/<期号>/），脚本的 ROOT 指过去，不碰真实的 src/<期号>、public/。
"""
import json
import os
import re
import runpy
import subprocess
import sys

import pytest
from PIL import Image

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)
import aroll_face  # noqa: E402
import check_ep  # noqa: E402
import common  # noqa: E402
import import_cards  # noqa: E402
import import_photos  # noqa: E402
import make_timeline  # noqa: E402
import render_seq  # noqa: E402
import scenes_from_checklist as sfc  # noqa: E402
from card import parse_card  # noqa: E402

EP = "t01"
CARD = """# 测试 — 讲稿卡

## 开头

1. 开场第一句
2. 开场第二句
3. 开场第三句

## 第 1 章 标题

1. 第一章第一条
2. 第一章第二条
3. 第一章第三条
"""
IDS = ["0.1", "0.2", "0.3", "1.0", "1.1", "1.2", "1.3"]
CHECKLIST = """## 画面与素材清单

### 分场景

| # | 场景 id | 起始要点 | 这段在讲什么 | 图 | 叠字 | 环境声 |
|---|---|---|---|---|---|---|
| 1 | hook | 0.1 | 开场 | S01 | 「一句话」 | — |
| 2 | sky | 0.2 | 第二句 | S02 | — | — |
| 3 | chapter | 1.0 | 章节卡 | — | — | — |
| 4 | desk | 1.1 | 第一条 | S03 | — | — |
| 5 | face | 1.2 | 第二条 | S04 | — | — |

### 出图清单

| 编号 | 画面 | 文字放哪侧 | 用在 |
|---|---|---|---|
| S01 | 街景 | BW | hook |
| S02 | 天空 | TW | sky |
| S03 | 桌面 | BR | desk |
| S04 | 人像 | — | face |
"""
SCENEMAP = {"0.1": "hook", "0.2": "sky", "1.0": "chapter", "1.1": "desk", "1.2": "face"}
GOOD_STARTS = {"0.1": "00:00.0", "0.2": "00:03.0", "0.3": "00:05.0", "1.0": "00:08.0", "1.1": "00:08.8", "1.2": 12, "1.3": "0:00:15.0", "end": "00:18.0"}
# 每条规则各种一处：1.3 没填、9.9 讲稿卡没有、1.0 格式不对、1.2 往回走、0.1 负数、1.1 超过 end；0.2 → 0.3 只差 0.3 秒（提醒）
BAD_STARTS = {"0.1": -1, "0.2": "00:01.0", "0.3": "00:01.3", "1.0": "1:2:3:4", "1.1": "00:06.0", "1.2": "00:05.0", "9.9": "00:05.2", "end": "0:00:05.5"}
BAD_ERRORS = [(None, "没填：1.3"), (None, "讲稿卡里没有：9.9"), ("1.0", "时间「1:2:3:4」格式不对：写秒数或 mm:ss.s"),
              ("1.2", "1.2（5.0 秒）比上一条 1.1（6.0 秒）早：时间往回走了"),
              ("0.1", "-1.0 秒不在 0 到 end（5.5）之间"), ("1.1", "6.0 秒不在 0 到 end（5.5）之间")]
BAD_WARNINGS = [("0.3", "0.2 和 0.3 只差 0.30 秒：没讲的要点要填得和下一条完全一样，不然那一场会闪一下")]


def episode(tmp_path, monkeypatch, *modules):
    """tmp_path 里搭一期：选题文件夹（讲稿卡 + 发布清单）和渲染工程 vr/src/<期号>/；这些模块的 ROOT 指到 vr"""
    root = tmp_path / "vr"
    (root / "src" / EP).mkdir(parents=True)
    for m in modules: monkeypatch.setattr(m, "ROOT", str(root))
    pkg = tmp_path / "选题"
    pkg.mkdir()
    (pkg / "测试-讲稿卡.md").write_text(CARD, encoding="utf-8")
    (pkg / "测试-发布清单.md").write_text(CHECKLIST, encoding="utf-8")
    return root, pkg / "测试-讲稿卡.md", pkg / "测试-发布清单.md"


def run(monkeypatch, fn, *argv):
    monkeypatch.setattr(sys, "argv", ["script.py", *map(str, argv)])
    return fn()


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def replaced(monkeypatch):
    """记下每次 os.replace（照常执行）：原子写 = 先写同目录的 .tmp，再整个换上去"""
    real, done = os.replace, []
    norm = lambda p: os.path.normcase(os.path.abspath(str(p)))
    def spy(a, b):
        done.append((norm(a), norm(b)))
        real(a, b)
    monkeypatch.setattr(os, "replace", spy)
    return lambda path: (norm(path) + ".tmp", norm(path)) in done


def formatted(path, indent=None, newline="", ascii=False):
    """文件内容就是 json.dumps(…, indent) + newline：和改之前的写法一字不差（缩进、末尾换不换行、中文转不转义、LF）"""
    raw = path.read_bytes().decode("utf-8")
    return raw == json.dumps(json.loads(raw), ensure_ascii=ascii, indent=indent) + newline


# ---------- P0-1：--frames 不带 --out 会截短覆盖成片 ----------
def test_p0_1_partial_frames_need_explicit_out(tmp_path, monkeypatch):
    root = tmp_path / "vr"
    (root / "src" / EP).mkdir(parents=True)
    dump(root / "src" / EP / "timeline.json", {"total": 900})
    monkeypatch.setattr(render_seq, "ROOT", str(root))
    monkeypatch.chdir(root)
    for extra in ([], ["--out", f"out/{EP}-full.mp4"], ["--out", f"out/{EP}-check-full.mp4"]):   # 不写；render.py aroll / fullcheck 传的整片文件名
        with pytest.raises(SystemExit, match="加 --out"):
            run(monkeypatch, render_seq.main, EP, "--frames", "0-99", *extra)
    assert not (root / "out").exists()                                      # 报错之前什么都没动
    assert render_seq.frame_range(EP, "0-99", "out/片段.mp4", 900)[:2] == (0, 99)
    assert render_seq.frame_range(EP, "0-899", None, 900) == (0, 899, os.path.abspath(f"{root}/out/{EP}-photo.mp4"))   # 写满整片照常


# ---------- P0-3：时间轴等 JSON 写到一半中断会坏（每个状态文件都要原子写，格式和以前一样） ----------
def test_p0_3_make_timeline_atomic(tmp_path, monkeypatch, replaced):
    root, card, _ = episode(tmp_path, monkeypatch, make_timeline)
    src = root / "src" / EP
    dump(src / "scenemap.json", SCENEMAP)
    starts, tl = src / "starts.json", src / "timeline.json"
    with pytest.raises(SystemExit, match="已生成空的要点起点表"):
        run(monkeypatch, make_timeline.main, card, EP, "--starts", starts)
    assert replaced(starts) and formatted(starts, indent=1, newline="\n")
    assert json.loads(starts.read_text(encoding="utf-8")) == {**{i: None for i in IDS}, "end": None}
    dump(starts, GOOD_STARTS)
    run(monkeypatch, make_timeline.main, card, EP, "--starts", starts)
    assert replaced(tl) and formatted(tl)                                    # 一整行、末尾不换行，和以前一样
    old = tl.read_bytes()
    dump(starts, {**GOOD_STARTS, "end": "00:20.0"})

    def ctrl_c(a, b): raise KeyboardInterrupt                               # 新时间轴写完、换上去之前按了 Ctrl+C
    monkeypatch.setattr(os, "replace", ctrl_c)
    with pytest.raises(KeyboardInterrupt):
        run(monkeypatch, make_timeline.main, card, EP, "--starts", starts)
    assert tl.read_bytes() == old                                            # 旧时间轴原样还在


def test_p0_3_scenes_from_checklist_atomic(tmp_path, monkeypatch, replaced):
    root, card, md = episode(tmp_path, monkeypatch, sfc)
    run(monkeypatch, sfc.main, md, card, EP)
    src = root / "src" / EP
    assert all(replaced(src / f) for f in ("scenemap.json", "scene-names.json", "photo.json"))
    assert formatted(src / "scenemap.json") and formatted(src / "scene-names.json", indent=1) and formatted(src / "photo.json", indent=2, newline="\n")
    assert json.loads((src / "scenemap.json").read_text(encoding="utf-8")) == SCENEMAP


def test_p0_3_aroll_face_atomic(tmp_path, monkeypatch, replaced):
    root = tmp_path / "vr"
    (root / "src" / EP).mkdir(parents=True)
    (root / "src" / "photo").mkdir()
    monkeypatch.setattr(aroll_face, "ROOT", str(root))
    aroll_face.write_track(EP, f"{EP}/aroll.mp4", 123, 300, [[0, 0.5, 0.42], [299, 0.51, 0.4]])
    aroll_face.sync_module()
    track, faces = root / "src" / EP / "aroll-face.json", root / "src" / "photo" / "faces.ts"
    assert replaced(track) and replaced(faces)
    note = json.dumps(aroll_face.NOTE, ensure_ascii=False)
    assert track.read_bytes().decode("utf-8") == (f'{{"src": "{EP}/aroll.mp4", "bytes": 123, "frames": 300, "note": {note}, "keys": [\n'
                                                  "    [0, 0.5, 0.42],\n    [299, 0.51, 0.4]\n]}\n")   # 一行一个关键帧
    assert faces.read_bytes().decode("utf-8") == ("// 出镜层脸轨：scripts/aroll_face.py 按 src/*/aroll-face.json 生成，别手改\n"
                                                  "import type {FaceKey} from './aroll';\n"
                                                  f"import {EP} from '../{EP}/aroll-face.json';\n\n"
                                                  "export const FACE_TRACKS: Record<string, FaceKey[]> = {\n"
                                                  f"  {aroll_face.comp_of(EP)}: {EP}.keys as FaceKey[],\n}};\n")


def test_p0_3_import_sfx_atomic(tmp_path, monkeypatch, replaced):
    root, lib = tmp_path / "video-render", tmp_path / "音效库"   # import_sfx 读 ROOT 旁边的 音效库/
    (root / "src").mkdir(parents=True)
    lib.mkdir()
    (lib / "pop-测试.wav").write_bytes(b"RIFF")
    (lib / "补充音效清单.md").write_text("-", encoding="utf-8")
    monkeypatch.setattr(common, "ROOT", str(root))

    def ffmpeg(cmd, **kw):                                                   # 不真转码：只生成输出文件；量峰值（输出到 -）回一个假读数
        if cmd[-1] != "-": open(cmd[-1], "wb").close()
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="max_volume: -6.0 dB\n")
    monkeypatch.setattr(subprocess, "run", ffmpeg)
    monkeypatch.setattr(subprocess, "check_output", lambda cmd, **kw: b"0.50\n")
    runpy.run_path(os.path.join(SCRIPTS, "import_sfx.py"), run_name="__main__")
    manifest = root / "src" / "sfx-manifest.json"
    assert replaced(manifest) and formatted(manifest, indent=1)
    assert json.loads(manifest.read_text(encoding="utf-8")) == {"pop": [{"file": "pop_1.wav", "dur": 0.5, "from": "pop-测试.wav", "variant": "测试"}]}


def test_p0_3_new_episode_atomic(tmp_path, monkeypatch, replaced):
    root = tmp_path / "vr"
    (root / "src").mkdir(parents=True)
    (root / "src" / "Root.tsx").write_text("// ---- 通用照片引擎的期数\n// ---- /imports ----\nexport const EPISODES = [\n  // ---- /episodes ----\n];\n", encoding="utf-8")
    monkeypatch.setattr(common, "ROOT", str(root))
    monkeypatch.setattr(sys, "argv", ["new_episode.py", "ai99"])
    runpy.run_path(os.path.join(SCRIPTS, "new_episode.py"), run_name="__main__")
    src = root / "src" / "ai99"
    assert all(replaced(src / f) for f in ("timeline.json", "scenemap.json", "scene-names.json", "photo.json", "custom.tsx"))
    assert replaced(root / "src" / "Root.tsx") and "{id: 'Ai99'" in (root / "src" / "Root.tsx").read_text(encoding="utf-8")
    assert formatted(src / "timeline.json", ascii=True) and formatted(src / "photo.json", indent=2)   # 占位时间轴一直是转义的中文


# ---------- P0-7：底部整行（BW）压暗方向反；没写区域时骨架硬写 grad: left ----------
def test_p0_7_grad_by_row_and_column(tmp_path, monkeypatch):
    root, card, md = episode(tmp_path, monkeypatch, sfc)
    run(monkeypatch, sfc.main, md, card, EP)
    spec = json.loads((root / "src" / EP / "photo.json").read_text(encoding="utf-8"))
    got = {sc["id"]: (sc.get("box"), sc.get("grad")) for sc in spec["scenes"]}
    assert got == {"hook": ("BW", "bottom"), "sky": ("TW", "top"), "desk": ("BR", "right"), "face": (None, None)}   # 没写区域：不写 grad，走母版
    assert sfc.REGION_GRAD == {"TL": "left", "TC": "top", "TR": "right", "TW": "top", "ML": "left", "MC": "all", "MR": "right", "MW": "all",
                               "BL": "left", "BC": "bottom", "BR": "right", "BW": "bottom"}
    kit = open(os.path.join(SCRIPTS, "..", "src", "photo", "kit.tsx"), encoding="utf-8").read()
    assert set(sfc.REGION_GRAD.values()) <= set(re.findall(r"'(\w+)'", re.search(r"export type Grad = ([^;]+);", kit).group(1)))


# ---------- P0-8：占位图被当成已入库 ----------
@pytest.mark.parametrize("mod, kind, sub", [(import_photos, "S", "photos"), (import_cards, "C", "cards")])
def test_p0_8_placeholder_counts_as_missing(tmp_path, monkeypatch, capsys, mod, kind, sub):
    root = tmp_path / "vr"
    lib = root / "public" / EP / sub
    lib.mkdir(parents=True)
    monkeypatch.setattr(mod, "ROOT", str(root))
    Image.new("RGB", (64, 36)).save(lib / f"{kind}02.jpg", comment=b"placeholder")   # placeholder_photos.py 出的占位图
    Image.new("RGB", (64, 36)).save(lib / f"{kind}03.jpg")                           # 以前入过库的真图
    pics = tmp_path / "图片素材"
    pics.mkdir()
    Image.new("RGB", (64, 36), "white").save(pics / f"{kind}01 新图.png")            # 这次入库的
    md = tmp_path / "发布清单.md"
    md.write_text("## 画面与素材清单\n\n| 编号 | 画面 |\n|---|---|\n" + "".join(f"| {kind}0{n} | 图 |\n" for n in range(1, 5)), encoding="utf-8")
    run(monkeypatch, mod.main, pics, EP, "--need", md)
    out = capsys.readouterr().out
    assert f"还缺：{kind}02 {kind}04\n" in out
    assert f"还是占位图：{kind}02（" in out


# ---------- P0-9：起点表不查格式和范围 ----------
def test_p0_9_parse_starts_rules():
    assert [common.start_seconds(v) for v in (75, "75", "01:05.5", "1:01:05.5", "01:75", "1:2:3:4", "-1", "abc", True, float("nan"))] == \
        [75.0, 75.0, 65.5, 3665.5, None, None, None, None, None, None]
    sec, errors, warnings = common.parse_starts(BAD_STARTS, IDS)
    assert (errors, warnings) == (BAD_ERRORS, BAD_WARNINGS)
    assert sec["end"] == 5.5 and sec["0.2"] == 1.0
    assert common.parse_starts(GOOD_STARTS, IDS)[1:] == ([], [])


def test_p0_9_make_timeline_refuses_bad_starts(tmp_path, monkeypatch, capsys):
    root, card, _ = episode(tmp_path, monkeypatch, make_timeline)
    src = root / "src" / EP
    dump(src / "scenemap.json", SCENEMAP)
    dump(src / "starts.json", BAD_STARTS)
    with pytest.raises(SystemExit) as e:
        run(monkeypatch, make_timeline.main, card, EP, "--starts", src / "starts.json")
    msg = str(e.value)
    assert all((f"  {k}：{m}" if k else f"  {m}") in msg for k, m in BAD_ERRORS)   # 每处错都列出来，带要点 id
    assert "⚠ 起点表 0.3：" in capsys.readouterr().out
    assert not (src / "timeline.json").exists()                                  # 校验在写任何东西之前


def test_p0_9_check_ep_same_rules(tmp_path, monkeypatch):
    """check_ep 改用 common.parse_starts 后，说明和级别照旧：拦 + 只差不到 0.5 秒的提醒（报告按级别分组打印，同级内顺序也照旧）"""
    _, card, _ = episode(tmp_path, monkeypatch)
    points = parse_card(card)
    b = {"ep": EP, "spec": {"scenes": [], "photos": f"{EP}/photos"}, "tl": {"total": 30, "scenes": [], "points": {i: 0 for i in IDS}, "source": "starts"},
         "smap": None, "starts": BAD_STARTS, "folder": str(tmp_path), "card": str(card), "checklist": None, "points": points, "manifest": {}, "custom": ""}
    R, _ = check_ep.check(b, "final")
    got = lambda level: [(f["where"], f["msg"]) for f in R.items if f["kind"] == "起点表" and f["level"] == level]
    where = lambda k: f"starts.json {k}" if k else "starts.json"
    assert got("拦") == [(where(k), m) for k, m in BAD_ERRORS]
    assert got("提醒") == [(where(k), m) for k, m in BAD_WARNINGS]
