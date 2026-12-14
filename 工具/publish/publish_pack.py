#!/usr/bin/env python3
"""从发布清单抽出发布要用的字段，写成 publish.json（抖音发布自动化·阶段 0）。

用法（工作区根目录）：
    python 工具/publish/publish_pack.py "<发布清单.md>" [--out <publish.json>] [--title-index 1] [--clip douyin|bilibili]

默认写到 <选题文件夹>/发布回执/publish.json（不进 git）。各板块怎么解析、上限、媒体文件名约定见同目录 README.md。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

TITLE_MAX = 30                 # 抖音作品标题上限
TITLE_HAN_MAX = 13             # AGENTS.md「标题长度」；和 validate_package.rb 一样只数汉字
DOUYIN_TEXT_MAX = 1000         # 抖音作品简介上限，正文连同 #话题
TOPIC_MIN, TOPIC_MAX = 3, 5
SCHEDULE_MIN_LEAD = timedelta(hours=2)   # 抖音定时发布只能选 2 小时以后、14 天以内
SCHEDULE_MAX_LEAD = timedelta(days=14)
SCHEDULE_LABELS = ("首选", "次选", "保底")
TIME_FORMAT = "%Y-%m-%d %H:%M"
WEEKDAYS = "一二三四五六日"
CHECKLIST_SUFFIX = "-发布清单"
SERIES_PREFIX = re.compile(r"^\d+\s*/\s*100\s*[｜|：:\-\s]*")
PRINCIPLE_FOLDER = re.compile(r"^\d+-100-([^-]+)(?:-|$)")
RISK_CLEAR = re.compile(r"^无(?:$|[。，,（(：:\s])")

HAN = re.compile(r"[\u2e80-\u2fdf\u3005\u3007\u3021-\u3029\u3038-\u303b\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003134f]")
FENCE = re.compile(r"^\s*(```|~~~)")
H2 = re.compile(r"^##\s+(.+?)\s*$")
NUMBERED = re.compile(r"^\s*\d+\s*[.、)）]\s*(.+)$")
BOLD = re.compile(r"\*\*(.+?)\*\*")
# 「抖音：」「B 站：」这样单独一行的平台名，冒号后面也可以直接接正文
PLATFORM_LINE = re.compile(r"^\s*(?:\*\*)?\s*([^>：:*\s][^：:*]{0,11}?)\s*(?:\*\*)?\s*[：:]\s*(?:\*\*)?\s*(.*)$")
PLATFORMS = {"抖音": "douyin", "b站": "bilibili", "哔哩哔哩": "bilibili", "bilibili": "bilibili",
             "视频号": "channels", "小红书": "xiaohongshu", "快手": "kuaishou"}
TOPICS_AT_END = re.compile(r"(?:#[^\s#]+\s*)+$")
TOPIC = re.compile(r"#([^\s#]+)")
SCHEDULE_ITEM = re.compile(r"^\s*[-*+]\s*(?:\*\*)?([^：:*\s]{1,8})(?:\*\*)?\s*[：:]\s*(.+)$")
WHEN = re.compile(
    r"(?:(?P<y>\d{4})\s*[-/.年]\s*)?(?P<m>\d{1,2})\s*[-/.月]\s*(?P<d>\d{1,2})\s*日?"
    r"\s*(?:[（(]?\s*(?:周|星期|礼拜)(?P<w>[一二三四五六日天])\s*[）)]?)?"
    r"\s*(?P<H>\d{1,2})\s*[:：]\s*(?P<M>\d{2})")


def han_count(text: str) -> int:
    return len(HAN.findall(text))


def split_sections(text: str) -> dict[str, str]:
    """按 `## ` 二级标题切块；代码块里的井号行不算标题。"""
    sections: dict[str, str] = {}
    name, buf, fenced = None, [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        heading = None if fenced else H2.match(line)
        if heading:
            if name is not None:
                sections[name] = "\n".join(buf)
            name, buf = heading.group(1), []
        elif name is not None:
            buf.append(line)
    if name is not None:
        sections[name] = "\n".join(buf)
    return sections


def find_section(sections: dict[str, str], name: str) -> str | None:
    want = re.sub(r"\s+", "", name)
    return next((body for key, body in sections.items() if re.sub(r"\s+", "", key).startswith(want)), None)


def clean_title(text: str) -> str:
    text = text.replace("**", "").replace("__", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip().strip("「」『』“”\"' ")


def parse_titles(section: str) -> list[dict]:
    """`1. **标题** - 理由`：取加粗的那段；没加粗就取破折号前面。"""
    titles = []
    for line in section.split("\n"):
        numbered = NUMBERED.match(line)
        if not numbered:
            continue
        rest = numbered.group(1).strip()
        bold = BOLD.search(rest)
        if bold:
            title, note = bold.group(1), rest[bold.end():]
        else:
            parts = re.split(r"\s+[-–—]+\s+", rest, maxsplit=1)
            title, note = parts[0], parts[1] if len(parts) > 1 else ""
        title = clean_title(title)
        if title:
            titles.append({"text": title, "note": note.strip().lstrip("-–—:： ").strip()})
    return titles


def parse_cover_title(section: str) -> str | None:
    lines = section.split("\n")
    for i, line in enumerate(lines):
        found = re.match(r"^\s*封面标题\s*[：:]\s*(.*)$", line)
        if not found:
            continue
        title = found.group(1).strip() or next((s.strip() for s in lines[i + 1:] if s.strip()), "")
        if re.match(r"^(备选标题|一句视觉方案|Image2)", title):
            return None
        return clean_title(title) or None
    return None


def parse_tags(section: str) -> list[str]:
    tags: list[str] = []
    for line in section.split("\n"):
        line = re.sub(r"^\s*[-*+]\s+", "", line).strip()
        if not line or line.startswith((">", "<!--")):
            continue
        for tag in re.split(r"[,，、;；]", line):
            tag = tag.strip().lstrip("#").strip()
            if tag and tag not in tags:
                tags.append(tag)
    return tags


def _platform(label: str) -> str | None:
    return PLATFORMS.get(re.sub(r"\s+", "", label).lower())


def _tidy(lines: list[str]) -> str:
    """去掉首尾空行；段落之间只留一个空行。"""
    out: list[str] = []
    for line in lines:
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def parse_copy(section: str) -> dict[str, str]:
    """「## 发布文案」里按平台名切块，去掉引用符号 `>`，返回 {平台: 文案}。"""
    blocks: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in section.split("\n"):
        stripped = line.strip()
        if not stripped.startswith(">"):
            marker = PLATFORM_LINE.match(line)
            key = _platform(marker.group(1)) if marker else None
            if key:
                current = blocks.setdefault(key, [])
                if marker.group(2).strip():
                    current.append(marker.group(2).strip())
                continue
        if current is None:
            continue
        if stripped.startswith(">"):
            stripped = stripped[1:]
            stripped = stripped[1:] if stripped.startswith(" ") else stripped
        current.append(stripped.rstrip())
    return {key: _tidy(lines) for key, lines in blocks.items()}


