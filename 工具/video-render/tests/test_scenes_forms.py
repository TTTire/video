"""scenes_from_checklist.py：分场景表叠字列里的展示形式名（「」外面的方括号）。
在 工具/video-render 下跑：python -m pytest tests/test_scenes_forms.py
都在 tmp_path 里搭最小的一期（讲稿卡、发布清单、图片素材/ 里的 D 截图），脚本的 ROOT 指过去，不碰真实的 src/<期号>。
"""
import json
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import scenes_from_checklist as sfc  # noqa: E402

EP = "t02"
CARD = """# 测试 — 讲稿卡

## 开头

1. 开场第一句
2. 开场第二句

## 第 1 章 证据

1. 论文怎么问的
2. 问出来的数
3. 两篇报道
4. 罗列四样
5. 没截到的
6. 讲述性的一条
"""
CHECKLIST = """## 画面与素材清单

### 分场景

| # | 场景 id | 起始要点 | 这段在讲什么 | 图 | 叠字 | 环境声 |
|---|---|---|---|---|---|---|
| 01 | hook | 0.1 | 开场 | S01 | 「门口排了十几个人」「老板：再叫一个人」 | 街道夜晚 |
| 02 | chart | 0.2 | 柱状图 | S02 | 柱状图（代码）[[青]] | — |
| 03 | chapter | 1.0 | 第 1 章 章节卡 | — | — | — |
| 04 | paper | 1.1 | 论文原文 | D01 D02（底图 S03） | [document#5] 先出照片「给你多少钱，」「你肯一整年[[不用]]它？」 | — |
| 05 | two | 1.3 | 两篇报道 | D04 D03（底图 S03） | [document#2][document#6] 先亮标题，翻页再亮"那一句"；短译：一句话 | — |
| 06 | wall | 1.4 | 罗列四样 | S04 | [tagwall]「配给」[徽章:Kimi] | — |
| 07 | ghost | 1.5 | 没截到的 | S04 | [document#9]「“原话”」 | — |
| 08 | story | 1.6 | 讲述 | S04 | —（讲述性，不上字） | — |

### 出图清单

| 编号 | 画面 | 文字放哪侧 | 用在 |
|---|---|---|---|
| S01 | 街景 | TL | 01 |
| S03 | 书桌 | TR | 04, 05 |

### 文档页截图（写稿侧截，不用出图）

| 编号 | 截的是什么 | 高亮哪一句 | 对应事实核对 | 用在 |
|---|---|---|---|---|
| D01 | 论文首页 | 标题 | 5 | 04 |
| D02 | 论文第 4 页 | 表 1 | 5 | 04 |
| D03 | 报道 A | 一句 | 1、6 | 05 |
| D04 | 报道 B | 一句 | 2 | 05 |

## 事实核对

1. 来源一
2. 来源二
"""
# 图片素材/ 里的 D 截图：文件名带编号就认（大小写都行、可以是 jpg）；D04 故意没截
SHOTS = {"D01 论文首页.png": (300, 400), "d02.png": (320, 420), "D03 报道A.jpg": (500, 200)}


@pytest.fixture
def built(tmp_path, monkeypatch, capsys):
    """搭一期、跑一次（photo.json 还不存在 → 写骨架）→ ({场景 id: 场景}, 打印的输出)"""
    root, pkg = tmp_path / "vr", tmp_path / "选题"
    monkeypatch.setattr(sfc, "ROOT", str(root))
    (pkg / "图片素材").mkdir(parents=True)
    card, md = pkg / "测试-讲稿卡.md", pkg / "测试-发布清单.md"
    card.write_text(CARD, encoding="utf-8")
    md.write_text(CHECKLIST, encoding="utf-8")
    for name, size in SHOTS.items():
        Image.new("RGB", size, "white").save(pkg / "图片素材" / name)
    monkeypatch.setattr(sys, "argv", ["scenes_from_checklist.py", str(md), str(card), EP])
    sfc.main()
    spec = json.loads((root / "src" / EP / "photo.json").read_text(encoding="utf-8"))
    return {sc["id"]: sc for sc in spec["scenes"]}, capsys.readouterr().out


