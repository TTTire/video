#!/usr/bin/env python3
"""抖音创作者中心「只填不发」（抖音发布自动化·阶段 A）。

用法（工作区根目录）：
    python 工具/publish/douyin_fill.py doctor [--screenshot <png>] [--keep-open]
    python 工具/publish/douyin_fill.py fill --pack <publish.json> --video <成片.mp4> [--cover <封面图>]
        [--schedule "YYYY-MM-DD HH:MM" | --no-schedule] [--no-ai-declaration] [--receipt-dir <目录>]

fill：上传视频 → 标题 → 正文和 #话题 → 竖封面 → 自主声明「内容由AI生成」→ 定时 → 整页截图 + receipt.json，
然后停在发布按钮前，浏览器一直开着，人核对完自己点发布。

脚本没有点发布的路径：只有 SELECTORS 里标了 clickable 的目标能点，每次点击前选择器和真要点的元素都过
assert_allowed_click；回车、空格、打字之前先看焦点（assert_allowed_keypress）。抖音改版先跑 doctor，
再改 SELECTORS（见同目录 README.md）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, NamedTuple

from playwright.sync_api import Error as PlaywrightError, sync_playwright

from publish_pack import TIME_FORMAT, check_douyin, check_schedule, check_title, risk_is_clear

REPO_ROOT = Path(__file__).resolve().parents[2]
UPLOAD_URL = "https://creator.douyin.com/creator-micro/content/upload"
PUBLISH_PATHS = ("/creator-micro/content/post/video", "/creator-micro/content/publish")
UPLOAD_TIMEOUT_S = 60 * 60     # 4K 成片一两个 G，慢网也够
FORM_TIMEOUT_MS = 120_000      # 发布页的表单要等视频传完才渲染
LOGIN_PROMPT = "请在打开的 Chrome 窗口里用抖音 App 扫码登录，登录成功后按回车继续"
DONE_PROMPT = "已填完，请在浏览器核对后手动点击发布；确认完成后按回车关闭脚本"


class Target(NamedTuple):
    label: str
    selectors: tuple[str, ...]   # 按顺序试，先命中的算；新版写法放前面，旧的留着兜底
    clickable: bool = False      # 只有这些能点；没标的只用来找、读、上传文件


# 选择器参考 2026 年社区实测的发布页 DOM（social-auto-upload、Prism 的记录），文字锚点优先，哈希 class 不用。
SELECTORS: dict[str, Target] = {
    "login_marker": Target("登录页（扫码登录 / 手机号登录）",
                           ('text="扫码登录"', 'text="手机号登录"', 'text="验证码登录"', 'text="二维码失效"')),
    # 上传页 creator-micro/content/upload
    "upload_input": Target("上传视频的文件框", (
        "input.upload-btn-input", "div[class^='container'] input[type='file']",
        'input[type="file"][accept*="video"]', 'input[type="file"]')),
    "upload_button": Target("「上传视频」按钮", ('button:has-text("上传视频")', 'text="上传视频"')),
    # 发布页 content/post/video（老版 content/publish）
    "upload_done": Target("上传完成（出现「重新上传」）", ('[class^="long-card"] div:has-text("重新上传")', 'text="重新上传"')),
    "upload_failed": Target("上传失败提示", ('div.progress-div > div:has-text("上传失败")', 'text="上传失败"')),
    "title_input": Target("作品标题输入框", (
        'input[placeholder*="填写作品标题"]', 'input[placeholder*="作品标题"]', 'input[placeholder*="标题"]')),
    "desc_editor": Target("作品简介编辑框", (
        'div.zone-container[contenteditable="true"]', '.zone-container[contenteditable]',
        'div[contenteditable="true"][data-placeholder*="简介"]'), clickable=True),
    "guide_dismiss": Target("提示浮层的「我知道了」", (
        'button:has-text("我知道了")', 'text="我知道了"', 'text="知道了"', '.shepherd-element button:has-text("跳过")'),
        clickable=True),
    "cover_area": Target("封面区", ('div[class*="coverControl"]', '[class*="cover-"]:has(img)')),
    "cover_entry": Target("「选择封面」入口", (
        'div[class*="coverControl"]:has-text("竖封面")', 'text="选择封面"', 'text="编辑封面"', 'text="设置封面"'),
        clickable=True),
    "cover_modal": Target("封面弹窗", ("div.dy-creator-content-modal", '.semi-modal-content:has-text("设置竖封面")')),
    "cover_vertical_tab": Target("「设置竖封面」", (
        'div.dy-creator-content-modal >> text="设置竖封面"', 'div.dy-creator-content-modal :text("设置竖封面")'),
        clickable=True),
    # 弹窗里有两个上传框：「生成参考图」和「上传封面」，要的是带拖拽说明文字的那个
    "cover_upload_input": Target("封面弹窗里的上传框", (
        "div.dy-creator-content-modal .semi-upload:has(.semi-upload-drag-area-main-text) input.semi-upload-hidden-input",
        "div.dy-creator-content-modal input.semi-upload-hidden-input >> nth=-1")),
    "cover_done": Target("封面弹窗的「完成」", (
        'div.dy-creator-content-modal button:text-is("完成")', 'div.dy-creator-content-modal button:has-text("完成")'),
        clickable=True),
    "cover_confirm": Target("封面的二次确认", (
        '.semi-modal-content button:text-is("确定")', '.semi-modal-content button:text-is("确认")',
        '.semi-modal-content button:has-text("仍然完成")', '.semi-modal-content button:has-text("仍要完成")',
        '.semi-modal-content button:text-is("继续")'), clickable=True),
    "cover_skip_other": Target("「暂不设置」另一张封面", ('button:has-text("暂不设置")',), clickable=True),
    "declaration_value": Target("表单上的「内容由AI生成」", (
        '[class*="selectBox"]:has-text("内容由AI生成")', 'text="内容由AI生成"')),
    "declaration_entry": Target("「请选择自主声明」", (
        'text="请选择自主声明"', 'text="添加自主声明"', 'text="请选择声明类型"'), clickable=True),
    "declaration_dialog": Target("自主声明弹窗", (
        '.semi-modal-content:has-text("对作品内容添加声明")', '.semi-modal-content:has-text("声明类型")',
        '.semi-modal-content:has-text("内容由AI生成")')),
    "declaration_ai_option": Target("「内容由AI生成」选项", (
        '.semi-modal-content label.semi-radio:has-text("内容由AI生成")', '.semi-modal-content >> text="内容由AI生成"'),
        clickable=True),
    "declaration_confirm": Target("声明弹窗的「确定」", (
        '.semi-modal-content button.semi-button-primary:has-text("确定")', '.semi-modal-content button:has-text("确定")'),
        clickable=True),
    "schedule_radio": Target("「定时发布」单选", ("[class^='radio']:has-text('定时发布')", 'label:has-text("定时发布")'),
                             clickable=True),
    "schedule_input": Target("日期和时间输入框", (
        '.semi-input[placeholder="日期和时间"]', 'input[placeholder="日期和时间"]', 'input[placeholder*="日期"]'),
        clickable=True),
    "schedule_confirm": Target("日期面板的「确定」", (
        '.semi-datepicker-footer button:has-text("确定")', '.semi-popover button:has-text("确定")'), clickable=True),
    # 只用来确认表单到位、写进回执；不是 clickable，选择器本身也过不了护栏
    "publish_button": Target("「发布」按钮（只看不点）", ('button:text-is("发布")', 'role=button[name="发布"]')),
}


# ---------- 护栏 ----------

class PublishBlockedError(RuntimeError):
    """护栏拦下了可能触发发布的点击或按键。"""


BLOCKED_WORDS = ("发布", "發布", "发佈", "發佈", "发表", "發表", "提交", "publish", "submit")
# 含「发布」但只是切换发布方式的单选。写在按钮上（比如提交按钮改叫「定时发布」）照样拦
ALLOWED_PHRASES = ("定时发布",)
ACTIVATING_KEYS = frozenset({"enter", "numpadenter", "space"})
_INVISIBLE = re.compile(r"[\s\u200b-\u200f\u2060\ufeff]+")


def _normalize(text: str) -> str:
    return _INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).lower()


def assert_allowed_click(label_or_selector: str, *, is_button: bool = False) -> None:
    """要点的东西（选择器或元素上的字）像发布提交，就抛 PublishBlockedError。"""
    text = _normalize(label_or_selector or "")
    if not (is_button or "button" in text):
        for phrase in ALLOWED_PHRASES:
            text = text.replace(phrase, "")
    hit = next((word for word in BLOCKED_WORDS if word in text), None)
    if hit:
        raise PublishBlockedError(f"拒绝点击「{label_or_selector}」（含「{hit}」）：脚本只填不发，发布按钮留给人点")


def assert_allowed_element(info: dict) -> None:
    """点之前看一眼真要点的元素，连同它所在的按钮，上面写的什么。"""
    is_button = bool(info.get("button"))
    if info.get("editable") and not is_button:
        return   # 输入框里的字是我们填进去的内容，不是按钮名
    for key in ("text", "aria", "title", "value", "button_text"):
        if info.get(key):
            assert_allowed_click(info[key], is_button=is_button)


def _describe(focus: dict) -> str:
    return f"{focus.get('tag', '?')} {(focus.get('text') or focus.get('button_text') or '')[:20]}".strip()


def assert_allowed_keypress(key: str, focus: dict) -> None:
    """回车、空格会按下有焦点的按钮；输入框在 <form> 里时回车会提交表单。"""
    name = key.rsplit("+", 1)[-1].lower()
    name = "space" if name == " " else name
    if name not in ACTIVATING_KEYS:
        return
    if focus.get("button") or not focus.get("editable"):
        raise PublishBlockedError(f"拒绝按 {key}：焦点不在输入框上（{_describe(focus)}），可能按下按钮")
    if name != "space" and focus.get("tag") == "INPUT" and focus.get("in_form"):
        raise PublishBlockedError(f"拒绝按 {key}：这个输入框在表单里，回车会提交表单")


def assert_allowed_typing(focus: dict) -> None:
    if focus.get("button") or not focus.get("editable"):
        raise PublishBlockedError(f"拒绝打字：焦点不在输入框上（{_describe(focus)}），空格可能按下按钮")


# 元素自己和它所在的按钮上写的什么、能不能编辑、是不是灰的、在不在 <form> 里
_INFO_FN = r"""(el) => {
  const tag = el.tagName.toUpperCase();
  const type = (el.getAttribute('type') || '').toLowerCase();
  const notText = ['button', 'submit', 'reset', 'image', 'checkbox', 'radio', 'file', 'hidden', 'range', 'color'];
  const editable = !!el.isContentEditable || tag === 'TEXTAREA' || (tag === 'INPUT' && !notText.includes(type));
  const btn = el.closest('button, [role="button"], input[type="submit"], input[type="button"], input[type="reset"], input[type="image"]');
  const cls = String(el.getAttribute('class') || '');
  return {
    tag, type, editable,
    role: (el.getAttribute('role') || '').toLowerCase(),
    button: !!btn,
    text: editable ? '' : (el.innerText || el.textContent || '').trim().slice(0, 200),
    aria: el.getAttribute('aria-label') || '',
    title: el.getAttribute('title') || '',
    value: tag === 'INPUT' && !editable ? (el.value || '') : '',
    button_text: btn ? ((btn.innerText || btn.textContent || btn.value || '') + ' ' + (btn.getAttribute('aria-label') || '')).trim().slice(0, 200) : '',
    disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true' || /(^|\s)semi-button-disabled(\s|$)/.test(cls),
    in_form: !!(el.form || el.closest('form')),
  };
}"""
ELEMENT_INFO_JS = _INFO_FN
FOCUS_INFO_JS = ("() => { const el = document.activeElement;"
                 " if (!el || el === document.body || el === document.documentElement)"
                 " return {tag: 'BODY', editable: false, button: false, text: '', in_form: false};"
                 f" return ({_INFO_FN})(el); }}")


# ---------- 页面操作：所有点击、按键、打字都从这里走 ----------

class StepError(RuntimeError):
    """这一步没做成；浏览器还开着，由人接手。"""


def _first_line(error: Exception) -> str:
    return str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__


class Driver:
    def __init__(self, page, clock: Callable[[], float] = time.monotonic):
        self.page = page
        self.clock = clock
        self.clicked: list[str] = []

    @property
    def url(self) -> str:
        return self.page.url

    def goto(self, url: str) -> None:
        self.page.goto(url, wait_until="domcontentloaded", timeout=90_000)

    def wait(self, ms: int) -> None:
        self.page.wait_for_timeout(ms)

    def _first(self, key: str, visible: bool):
        for selector in SELECTORS[key].selectors:
            locator = self.page.locator(selector)
            try:
                for i in range(min(locator.count(), 5)):
                    item = locator.nth(i)
                    if not visible or item.is_visible():
                        return item, selector
            except PlaywrightError:
                continue   # 页面正在跳转；选择器写错了 doctor 会报
        return None

    def locate(self, key: str, timeout_ms: int = 0, *, visible: bool = True):
        deadline = self.clock() + timeout_ms / 1000
        while True:
            found = self._first(key, visible)
            if found or self.clock() >= deadline:
                return found
            self.wait(300)

    def present(self, key: str, timeout_ms: int = 0, *, visible: bool = True) -> bool:
        return self.locate(key, timeout_ms, visible=visible) is not None

    def wait_gone(self, key: str, timeout_ms: int) -> bool:
        deadline = self.clock() + timeout_ms / 1000
        while self._first(key, True):
            if self.clock() >= deadline:
                return False
            self.wait(300)
        return True

    def _need(self, key: str, timeout_ms: int, *, visible: bool = True):
        found = self.locate(key, timeout_ms, visible=visible)
        if not found:
            target = SELECTORS[key]
            raise StepError(f"页面上没找到{target.label}（试过 {' | '.join(target.selectors)}）")
        return found

    def enabled(self, key: str) -> bool:
        found = self.locate(key)
        return bool(found) and not found[0].evaluate(ELEMENT_INFO_JS)["disabled"]

    def wait_enabled(self, key: str, timeout_ms: int) -> bool:
        deadline = self.clock() + timeout_ms / 1000
        while not self.enabled(key):
            if self.clock() >= deadline:
                return False
            self.wait(500)
        return True

    def click(self, key: str, timeout_ms: int = 8000) -> None:
        target = SELECTORS[key]
        if not target.clickable:
            raise PublishBlockedError(f"{target.label}不在可点击清单里，脚本不点")
        locator, selector = self._need(key, timeout_ms)
        assert_allowed_click(selector)
        handle = locator.element_handle(timeout=timeout_ms)   # 钉住这个元素：看的和点的是同一个
        assert_allowed_element(handle.evaluate(ELEMENT_INFO_JS))
        handle.click(timeout=timeout_ms)
        self.clicked.append(target.label)

    def hover(self, key: str) -> None:
        self._need(key, 0)[0].hover(timeout=5000)

    def fill(self, key: str, text: str, timeout_ms: int = FORM_TIMEOUT_MS) -> None:
        self._need(key, timeout_ms)[0].fill(text, timeout=10_000)

    def set_files(self, key: str, path: Path, timeout_ms: int = 30_000) -> None:
        self._need(key, timeout_ms, visible=False)[0].set_input_files(str(path), timeout=timeout_ms)

    def value(self, key: str) -> str:
        return self._need(key, 0)[0].input_value(timeout=5000)

    def text(self, key: str) -> str:
        return self._need(key, 0)[0].inner_text(timeout=5000)

    def type_text(self, text: str, delay_ms: int = 0) -> None:
        if "\n" in text:
            raise ValueError("换行用 press('Enter')，好让护栏先看焦点")
        assert_allowed_typing(self.page.evaluate(FOCUS_INFO_JS))
        self.page.keyboard.type(text, delay=delay_ms)

    def press(self, key: str) -> None:
        assert_allowed_keypress(key, self.page.evaluate(FOCUS_INFO_JS))
        self.page.keyboard.press(key)

    def screenshot(self, path: Path) -> None:
        self.page.screenshot(path=str(path), full_page=True)


# ---------- 各步 ----------

def logged_in(d: Driver) -> bool:
    return "/creator-micro/" in d.url and not d.present("login_marker")


def settle(d: Driver, timeout_ms: int = 15_000) -> None:
    """刚打开会跳转：等到出现上传框（已登录）或登录页（没登录）。"""
    deadline = d.clock() + timeout_ms / 1000
    while d.clock() < deadline:
        if d.present("login_marker") or d.present("upload_input", visible=False):
            return
        d.wait(500)


def ensure_login(d: Driver, wait_enter: Callable[[str], bool], attempts: int = 5) -> bool:
    """没登录就停下来等人扫码；滑块、验证码都由人在浏览器里处理。"""
    for _ in range(attempts):
        settle(d)
        if logged_in(d):
            return True
        if not wait_enter(LOGIN_PROMPT):
            return False
        d.goto(UPLOAD_URL)
    settle(d)
    return logged_in(d)


def dismiss_overlays(d: Driver) -> None:
    d.press("Escape")
    for _ in range(3):
        if not d.present("guide_dismiss"):
            return
        d.click("guide_dismiss")
        d.wait(500)


def upload_video(d: Driver, video: Path, log: Callable[[str], None], timeout_s: int = UPLOAD_TIMEOUT_S) -> str:
    d.set_files("upload_input", video)
    start = last = d.clock()
    while True:
        if d.present("upload_failed"):
            raise StepError("抖音提示上传失败：在浏览器里点「重新上传」，或者重跑 fill")
        if any(path in d.url for path in PUBLISH_PATHS) and d.present("upload_done"):
            return f"上传完成，用了 {int(d.clock() - start)} 秒"
        if d.clock() - start > timeout_s:
            raise StepError(f"等了 {timeout_s // 60} 分钟还没传完")
        if d.clock() - last >= 15:
            log(f"  上传中……已经等了 {int(d.clock() - start)} 秒")
            last = d.clock()
        d.wait(1000)


def fill_title(d: Driver, title: str) -> str:
    dismiss_overlays(d)
    d.fill("title_input", title)
    got = d.value("title_input")
    if got != title:
        raise StepError(f"标题框里是「{got}」，要填的是「{title}」")
    return title


def fill_description(d: Driver, body: str, topics: list[str], topics_on_own_line: bool) -> str:
    d.click("desc_editor", timeout_ms=FORM_TIMEOUT_MS)
    d.press("Control+A")
    d.press("Delete")
    lines = body.split("\n") if body else []
    for i, line in enumerate(lines):
        if i:
            d.press("Enter")
        if line:
            d.type_text(line)
            if "#" in line or "@" in line:
                d.press("Escape")   # 收起联想，别让下一个回车选中候选
    if topics:
        if topics_on_own_line and lines:
            d.press("Enter")
        for topic in topics:
            d.type_text(f"#{topic}", delay_ms=60)
            d.wait(500)            # 等话题联想出来
            d.press("Space")       # 空格确认成话题；不按回车，回车会选中联想里的第一条
            d.wait(300)
        d.press("Escape")          # 收起联想，别挡后面的点击
    flat = re.sub(r"\s+", "", d.text("desc_editor"))
    if re.sub(r"\s+", "", body)[:30] not in flat:
        raise StepError("正文没完整写进简介框")
    missing = [f"#{t}" for t in topics if f"#{t}" not in flat]
    if missing:
        raise StepError(f"这几个话题没写进去：{' '.join(missing)}")
    return f"正文 {len(body)} 字，话题 {' '.join('#' + t for t in topics)}"


def set_cover(d: Driver, cover: Path) -> str:
    dismiss_overlays(d)
    if d.present("cover_area"):
        d.hover("cover_area")   # 有的版本要悬停才露出「选择封面」
    for _ in range(3):
        d.click("cover_entry")
        if d.present("cover_modal", 5000):
            break
    else:
        raise StepError("点了「选择封面」，封面弹窗没出来")
    if d.present("cover_vertical_tab", 1500):
        d.click("cover_vertical_tab")
        d.wait(800)
    d.set_files("cover_upload_input", cover)
    if not d.wait_enabled("cover_done", 30_000):
        raise StepError("封面传上去了，「完成」一直是灰的（可能还在检测）")
    d.click("cover_done")
    for _ in range(4):
        if d.wait_gone("cover_modal", 2500):
            return f"竖封面 {cover.name}"
        # 抖音会问要不要再设一张横封面，或者二次确认；处理完再点一次「完成」
        if d.present("cover_skip_other"):
            d.click("cover_skip_other")
        elif d.present("cover_confirm"):
            d.click("cover_confirm")
        elif d.enabled("cover_done"):
            d.click("cover_done")
    raise StepError("点了「完成」，封面弹窗没关上")


def set_ai_declaration(d: Driver) -> str:
    dismiss_overlays(d)
    if d.present("declaration_value"):
        return "页面上已经是「内容由AI生成」"
    d.click("declaration_entry")
    if not d.present("declaration_dialog", 6000):
        raise StepError("点了「请选择自主声明」，声明弹窗没出来")
    d.click("declaration_ai_option")
    d.wait(400)
    d.click("declaration_confirm")
    if not d.wait_gone("declaration_dialog", 6000):
        raise StepError("点了「确定」，声明弹窗没关上")
    if not d.present("declaration_value", 3000):
        raise StepError("声明弹窗关了，表单上没看到「内容由AI生成」")
    return "内容由AI生成"


def set_schedule(d: Driver, when: datetime, now: datetime) -> str:
    ok, reason = check_schedule(when, now)   # 上传花了时间，到这一步再查一次
    if not ok:
        raise StepError(f"{when:{TIME_FORMAT}} {reason}，没设定时；要定时就在浏览器里手动选")
    target = when.strftime(TIME_FORMAT)
    d.click("schedule_radio")
    d.click("schedule_input", timeout_ms=5000)
    d.press("Control+A")
    d.type_text(target)
    try:
        d.press("Enter")
    except PublishBlockedError:
        if d.present("schedule_confirm"):
            d.click("schedule_confirm")
    d.wait(500)
    got = d.value("schedule_input").strip()
    if got != target:
        raise StepError(f"日期框里是「{got}」，要的是「{target}」")
    return target


# ---------- 计划（前置校验，不开浏览器）和整趟流程 ----------

class FillError(RuntimeError):
    """前置校验没过、或者 Chrome 没打开：还没碰抖音。"""


@dataclass
class FillPlan:
    pack_path: Path
    video: Path
    cover: Path | None
    title: str
    text: str
    body: str
    topics: list[str]
    topics_on_own_line: bool
    schedule: datetime | None
    ai_declaration: bool
    receipt_dir: Path
    warnings: list[str] = field(default_factory=list)
    risk: str | None = None


def build_plan(pack: dict, pack_path: Path, *, video: str | Path, cover: str | Path | None = None,
               schedule: str | None = None, no_schedule: bool = False, ai_declaration: bool = True,
               receipt_dir: str | Path | None = None, now: datetime) -> FillPlan:
    problems: list[str] = []
    warnings: list[str] = []
    video = Path(video)
    if not video.is_file():
        problems.append(f"找不到视频：{video}")
    elif not video.name.endswith("-成片-BGM.mp4"):
        warnings.append(f"视频不是约定的「<选题名>-成片-BGM.mp4」：{video.name}，确认这一版带 BGM")
    cover = Path(cover) if cover else None
    if cover and not cover.is_file():
        problems.append(f"找不到封面：{cover}")

    title = (pack.get("title") or {}).get("text") or ""
    errors, notes = check_title(title)
    problems += errors
    warnings += notes
    douyin = pack.get("douyin") or {}
    text, topics = douyin.get("text") or "", list(douyin.get("topics") or [])
    errors, notes = check_douyin(text, topics)
    problems += errors
    warnings += notes

    when = None
    if not no_schedule:
        if schedule:
            try:
                when = datetime.strptime(schedule.strip(), TIME_FORMAT)
            except ValueError:
                problems.append(f"--schedule 要写成 YYYY-MM-DD HH:MM：{schedule}")
        else:
            first = next((o for o in (pack.get("schedule") or {}).get("options", []) if o.get("label") == "首选"), None)
            if first and first.get("datetime"):
                when = datetime.strptime(first["datetime"], TIME_FORMAT)
            else:
                problems.append('发布包里没有首选发布时间：用 --schedule "YYYY-MM-DD HH:MM" 指定，或 --no-schedule')
        if when:
            ok, reason = check_schedule(when, now)
            if not ok:
                problems.append(f"定时 {when:{TIME_FORMAT}} {reason}：换一个 --schedule，或 --no-schedule 不定时")
    raw_risk = pack.get("risk")
    risk = raw_risk.strip() if isinstance(raw_risk, str) and raw_risk.strip() else None
    if risk and not risk_is_clear(risk):
        warnings.append("发布清单「发布风险（录后）」列有风险项，点发布前请逐条核对")
    if problems:
        raise FillError("\n".join(problems))
    return FillPlan(pack_path=Path(pack_path), video=video, cover=cover, title=title, text=text,
                    body=douyin.get("body") or "", topics=topics,
                    topics_on_own_line=bool(douyin.get("topics_on_own_line")), schedule=when,
                    ai_declaration=ai_declaration,
                    receipt_dir=Path(receipt_dir) if receipt_dir else Path(pack_path).parent,
                    warnings=warnings, risk=risk)


STEP_NAMES = {"login": "登录", "upload": "上传视频", "title": "标题", "description": "正文和话题",
              "cover": "封面", "ai_declaration": "自主声明", "schedule": "定时发布"}
STATUS_TEXT = {"ok": "好了", "failed": "没做成", "blocked": "护栏拦下", "skipped": "跳过"}


def run_fill(d: Driver, plan: FillPlan, *, wait_enter: Callable[[str], bool],
             log: Callable[[str], None] = print, now_fn: Callable[[], datetime] = datetime.now) -> dict:
    steps: list[dict] = []

    def step(name: str, action: Callable[[], str]) -> bool:
        try:
            record = {"step": name, "status": "ok", "detail": action()}
        except PublishBlockedError as e:
            record = {"step": name, "status": "blocked", "detail": str(e)}
        except (StepError, PlaywrightError) as e:
            record = {"step": name, "status": "failed", "detail": _first_line(e)}
        steps.append(record)
        log(f"[{STEP_NAMES[name]}] {STATUS_TEXT[record['status']]}：{record['detail']}")
        return record["status"] == "ok"

    def login() -> str:
        d.goto(UPLOAD_URL)
        if not ensure_login(d, wait_enter):
            raise StepError("还没登录：扫码登录后重跑 fill")
        return d.url

    form = [("title", lambda: fill_title(d, plan.title)),
            ("description", lambda: fill_description(d, plan.body, plan.topics, plan.topics_on_own_line))]
    if plan.cover:
        form.append(("cover", lambda: set_cover(d, plan.cover)))
    if plan.ai_declaration:
        form.append(("ai_declaration", lambda: set_ai_declaration(d)))
    if plan.schedule:
        form.append(("schedule", lambda: set_schedule(d, plan.schedule, now_fn())))

    blocked_by = None   # 登录、上传没做成，后面就不用填了
    for name, action in [("login", login), ("upload", lambda: upload_video(d, plan.video, log))] + form:
        if blocked_by:
            steps.append({"step": name, "status": "skipped", "detail": f"{STEP_NAMES[blocked_by]}没做成"})
        elif not step(name, action) and name in ("login", "upload"):
            blocked_by = name

    plan.receipt_dir.mkdir(parents=True, exist_ok=True)
    shot = plan.receipt_dir / f"douyin-fill-{now_fn():%Y%m%d-%H%M%S}.png"
    try:
        publish_visible = d.present("publish_button")
        d.screenshot(shot)
    except PlaywrightError as e:
        log(f"截图没截成：{_first_line(e)}")
        publish_visible, shot = False, None
    receipt = {
        "tool": "douyin_fill",
        "mode": "只填不发：脚本没有点发布，发布由人在浏览器里点",
        "created_at": now_fn().isoformat(timespec="seconds"),
        "pack": str(plan.pack_path),
        "video": str(plan.video),
        "cover": str(plan.cover) if plan.cover else None,
        "filled": {"title": plan.title, "description": plan.text, "topics": plan.topics,
                   "ai_declaration": plan.ai_declaration,
                   "schedule": plan.schedule.strftime(TIME_FORMAT) if plan.schedule else None},
        "steps": steps,
        "manual_todo": [f"{STEP_NAMES[s['step']]}：{s['detail']}" for s in steps if s["status"] not in ("ok", "skipped")],
        "clicked": d.clicked,
        "publish_button_visible": publish_visible,
        "page_url": d.url,
        "screenshot": str(shot) if shot else None,
        "risk": plan.risk,
        "warnings": plan.warnings,
    }
    receipt_path = plan.receipt_dir / "receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    receipt["receipt"] = str(receipt_path)
    return receipt


# ---------- 浏览器 ----------

def resolve_profile_dir(env=os.environ) -> Path:
    """Chrome 登录态目录：默认 <工作区>/.douyin-chrome，DOUYIN_CHROME_DIR 可改；不许放 C 盘。"""
    raw = env.get("DOUYIN_CHROME_DIR")
    path = (Path(raw).expanduser() if raw else REPO_ROOT / ".douyin-chrome").resolve()
    if path.drive.upper() == "C:":
        raise FillError(f"Chrome 登录态目录不能放 C 盘：{path}\n"
                        f"把 DOUYIN_CHROME_DIR 指到 E 盘，或者不设它（默认 {REPO_ROOT / '.douyin-chrome'}）")
    return path


@contextmanager
def open_browser(profile_dir: Path):
    """本机 Google Chrome + 固定的登录态目录。不注入 stealth.min.js（会让上传卡在「0% 文件解析中」）。"""
    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        try:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir), channel="chrome", headless=False,
                no_viewport=True, args=["--start-maximized"])
        except PlaywrightError as e:
            raise FillError(f"Chrome 没打开：{_first_line(e)}\n"
                            f"上次脚本开的 Chrome 窗口还开着就先关掉（{profile_dir} 同时只能一个 Chrome 用）；没装 Google Chrome 先装") from e
        try:
            yield context.pages[0] if context.pages else context.new_page()
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass


class EnterWaiter:
    """等人按回车。等的时候一直让 Playwright 处理浏览器事件，不用 input() 把它卡住。"""

    def __init__(self) -> None:
        self.event = threading.Event()
        self.closed = False
        self.thread: threading.Thread | None = None

    def _read(self) -> None:
        for _ in sys.stdin:
            self.event.set()
        self.closed = True
        self.event.set()

    def wait(self, page, prompt: str) -> bool:
        print(prompt, flush=True)
        if self.thread is None:
            self.thread = threading.Thread(target=self._read, daemon=True)
            self.thread.start()
        elif not self.closed:
            self.event.clear()
        while not self.event.is_set():
            try:
                page.wait_for_timeout(300)
            except PlaywrightError:
                return False   # 浏览器被关了
        return True


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ---------- 命令 ----------

def cmd_doctor(args) -> int:
    profile = resolve_profile_dir()
    shot = Path(args.screenshot) if args.screenshot else REPO_ROOT / "发布回执" / f"doctor-{stamp()}.png"
    print(f"Chrome 登录态目录：{profile}")
    waiter = EnterWaiter()
    with open_browser(profile) as page:
        d = Driver(page)
        d.goto(UPLOAD_URL)
        rows = [("登录态", ensure_login(d, lambda msg: waiter.wait(page, msg)), d.url)]
        for key, visible in (("upload_input", False), ("upload_button", True)):
            found = d.locate(key, 10_000 if rows[0][1] else 0, visible=visible)
            target = SELECTORS[key]
            rows.append((target.label, found is not None,
                         f"命中 {found[1]}" if found else f"都没命中：{' | '.join(target.selectors)}"))
        broken = []
        for key, target in SELECTORS.items():   # 写错的选择器只会在这里露出来
            for selector in target.selectors:
                try:
                    page.locator(selector).count()
                except PlaywrightError as e:
                    broken.append(f"{key}: {selector}（{_first_line(e)}）")
        rows.append(("选择器语法", not broken, "全部能解析" if not broken else "；".join(broken)))
        shot.parent.mkdir(parents=True, exist_ok=True)
        d.screenshot(shot)
        for name, ok, detail in rows:
            print(f"  {'通过' if ok else '没过'}  {name}：{detail}")
        print(f"截图：{shot}")
        if not all(ok for _, ok, _ in rows):
            print("选择器在 douyin_fill.py 顶部的 SELECTORS；对着截图和浏览器 F12 改，改完跑 python -m pytest 工具/publish/tests -q")
        if args.keep_open:
            waiter.wait(page, "浏览器开着，看完按回车关闭")
    return 0 if all(ok for _, ok, _ in rows) else 1


def print_plan(plan: FillPlan) -> None:
    print(f"发布包：{plan.pack_path}")
    print(f"视频：{plan.video}（{plan.video.stat().st_size / 1024 / 1024:.0f} MB）")
    print(f"封面：{plan.cover or '不换（用抖音默认帧）'}")
    print(f"标题（{len(plan.title)} 字）：{plan.title}")
    print(f"正文 {len(plan.body)} 字，话题：{' '.join('#' + t for t in plan.topics)}")
    print(f"自主声明：{'内容由AI生成' if plan.ai_declaration else '不勾'}")
    print(f"定时：{plan.schedule.strftime(TIME_FORMAT) if plan.schedule else '不定时（你点发布就是立即发布）'}")
    if plan.risk:
        if risk_is_clear(plan.risk):
            print(f"发布风险（录后）：{plan.risk}")
        else:
            print("发布风险（录后）—— 发前最后核对：")
            for line in plan.risk.split("\n"):
                print(f"  {line}")
    for warning in plan.warnings:
        print(f"提醒：{warning}")


def print_receipt(receipt: dict) -> None:
    print(f"截图：{receipt['screenshot'] or '没截成'}")
    print(f"回执：{receipt['receipt']}")
    if receipt.get("risk") and not risk_is_clear(receipt["risk"]):
        print("发布风险（录后）—— 点发布前最后看一眼：")
        for line in receipt["risk"].split("\n"):
            print(f"  {line}")
    if receipt["manual_todo"]:
        print("要你在浏览器里手动补的：")
        for item in receipt["manual_todo"]:
            print(f"  - {item}")


def cmd_fill(args) -> int:
    pack_path = Path(args.pack)
    try:
        pack = json.loads(pack_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FillError(f"找不到发布包：{pack_path}（先跑 publish_pack.py）") from None
    except json.JSONDecodeError as e:
        raise FillError(f"发布包不是合法的 JSON：{e}") from None
    plan = build_plan(pack, pack_path, video=args.video, cover=args.cover, schedule=args.schedule,
                      no_schedule=args.no_schedule, ai_declaration=not args.no_ai_declaration,
                      receipt_dir=args.receipt_dir, now=datetime.now())
    print_plan(plan)
    profile = resolve_profile_dir()
    waiter = EnterWaiter()
    with open_browser(profile) as page:
        receipt = run_fill(Driver(page), plan, wait_enter=lambda msg: waiter.wait(page, msg))
        print_receipt(receipt)
        waiter.wait(page, DONE_PROMPT)
    return 1 if receipt["manual_todo"] else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="douyin_fill.py", description="抖音创作者中心：只填不发，发布由人点")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="打开上传页，查登录态和上传入口并截图（不上传）")
    doctor.add_argument("--screenshot", help="截图存哪（默认 发布回执/doctor-<时间>.png）")
    doctor.add_argument("--keep-open", action="store_true", help="查完不关浏览器，按回车再关")
    fill = sub.add_parser("fill", help="上传并填好表单，停在发布按钮前")
    fill.add_argument("--pack", required=True, help="publish_pack.py 写的 publish.json")
    fill.add_argument("--video", required=True, help="要发的成片（约定 <选题名>-成片-BGM.mp4）")
    fill.add_argument("--cover", help="竖封面图（约定 <选题名>-封面.png）；不给就不换封面")
    when = fill.add_mutually_exclusive_group()
    when.add_argument("--schedule", metavar="YYYY-MM-DD HH:MM", help="定时发布时间（默认发布包里的首选）")
    when.add_argument("--no-schedule", action="store_true", help="不定时：人点发布就是立即发布")
    fill.add_argument("--no-ai-declaration", action="store_true", help="不勾自主声明「内容由AI生成」")
    fill.add_argument("--receipt-dir", help="截图和 receipt.json 放哪（默认和发布包同一个目录）")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):   # Windows 中文系统默认 GBK，统一 UTF-8 输出
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return cmd_doctor(args) if args.command == "doctor" else cmd_fill(args)
    except FillError as e:
        print(f"停下了：{e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("中断了", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