def split_topics(text: str) -> tuple[str, list[str], bool]:
    """抖音文案末尾的 `#话题` 拆出来：返回（正文, 话题, 话题是不是单独一行）。"""
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return "", [], False
    last = lines[-1].rstrip()
    tail = TOPICS_AT_END.search(last)
    if not tail:
        return "\n".join(lines), [], False
    topics = [t.rstrip("，。,.!！?？;；、") for t in TOPIC.findall(tail.group(0))]
    head = last[:tail.start()].rstrip()
    body = lines[:-1] + ([head] if head else [])
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body), [t for t in topics if t], not head


def check_title(title: str | None) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    if not title:
        return ["没有标题"], warnings
    if len(title) > TITLE_MAX:
        errors.append(f"标题 {len(title)} 字，超过抖音上限 {TITLE_MAX} 字：{title}")
    if han_count(title) > TITLE_HAN_MAX:
        warnings.append(f"标题有 {han_count(title)} 个汉字，超过 AGENTS.md 建议的 {TITLE_HAN_MAX} 个：{title}")
    return errors, warnings


def check_douyin(text: str, topics: list[str]) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    if not text.strip():
        errors.append("抖音文案是空的")
    elif len(text) > DOUYIN_TEXT_MAX:
        errors.append(f"抖音文案 {len(text)} 字（正文连同话题），超过上限 {DOUYIN_TEXT_MAX} 字")
    if not TOPIC_MIN <= len(topics) <= TOPIC_MAX:
        warnings.append(f"抖音话题 {len(topics)} 个，建议 {TOPIC_MIN}–{TOPIC_MAX} 个")
    return errors, warnings