def test_document_maps_fact_to_doc_pages(built):
    scenes, out = built
    paper, two = scenes["paper"], scenes["two"]
    # 事实核对 5 → D01、D02（表里的顺序）；src / w / h 同 import_docs.py：<期号>/docs/D01.png + 原图像素
    assert paper["doc"] == {"pages": [{"src": f"{EP}/docs/D01.png", "w": 300, "h": 400}, {"src": f"{EP}/docs/D02.png", "w": 320, "h": 420}], "beats": []}
    # 方括号换成文档页的 custom，「」里的字照常挂到要点上
    assert paper["items"] == [{"type": "custom", "name": "doc"}, {"type": "h", "text": "给你多少钱，", "at": 0}, {"type": "h", "text": "你肯一整年[[不用]]它？", "at": 1}]
    assert (paper["photo"], paper["box"], paper["grad"], paper["arollSide"]) == ("S03", "TR", "right", "right")
    # 文档页场景里「」的字只能出在文档页滑入之前：骨架照挂，打印提醒
    assert "⚠ 场景 paper 是文档页：「给你多少钱，」「你肯一整年[[不用]]它？」只能出在文档页滑入之前" in out
    # 一格两个：按写的顺序接上（#2 → D04，#6 → 「1、6」那行的 D03）；没截的 D04 先写 0，并报出来
    assert two["doc"]["pages"] == [{"src": f"{EP}/docs/D04.png", "w": 0, "h": 0}, {"src": f"{EP}/docs/D03.png", "w": 500, "h": 200}]
    assert two["items"] == [{"type": "custom", "name": "doc"}] and two["arollSide"] == "right"   # 方括号外面的高亮说明、短译不出字
    assert "⚠ 场景 two：图片素材/ 里没有 D04" in out
    assert "文档页：paper（D01 D02）、two（D04 D03）" in out
    assert "custom.tsx 还没注册文档页" in out


def test_unknown_form_warns_and_emits_no_text(built):
    scenes, out = built
    assert "⚠ 引擎还没有 [tagwall]：场景 wall 先用卡片" in out
    assert "⚠ 引擎还没有 [徽章:Kimi]：场景 wall 先用卡片" in out
    assert scenes["wall"]["items"] == [{"type": "h", "text": "配给", "at": 0}] and "doc" not in scenes["wall"]
    # 事实核对 9 在文档页截图表里没有 D：报场景名，不出文档页
    assert "⚠ 场景 ghost：[document#9] 在「文档页截图」表里没有对应的 D" in out
    assert scenes["ghost"]["items"] == [{"type": "h", "text": "“原话”", "at": 0, "quote": True}] and "doc" not in scenes["ghost"]


def test_plain_cells_unchanged(built):
    scenes, out = built
    assert scenes["hook"] == {"id": "hook", "name": "开场", "photo": "S01", "move": "in", "box": "TL", "grad": "left", "ambience": "街道夜晚",
                              "items": [{"type": "h", "text": "门口排了十几个人", "at": 0}, {"type": "h", "text": "老板：再叫一个人", "at": 0, "delay": 90, "quote": True}]}
    # 没有「」的一格整格当一条字；[[青]] 是颜色标记，不是展示形式
    assert scenes["chart"] == {"id": "chart", "name": "柱状图", "photo": "S02", "move": "in", "items": [{"type": "h", "text": "柱状图（代码）[[青]]", "at": 0}]}
    assert "场景 hook" not in out and "场景 chart" not in out


def test_dash_note_cell_means_no_text(built):
    """v2：讲述性的要点不上字，叠字格写「—」加一句说明；不能变成一条叫「—（讲述性，不上字）」的字"""
    scenes, _ = built
    assert scenes["story"]["items"] == []
