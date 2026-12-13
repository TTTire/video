"""发布包：清单里各种写法都要解析对，超限要拦住，定时不能落到抖音不让选的时间，缺文件不能崩。
在工作区根目录跑：python -m pytest 工具/publish/tests -q
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import publish_pack as pp  # noqa: E402

ROOT = HERE.parents[2]

SAMPLE = """# 9/100｜一个样例标题 — 发布清单

<!-- SERIES 100 个经济学原理 -->

## 推荐标题

1. **9/100｜一个样例标题** - 主推：理由一。
2. **9/100｜第二个标题** - 备选：理由二。
3. 第三个标题 - 备选：没加粗也认。

> 发布时标题照上面写。

## 封面图片 Prompt

封面标题：
`一个样例 标题`

```text
## 代码块里的井号行不是标题
```

## 标签

经济学, 样例，测试、像素呼吸

## 发布文案

B 站：

> 第一段。
>
> 第二段。

抖音：

> 第一行。
> 第二行：结论。#经济学 #样例 #测试

## 发布时间

- 首选：12-17（周四）12:00，B 站 + 抖音同步
- 次选：12-18（周五）12:00
- 保底：2026-12-19 20:30
- 提醒：顺延的话往后挪一周。

## 事实核对

1. **事实核对里的编号行** - 不能被当成标题。
"""

NOW = datetime(2026, 12, 13, 10, 0)


def write_checklist(folder: Path, text: str = SAMPLE, name: str = "样例") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-发布清单.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_every_publish_field(tmp_path):
    pack = pp.build_pack(write_checklist(tmp_path), now=NOW)
    assert pack["errors"] == []
    assert [c["text"] for c in pack["title"]["candidates"]] == ["9/100｜一个样例标题", "9/100｜第二个标题", "第三个标题"]
    assert pack["title"]["candidates"][0]["note"] == "主推：理由一。"
    assert pack["title"] | {"candidates": None} == {
        "text": "9/100｜一个样例标题", "index": 1, "length": 12, "han_count": 6, "candidates": None}
    assert pack["cover_title"] == "一个样例 标题"
    assert pack["tags"] == ["经济学", "样例", "测试", "像素呼吸"]
    assert pack["bilibili"]["text"] == "第一段。\n\n第二段。"
    assert pack["douyin"] == {
        "text": "第一行。\n第二行：结论。#经济学 #样例 #测试", "body": "第一行。\n第二行：结论。",
        "topics": ["经济学", "样例", "测试"], "topics_on_own_line": False, "length": 24, "body_length": 12}
    options = pack["schedule"]["options"]
    assert [(o["label"], o["datetime"], o["weekday"], o["schedule_ok"]) for o in options] == [
        ("首选", "2026-12-17 12:00", "周四", True),
        ("次选", "2026-12-18 12:00", "周五", True),
        ("保底", "2026-12-19 20:30", "周六", True)]
    assert pack["schedule"]["notes"] == ["提醒：顺延的话往后挪一周。"]

    second = pp.build_pack(write_checklist(tmp_path), title_index=2, now=NOW)
    assert second["title"]["text"] == "9/100｜第二个标题"
    assert "超出范围" in pp.build_pack(write_checklist(tmp_path), title_index=4, now=NOW)["errors"][0]


def test_topics_on_their_own_line():
    body, topics, own_line = pp.split_topics("第一句。\n第二句？\n#AI音乐 #YouTube #公地悲剧")
    assert (body, topics, own_line) == ("第一句。\n第二句？", ["AI音乐", "YouTube", "公地悲剧"], True)


def test_title_limits(tmp_path):
    long_title = "这" * 31
    pack = pp.build_pack(write_checklist(tmp_path, SAMPLE.replace("9/100｜一个样例标题**", f"{long_title}**")), now=NOW)
    assert any("超过抖音上限 30 字" in e for e in pack["errors"])
    errors, warnings = pp.check_title("14/100｜一二三四五六七八九十一二三四")   # 21 字，14 个汉字
    assert errors == [] and "13" in warnings[0]


def test_douyin_copy_limits():
    errors, _ = pp.check_douyin("字" * 1001, ["a", "b", "c"])
    assert "超过上限 1000 字" in errors[0]
    assert pp.check_douyin("字" * 1000, ["a", "b", "c"]) == ([], [])
    for topics in (["a", "b"], list("abcdef")):
        errors, warnings = pp.check_douyin("正文", topics)
        assert errors == [] and "建议 3–5 个" in warnings[0]


def test_schedule_year_and_lead_time():
    now = datetime(2026, 12, 31, 10, 0)
    section = "\n".join([
        "- 首选：01-02（周六）12:00",     # 跨年：落到 2027 年
        "- 次选：12-31（周四）11:00",     # 不到 2 小时
        "- 保底：12-30（周三）12:00",     # 已经过了
    ])
    first, second, third = pp.parse_schedule(section, now)["options"]
    assert (first["datetime"], first["schedule_ok"], first["reason"]) == ("2027-01-02 12:00", True, None)
    assert (second["datetime"], second["schedule_ok"]) == ("2026-12-31 11:00", False) and "2 小时" in second["reason"]
    assert (third["datetime"], third["schedule_ok"]) == ("2026-12-30 12:00", False) and "已经过了" in third["reason"]

    far, = pp.parse_schedule("- 首选：01-20（周三）12:00", now)["options"]
    assert (far["datetime"], far["schedule_ok"]) == ("2027-01-20 12:00", False) and "14 天" in far["reason"]
    wrong_day, = pp.parse_schedule("- 首选：01-02（周一）12:00", now)["options"]
    assert "对不上" in wrong_day["warning"]
    no_time, = pp.parse_schedule("- 首选：下周四中午", now)["options"]
    assert (no_time["datetime"], no_time["schedule_ok"]) == (None, False)


def test_missing_media_degrades(tmp_path):
    checklist = write_checklist(tmp_path)
    media, warnings = pp.discover_media(checklist)
    assert media == {"video": None, "video_fallback": None, "cover": None}
    assert "样例-成片-BGM.mp4" in warnings[0] and "样例-封面.png" in warnings[1]

    (tmp_path / "样例-成片-4K字幕版.mp4").write_bytes(b"")
    media, warnings = pp.discover_media(checklist)
    assert media["video"] is None and media["video_fallback"].endswith("样例-成片-4K字幕版.mp4")
    assert "没有 BGM" in warnings[0]

    (tmp_path / "样例-成片-BGM.mp4").write_bytes(b"")
    (tmp_path / "样例-封面.jpg").write_bytes(b"")
    media, warnings = pp.discover_media(checklist)
    assert media["video"].endswith("样例-成片-BGM.mp4") and media["video_fallback"] is None
    assert media["cover"].endswith("样例-封面.jpg") and warnings == []


def test_cli_writes_clean_utf8_json(tmp_path, capsys):
    checklist = write_checklist(tmp_path / "选题")
    assert pp.main([str(checklist)]) == 0
    raw = (tmp_path / "选题" / "发布回执" / "publish.json").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and "一个样例标题".encode() in raw   # 无 BOM，中文不转义
    assert json.loads(raw)["douyin"]["topics"] == ["经济学", "样例", "测试"]
    assert "下一步（只填不发）" in capsys.readouterr().out


# 真实发布清单：写法各不相同（话题跟在末句后面 / 单独一行、带「提醒」、AI 栏目没有系列号）
REAL = ["12-100-一价定律-黄牛为什么不炒茅台了", "13-100-恩格尔定律-花的钱有多少吃进了肚子",
        "14-100-收入效应-油价一涨先省的是饭钱", "AI时事08-AI做的歌为什么不给分钱了"]


def real_checklist(folder: str) -> Path:
    for parent in ("进行中", "已完成"):   # 发布后整个文件夹会从 进行中/ 挪到 已完成/
        found = sorted((ROOT / parent / folder).glob("*-发布清单.md"))
        if found:
            return found[0]
    pytest.fail(f"进行中/ 和 已完成/ 里都没有 {folder} 的发布清单")


@pytest.mark.parametrize("folder", REAL)
def test_real_checklists(folder):
    pack = pp.build_pack(real_checklist(folder), now=datetime(2026, 12, 1, 9, 0))
    assert pack["errors"] == []
    title = pack["title"]
    assert title["text"] and title["length"] <= pp.TITLE_MAX and title["han_count"] <= pp.TITLE_HAN_MAX
    assert len(title["candidates"]) == 3
    assert pack["tags"]
    douyin = pack["douyin"]
    assert douyin["body"] and "#" not in douyin["body"]
    assert pp.TOPIC_MIN <= len(douyin["topics"]) <= pp.TOPIC_MAX
    assert douyin["length"] <= pp.DOUYIN_TEXT_MAX
    assert pack["bilibili"]["text"] and douyin["body"].split("\n")[0] not in pack["bilibili"]["text"]
    options = pack["schedule"]["options"]
    assert [o["label"] for o in options] == ["首选", "次选", "保底"]
    first = datetime.strptime(options[0]["datetime"], pp.TIME_FORMAT)
    for option in options:
        assert "warning" not in option   # 写的星期几和推出来的日期对得上
        when = datetime.strptime(option["datetime"], pp.TIME_FORMAT)
        assert pp.check_schedule(when, first - timedelta(days=1)) == (True, None)