def normalize_title_key(text: str | None) -> str:
    cleaned = SERIES_PREFIX.sub("", text or "")
    return "".join(
        ch for ch in cleaned
        if not ch.isspace() and unicodedata.category(ch)[0] not in ("P", "S")
    ).lower()


def check_cover_title(cover_title: str | None, title: str | None) -> list[str]:
    if not cover_title or not title:
        return []
    norm_cover = normalize_title_key(cover_title)
    norm_title = normalize_title_key(title)
    if norm_cover and norm_title and (
        norm_cover == norm_title or norm_cover in norm_title or norm_title in norm_cover
    ):
        return [f"封面字「{cover_title}」和主标题「{title}」重复或互为截短：封面请改成数字对比或判断句"]
    return []


def extract_principle_name(folder_name: str) -> str | None:
    match = PRINCIPLE_FOLDER.match(folder_name or "")
    return match.group(1).strip() if match else None


def check_topics_and_tags(topics: list[str], tags: list[str], folder_name: str) -> list[str]:
    warnings: list[str] = []
    principle = extract_principle_name(folder_name)
    concept_words = {"100个经济学原理", "经济学"}
    if principle:
        concept_words.add(principle)
    concept_hits = [t for t in topics if re.sub(r"\s+", "", t) in concept_words]
    if len(concept_hits) > 1:
        warnings.append(
            f"抖音话题里概念词过多（{len(concept_hits)} 个：{'、'.join('#' + t for t in concept_hits)}）：建议保留 ≤ 1 个，其余换大众搜索词"
        )
    norm_tags = {re.sub(r"\s+", "", t).lower() for t in tags}
    if "ai" in norm_tags and "人工智能" in norm_tags:
        warnings.append("B 站标签同时包含「AI」和「人工智能」：近义重复，建议二选一")
    return warnings


def parse_risk(section: str | None) -> str | None:
    if not section:
        return None
    text = _tidy([line.rstrip() for line in section.split("\n")]).strip()
    return text or None


def risk_is_clear(risk: str | None) -> bool:
    return bool(risk) and bool(RISK_CLEAR.match(risk.strip()))


def check_schedule(when: datetime, now: datetime) -> tuple[bool, str | None]:
    lead = when - now
    if lead < timedelta(0):
        return False, f"已经过了（现在是 {now:{TIME_FORMAT}}）"
    if lead < SCHEDULE_MIN_LEAD:
        return False, "离现在不到 2 小时（抖音定时要 2 小时以后）"
    if lead > SCHEDULE_MAX_LEAD:
        return False, "离现在超过 14 天（抖音定时最多 14 天以内）"
    return True, None


def parse_when(text: str, now: datetime) -> tuple[datetime | None, str | None]:
    """「12-17（周四）12:00」→ datetime。没写年份时按写的星期几从去年、今年、明年里挑，挑不出来就取离现在最近的。
    返回（时间, 问题）；问题是解析不了的原因，或者星期几对不上。"""
    found = WHEN.search(text)
    if not found:
        return None, "没找到「月-日 时:分」"
    month, day, hour, minute = (int(found.group(k)) for k in ("m", "d", "H", "M"))
    years = [int(found.group("y"))] if found.group("y") else [now.year - 1, now.year, now.year + 1]
    candidates = []
    for year in years:
        try:
            candidates.append(datetime(year, month, day, hour, minute))
        except ValueError:
            pass
    if not candidates:
        return None, f"日期不对：{found.group(0)}"
    weekday = "日" if found.group("w") == "天" else found.group("w")
    matching = [c for c in candidates if WEEKDAYS[c.weekday()] == weekday] if weekday else candidates
    when = min(matching or candidates, key=lambda c: abs(c - now))
    if weekday and not matching:
        return when, f"写的周{weekday}和日期对不上：{when:%Y-%m-%d} 是周{WEEKDAYS[when.weekday()]}"
    return when, None


def parse_schedule(section: str, now: datetime) -> dict:
    options, notes = [], []
    for line in section.split("\n"):
        item = SCHEDULE_ITEM.match(line)
        if not item:
            continue
        label, rest = item.group(1), item.group(2).strip()
        if label not in SCHEDULE_LABELS:
            notes.append(f"{label}：{rest}")
            continue
        when, problem = parse_when(rest, now)
        option = {"label": label, "raw": rest,
                  "datetime": when.strftime(TIME_FORMAT) if when else None,
                  "weekday": f"周{WEEKDAYS[when.weekday()]}" if when else None}
        option["schedule_ok"], option["reason"] = check_schedule(when, now) if when else (False, problem)
        if when and problem:
            option["warning"] = problem
        options.append(option)
    return {"options": options, "notes": notes}


def topic_name(checklist: Path) -> str:
    stem = checklist.stem
    return stem[:-len(CHECKLIST_SUFFIX)] if stem.endswith(CHECKLIST_SUFFIX) else stem


def expected_video(checklist: Path) -> Path:
    return checklist.parent / f"{topic_name(checklist)}-成片-BGM.mp4"


def discover_media(checklist: Path) -> tuple[dict, list[str]]:
    """选题文件夹里按约定名找成片和封面；找不到记 null 并提醒，不报错。"""
    folder, name = checklist.parent, topic_name(checklist)
    bgm, subtitled = expected_video(checklist), folder / f"{name}-成片-4K字幕版.mp4"
    cover = next((p for p in (folder / f"{name}-封面{ext}" for ext in (".png", ".jpg", ".jpeg")) if p.is_file()), None)
    media = {"video": str(bgm) if bgm.is_file() else None,
             "video_fallback": str(subtitled) if not bgm.is_file() and subtitled.is_file() else None,
             "cover": str(cover) if cover else None}
    warnings = []
    if media["video_fallback"]:
        warnings.append(f"没找到 {bgm.name}，只有 {subtitled.name}（没有 BGM）：剪映加完 BGM 按前一个名字导出；确定就发 4K 字幕版，fill 时 --video 指它")
    elif not media["video"]:
        warnings.append(f"没找到成片 {bgm.name}：剪映加完 BGM 导出到选题文件夹，按这个名字存")
    if not cover:
        warnings.append(f"没找到封面 {name}-封面.png（.jpg / .jpeg 也认）：没有就不换封面，用抖音默认帧")
    return media, warnings


def build_pack(checklist: Path, *, title_index: int = 1, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    checklist = Path(checklist).resolve()
    sections = split_sections(checklist.read_text(encoding="utf-8-sig").replace("\r\n", "\n"))
    errors: list[str] = []
    warnings: list[str] = []

    titles = parse_titles(find_section(sections, "推荐标题") or "")
    title = None
    if not titles:
        errors.append("「## 推荐标题」里没找到编号标题（1. **标题** - 理由）")
    elif not 1 <= title_index <= len(titles):
        errors.append(f"--title-index {title_index} 超出范围：推荐标题只有 {len(titles)} 个")
    else:
        title = titles[title_index - 1]["text"]
        problems, notes = check_title(title)
        errors += problems
        warnings += notes

    copy = parse_copy(find_section(sections, "发布文案") or "")
    douyin = None
    if copy.get("douyin"):
        text = copy["douyin"]
        body, topics, own_line = split_topics(text)
        douyin = {"text": text, "body": body, "topics": topics, "topics_on_own_line": own_line,
                  "length": len(text), "body_length": len(body)}
        problems, notes = check_douyin(text, topics)
        errors += problems
        warnings += notes
    else:
        errors.append("「## 发布文案」里没找到「抖音：」那一段")
    bilibili = {"text": copy["bilibili"], "length": len(copy["bilibili"])} if copy.get("bilibili") else None
    if bilibili is None:
        warnings.append("「## 发布文案」里没找到「B 站：」那一段")

    cover_title = parse_cover_title(find_section(sections, "封面图片") or "")
    warnings += check_cover_title(cover_title, title)

    tags = parse_tags(find_section(sections, "标签") or "")
    if not tags:
        warnings.append("「## 标签」是空的")
    warnings += check_topics_and_tags(douyin["topics"] if douyin else [], tags, checklist.parent.name)

    schedule = parse_schedule(find_section(sections, "发布时间") or "", now)
    if not any(o["label"] == "首选" for o in schedule["options"]):
        warnings.append("「## 发布时间」里没找到「首选：」：fill 时用 --schedule 指定，或 --no-schedule")
    for option in schedule["options"]:
        if option.get("warning"):
            warnings.append(f"发布时间{option['label']}：{option['warning']}")
        if not option["schedule_ok"]:
            warnings.append(f"发布时间{option['label']} {option['datetime'] or option['raw']} 不能定时：{option['reason']}")

    media, notes = discover_media(checklist)
    warnings += notes

    risk = parse_risk(find_section(sections, "发布风险"))

    return {
        "schema": 1,
        "generated_at": now.isoformat(timespec="seconds"),
        "source": {"checklist": str(checklist), "folder": str(checklist.parent), "topic": topic_name(checklist)},
        "title": {"text": title, "index": title_index,
                  "length": len(title) if title else 0, "han_count": han_count(title) if title else 0,
                  "candidates": titles},
        "cover_title": cover_title,
        "tags": tags,
        "douyin": douyin,
        "bilibili": bilibili,
        "schedule": schedule,
        "media": media,
        "risk": risk,
        "warnings": warnings,
        "errors": errors,
    }


def clip_text(pack: dict, platform: str) -> str | None:
    block = pack.get(platform)
    if not pack["title"]["text"] or not block:
        return None
    return f"{pack['title']['text']}\n\n{block['text']}"


def _windows_clipboard(text: str) -> None:
    """Win32 API 写 CF_UNICODETEXT。clip.exe 会把 UTF-16 的 BOM 当成一个字留在开头；tkinter 写的内容进程一退就没了。"""
    import ctypes
    from ctypes import wintypes as w
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
    user32.CreateWindowExW.restype = w.HWND
    user32.DestroyWindow.argtypes = (w.HWND,)
    user32.OpenClipboard.argtypes = (w.HWND,)
    user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = (w.UINT, w.HANDLE), w.HANDLE
    kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = (w.UINT, ctypes.c_size_t), w.HGLOBAL
    kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = (w.HGLOBAL,), w.LPVOID
    kernel32.GlobalUnlock.argtypes = (w.HGLOBAL,)
    kernel32.GlobalFree.argtypes = (w.HGLOBAL,)

    data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    memory = kernel32.GlobalAlloc(0x0002, len(data))   # GMEM_MOVEABLE
    if not memory:
        raise ctypes.WinError(ctypes.get_last_error())
    ctypes.memmove(kernel32.GlobalLock(memory), data, len(data))
    kernel32.GlobalUnlock(memory)
    owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)   # 剪贴板要有个主人窗口
    try:
        for _ in range(20):   # 别的程序正占着剪贴板就等一会儿
            if user32.OpenClipboard(owner):
                break
            time.sleep(0.05)
        else:
            raise OSError("剪贴板被别的程序占着，过一会儿再试")
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(13, memory):   # CF_UNICODETEXT；成功以后这块内存归系统
                raise ctypes.WinError(ctypes.get_last_error())
            memory = None
        finally:
            user32.CloseClipboard()
    finally:
        user32.DestroyWindow(owner)
        if memory:
            kernel32.GlobalFree(memory)


def copy_to_clipboard(text: str) -> None:
    if sys.platform == "win32":
        _windows_clipboard(text)
    elif sys.platform == "darwin":
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
    else:
        raise OSError("--clip 只支持 Windows 和 macOS")


def shown(path: str | Path) -> str:
    """工作目录下的路径写成相对路径，命令好抄。"""
    path = Path(path)
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def print_summary(pack: dict, out: Path) -> None:
    print(f"发布包：{shown(out)}")
    title = pack["title"]
    if title["text"]:
        print(f"标题（第 {title['index']} 个，{title['length']} 字 / 上限 {TITLE_MAX}，"
              f"汉字 {title['han_count']} 个 / 建议 ≤ {TITLE_HAN_MAX}）：{title['text']}")
    if pack["cover_title"]:
        print(f"封面标题：{pack['cover_title']}")
    print(f"标签（{len(pack['tags'])} 个）：{'、'.join(pack['tags'])}")
    douyin = pack["douyin"]
    if douyin:
        print(f"抖音文案（{douyin['length']} 字 / 上限 {DOUYIN_TEXT_MAX}，话题 {len(douyin['topics'])} 个 / 建议 {TOPIC_MIN}–{TOPIC_MAX}）：")
        for line in douyin["body"].split("\n"):
            print(f"  {line}")
        print(f"  话题：{' '.join('#' + t for t in douyin['topics'])}")
    if pack["bilibili"]:
        print(f"B 站文案：{pack['bilibili']['length']} 字")
    print("发布时间：")
    for option in pack["schedule"]["options"]:
        state = "可以定时" if option["schedule_ok"] else f"不能定时：{option['reason']}"
        print(f"  {option['label']} {option['datetime'] or '—'} {option['weekday'] or ''}  {state}")
    for note in pack["schedule"]["notes"]:
        print(f"  {note}")
    media = pack["media"]
    print("媒体：")
    print(f"  成片：{shown(media['video']) if media['video'] else '没找到'}")
    if media["video_fallback"]:
        print(f"  4K 字幕版（没有 BGM）：{shown(media['video_fallback'])}")
    print(f"  封面：{shown(media['cover']) if media['cover'] else '没找到'}")
    if pack.get("risk"):
        if risk_is_clear(pack["risk"]):
            print(f"发布风险（录后）：{pack['risk']}")
        else:
            print("发布风险（录后）—— 发前最后核对：")
            for line in pack["risk"].split("\n"):
                print(f"  {line}")
    for warning in pack["warnings"]:
        print(f"提醒：{warning}")
    for error in pack["errors"]:
        print(f"错误：{error}")
    if not pack["errors"]:
        video = media["video"] or expected_video(Path(pack["source"]["checklist"]))
        command = f'python 工具/publish/douyin_fill.py fill --pack "{shown(out)}" --video "{shown(video)}"'
        if media["cover"]:
            command += f' --cover "{shown(media["cover"])}"'
        print(f"下一步（只填不发）：{command}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):   # Windows 中文系统默认 GBK，统一 UTF-8 输出
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="从发布清单抽出发布字段，写成 publish.json")
    parser.add_argument("checklist", help="发布清单 .md")
    parser.add_argument("--out", help="publish.json 写到哪（默认 <选题文件夹>/发布回执/publish.json）")
    parser.add_argument("--title-index", type=int, default=1, help="用第几个推荐标题，从 1 数（默认 1）")
    parser.add_argument("--clip", choices=("douyin", "bilibili"), help="把标题 + 这个平台的文案复制到剪贴板")
    args = parser.parse_args(argv)

    checklist = Path(args.checklist)
    if not checklist.is_file():
        print(f"找不到发布清单：{checklist}", file=sys.stderr)
        return 2
    pack = build_pack(checklist, title_index=args.title_index)
    out = Path(args.out) if args.out else checklist.resolve().parent / "发布回执" / "publish.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print_summary(pack, out)

    if args.clip:
        text = clip_text(pack, args.clip)
        if text is None:
            print(f"没法复制：标题或{'抖音' if args.clip == 'douyin' else 'B 站'}文案是空的", file=sys.stderr)
            return 1
        copy_to_clipboard(text)
        print(f"已复制到剪贴板：标题 + {'抖音' if args.clip == 'douyin' else 'B 站'}文案")
    return 1 if pack["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
