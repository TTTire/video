"""只填不发的护栏：发布按钮怎么换名字、换选择器都点不到；回车空格只进输入框；前置校验在开浏览器前拦住；
用假页面把 fill 整趟走一遍，看顺序、回执，和发布按钮一次都没被点。
在工作区根目录跑：python -m pytest 工具/publish/tests -q
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import douyin_fill as df  # noqa: E402

NOW = datetime(2026, 12, 15, 10, 0)
PUBLISH_PAGE = "https://creator.douyin.com/creator-micro/content/post/video?enter_from=publish_page"
FIRST = {target.selectors[0]: key for key, target in df.SELECTORS.items()}   # 假页面只认每个目标的第一个选择器


# ---------- 假的 Playwright 页面：只实现 Driver 用到的那几个方法 ----------

class El:
    def __init__(self, key, text="", tag="DIV", *, editable=False, button=False, visible=True, disabled=False):
        self.key, self.text, self.tag = key, text, tag
        self.editable, self.button, self.visible, self.disabled = editable, button, visible, disabled
        self.value = ""

    def info(self):
        return {"tag": self.tag, "editable": self.editable, "button": self.button,
                "text": "" if self.editable else self.text, "aria": "", "title": "", "value": "",
                "button_text": self.text if self.button else "", "disabled": self.disabled, "in_form": False}


class Handle:
    def __init__(self, page, el):
        self.page, self.el = page, el

    def evaluate(self, js):
        return self.el.info()

    def click(self, timeout=None):
        self.page.log.append(("click", self.el.key))
        self.page.focused = self.el if self.el.editable else None
        self.page.after_click(self.el.key)


class Loc:
    def __init__(self, page, key):
        self.page, self.key = page, key

    @property
    def el(self):
        return self.page.els.get(self.key)

    def count(self):
        return 1 if self.el else 0

    def nth(self, i):
        return self

    def is_visible(self):
        return bool(self.el and self.el.visible)

    def element_handle(self, timeout=None):
        return Handle(self.page, self.el)

    def evaluate(self, js):
        return self.el.info()

    def hover(self, timeout=None):
        self.page.log.append(("hover", self.key))

    def fill(self, text, timeout=None):
        self.el.value = text
        self.page.focused = self.el
        self.page.log.append(("fill", self.key))

    def input_value(self, timeout=None):
        return self.el.value

    def inner_text(self, timeout=None):
        return self.el.value or self.el.text

    def set_input_files(self, path, timeout=None):
        self.page.log.append(("files", self.key))
        self.page.after_files(self.key)


class Keyboard:
    def __init__(self, page):
        self.page = page

    def type(self, text, delay=0):
        el = self.page.focused
        el.value = text if self.page.selected_all else el.value + text
        self.page.selected_all = False
        self.page.log.append(("type", text))

    def press(self, key):
        page, el = self.page, self.page.focused
        page.log.append(("press", key))
        if key == "Control+A":
            page.selected_all = True
            return
        if key == "Delete" and page.selected_all and el:
            el.value = ""
        elif el and key == "Space":
            el.value += " "
        elif el and key == "Enter" and el.tag != "INPUT":
            el.value += "\n"
        page.selected_all = False


class FakePage:
    """抖音上传页 → 发布页，点了哪个入口就弹出哪个弹窗。tweaks 可以改某个元素，比如把「完成」换成发布按钮。"""

    def __init__(self, tweaks=None):
        self.url, self.now, self.log, self.els = "about:blank", 0.0, [], {}
        self.focused, self.selected_all, self.published = None, False, False
        self.tweaks = tweaks or {}
        self.keyboard = Keyboard(self)

    def clock(self):
        return self.now

    def show(self, key, text="", tag="DIV", **attrs):
        el = El(key, text, tag, **attrs)
        for attr, value in self.tweaks.get(key, {}).items():
            setattr(el, attr, value)
        self.els[key] = el

    def hide(self, *keys):
        for key in keys:
            if self.focused is self.els.pop(key, None):
                self.focused = None

    def goto(self, url, **_):
        self.url = url
        self.log.append(("goto", url))
        if url == df.UPLOAD_URL:
            self.show("upload_input", tag="INPUT", visible=False)
            self.show("upload_button", "上传视频", "BUTTON", button=True)

    def wait_for_timeout(self, ms):
        self.now += ms / 1000

    def locator(self, selector):
        return Loc(self, FIRST.get(selector))

    def evaluate(self, js):
        return self.focused.info() if self.focused else {"tag": "BODY", "editable": False, "button": False}

    def screenshot(self, path, full_page=False):
        Path(path).write_bytes(b"png")
        self.log.append(("screenshot", Path(path).name))

    def after_files(self, key):
        if key == "upload_input":   # 跳到发布页，表单出来
            self.url = PUBLISH_PAGE
            self.hide("upload_input", "upload_button")
            self.show("upload_done", "重新上传")
            self.show("title_input", tag="INPUT", editable=True)
            self.show("desc_editor", editable=True)
            self.show("cover_area")
            self.show("cover_entry", "选择封面 竖封面3:4")
            self.show("declaration_entry", "请选择自主声明")
            self.show("schedule_radio", "定时发布", "LABEL")
            self.show("publish_button", "发布", "BUTTON", button=True)
        elif key == "cover_upload_input":
            self.els["cover_done"].disabled = False

    def after_click(self, key):
        if key == "cover_entry":
            self.show("cover_modal")
            self.show("cover_vertical_tab", "设置竖封面")
            self.show("cover_upload_input", tag="INPUT", visible=False)
            self.show("cover_done", "完成", "BUTTON", button=True, disabled=True)
        elif key == "cover_done":
            self.hide("cover_modal", "cover_vertical_tab", "cover_upload_input", "cover_done")
        elif key == "declaration_entry":
            self.show("declaration_dialog")
            self.show("declaration_ai_option", "内容由AI生成", "LABEL")
            self.show("declaration_confirm", "确定", "BUTTON", button=True)
        elif key == "declaration_confirm":
            self.hide("declaration_dialog", "declaration_ai_option", "declaration_confirm")
            self.show("declaration_value", "内容由AI生成")
        elif key == "schedule_radio":
            self.show("schedule_input", tag="INPUT", editable=True)
        elif key == "publish_button":
            self.published = True


def not_called(prompt):
    raise AssertionError(f"已经登录，不该停下来等：{prompt}")


def make_pack(title="14/100｜油价一涨先省的是饭钱", first="2026-12-17 12:00"):
    body = "油价涨了，伤的只是油钱吗？\n工资没动，价格一涨就等于降薪。"
    return {"title": {"text": title},
            "douyin": {"text": body + "#经济学 #收入效应 #油价", "body": body,
                       "topics": ["经济学", "收入效应", "油价"], "topics_on_own_line": False},
            "schedule": {"options": [{"label": "首选", "datetime": first}]}}


@pytest.fixture
def media(tmp_path):
    video, cover = tmp_path / "样例-成片-BGM.mp4", tmp_path / "样例-封面.png"
    video.write_bytes(b"v")
    cover.write_bytes(b"c")
    return video, cover


def fill_with(page, tmp_path, media):
    video, cover = media
    plan = df.build_plan(make_pack(), tmp_path / "publish.json", video=video, cover=cover, now=NOW)
    return df.run_fill(df.Driver(page, clock=page.clock), plan, wait_enter=not_called,
                       log=lambda _: None, now_fn=lambda: NOW)


# ---------- 点击护栏 ----------

@pytest.mark.parametrize("label", [
    "发布", "立即发布", "确认发布", "提交发布", "存草稿并发布", " 发 布 ", "發布", "发表", "提交", "PUBLISH",
    'button:has-text("发布")', 'role=button[name="发布"]', "#publish-btn", '[data-e2e="publish-button"]',
    'button[type="submit"]', 'button:has-text("定时发布")'])
def test_blocks_every_publish_variant(label):
    with pytest.raises(df.PublishBlockedError):
        df.assert_allowed_click(label)


def test_scheduled_publish_label_is_only_allowed_off_buttons():
    df.assert_allowed_click("定时发布")
    with pytest.raises(df.PublishBlockedError):   # 提交按钮哪天改叫「定时发布」也点不到
        df.assert_allowed_click("定时发布", is_button=True)


@pytest.mark.parametrize("label", [
    "完成", "确定", "内容由AI生成", "定时发布", "[class^='radio']:has-text('定时发布')", "选择封面", "设置竖封面",
    "请选择自主声明", "暂不设置", "我知道了"])
def test_allows_form_controls(label):
    df.assert_allowed_click(label)


def test_element_check_reads_the_button_around_the_target():
    with pytest.raises(df.PublishBlockedError):   # 点的是「完成」那个 span，外面包着的按钮叫「完成并发布」
        df.assert_allowed_element({"tag": "SPAN", "editable": False, "button": True, "text": "完成",
                                   "button_text": "完成并发布"})
    df.assert_allowed_element({"tag": "DIV", "editable": True, "button": False, "text": "新规发布以后"})   # 自己填的正文
    df.assert_allowed_element({"tag": "LABEL", "editable": False, "button": False, "text": "定时发布"})


def test_enter_space_and_typing_only_go_to_text_fields():
    publish_button = {"tag": "BUTTON", "editable": False, "button": True, "button_text": "发布"}
    for key in ("Enter", "Space", "NumpadEnter", "Control+Enter"):
        with pytest.raises(df.PublishBlockedError):
            df.assert_allowed_keypress(key, publish_button)
    with pytest.raises(df.PublishBlockedError):
        df.assert_allowed_typing(publish_button)
    with pytest.raises(df.PublishBlockedError):   # 表单里的输入框按回车 = 提交表单
        df.assert_allowed_keypress("Enter", {"tag": "INPUT", "editable": True, "in_form": True})
    df.assert_allowed_keypress("Space", {"tag": "INPUT", "editable": True, "in_form": True})
    for key in ("Enter", "Space"):
        df.assert_allowed_keypress(key, {"tag": "DIV", "editable": True, "button": False, "in_form": False})
    for key in ("Escape", "Control+A", "Delete"):
        df.assert_allowed_keypress(key, publish_button)


def test_selectors_clickable_targets_pass_and_publish_button_is_blocked():
    for key, target in df.SELECTORS.items():
        assert target.label and target.selectors and all(s.strip() for s in target.selectors), key
        if target.clickable:
            for selector in target.selectors:
                df.assert_allowed_click(selector)
    publish = df.SELECTORS["publish_button"]
    assert not publish.clickable
    for selector in publish.selectors:
        with pytest.raises(df.PublishBlockedError):
            df.assert_allowed_click(selector)


def test_driver_never_clicks_targets_outside_the_clickable_list():
    page = FakePage()
    page.goto(df.UPLOAD_URL)
    page.after_files("upload_input")
    with pytest.raises(df.PublishBlockedError):
        df.Driver(page, clock=page.clock).click("publish_button")
    assert not page.published


def test_cli_has_no_publish_switch(capsys):
    with pytest.raises(SystemExit):
        df.build_parser().parse_args(["fill", "--pack", "p.json", "--video", "v.mp4", "--auto-publish"])


@pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 有盘符")
def test_chrome_profile_never_on_c_drive():
    with pytest.raises(df.FillError, match="C 盘"):
        df.resolve_profile_dir({"DOUYIN_CHROME_DIR": r"C:\Users\someone\.douyin-chrome"})


# ---------- fill 前置校验 ----------

@pytest.mark.parametrize("change, message", [
    ({"video": "没有这个视频.mp4"}, "找不到视频"),
    ({"cover": "没有这个封面.png"}, "找不到封面"),
    ({"pack": make_pack(title="这" * 31)}, "超过抖音上限 30 字"),
    ({"schedule": "2026-12-15 11:30"}, "不到 2 小时"),
    ({"schedule": "2027-01-05 12:00"}, "超过 14 天"),
    ({"pack": make_pack(first="2026-12-15 11:00")}, "不到 2 小时"),
    ({"schedule": "12-17 12:00"}, "YYYY-MM-DD HH:MM"),
])
def test_precheck_refuses_before_opening_browser(tmp_path, media, change, message):
    video, cover = media
    kwargs = {"pack": make_pack(), "video": video, "cover": cover} | change
    with pytest.raises(df.FillError, match=message):
        df.build_plan(kwargs.pop("pack"), tmp_path / "publish.json", now=NOW, **kwargs)


def test_precheck_schedules_the_first_choice_unless_told_otherwise(tmp_path, media):
    video, _ = media
    pack_path = tmp_path / "publish.json"
    assert df.build_plan(make_pack(), pack_path, video=video, now=NOW).schedule == datetime(2026, 12, 17, 12, 0)
    assert df.build_plan(make_pack(), pack_path, video=video, schedule="2026-12-18 20:30", now=NOW).schedule \
        == datetime(2026, 12, 18, 20, 30)
    assert df.build_plan(make_pack(first="2026-12-01 12:00"), pack_path, video=video, no_schedule=True,
                         now=NOW).schedule is None


# ---------- 整趟 fill ----------

def test_fill_runs_in_order_writes_receipt_and_never_clicks_publish(tmp_path, media):
    page = FakePage()
    receipt = fill_with(page, tmp_path, media)
    assert [(s["step"], s["status"]) for s in receipt["steps"]] == [
        ("login", "ok"), ("upload", "ok"), ("title", "ok"), ("description", "ok"),
        ("cover", "ok"), ("ai_declaration", "ok"), ("schedule", "ok")]
    assert [f"{kind}:{key}" for kind, key, *_ in page.log if kind in ("click", "fill", "files")] == [
        "files:upload_input", "fill:title_input", "click:desc_editor",
        "click:cover_entry", "click:cover_vertical_tab", "files:cover_upload_input", "click:cover_done",
        "click:declaration_entry", "click:declaration_ai_option", "click:declaration_confirm",
        "click:schedule_radio", "click:schedule_input"]
    assert page.log[-1][0] == "screenshot" and not page.published
    assert page.els["title_input"].value == "14/100｜油价一涨先省的是饭钱"
    assert page.els["desc_editor"].value == "油价涨了，伤的只是油钱吗？\n工资没动，价格一涨就等于降薪。#经济学 #收入效应 #油价 "
    assert page.els["schedule_input"].value == "2026-12-17 12:00"

    saved = json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8"))
    assert saved["manual_todo"] == [] and saved["publish_button_visible"] is True
    assert saved["filled"]["schedule"] == "2026-12-17 12:00" and saved["filled"]["ai_declaration"] is True
    shot = Path(saved["screenshot"])
    assert shot.parent == tmp_path and shot.name.startswith("douyin-fill-") and shot.is_file()
    assert not any("发布" in label and label != "「定时发布」单选" for label in saved["clicked"])


def test_publish_button_disguised_as_done_is_refused_and_the_rest_still_fills(tmp_path, media):
    page = FakePage(tweaks={"cover_done": {"text": "完成并发布"}})
    receipt = fill_with(page, tmp_path, media)
    status = {s["step"]: s["status"] for s in receipt["steps"]}
    assert status["cover"] == "blocked" and status["ai_declaration"] == "ok" and status["schedule"] == "ok"
    assert ("click", "cover_done") not in page.log and not page.published
    assert receipt["manual_todo"][0].startswith("封面：拒绝点击")


def test_fill_plan_and_receipt_surface_post_recording_risk(tmp_path, media, capsys):
    video, cover = media
    risk_text = "| 00:10 | 这只股票必涨 | 投资建议与收益承诺 | 高 | 删整句 | 接 00:13 |"
    pack = make_pack() | {"risk": risk_text}
    plan = df.build_plan(pack, tmp_path / "publish.json", video=video, cover=cover, now=NOW)
    assert plan.risk == risk_text
    assert any("发布风险（录后）" in w for w in plan.warnings)

    df.print_plan(plan)
    out_plan = capsys.readouterr().out
    assert "发布风险（录后）—— 发前最后核对：" in out_plan
    assert "这只股票必涨" in out_plan

    page = FakePage()
    receipt = df.run_fill(df.Driver(page, clock=page.clock), plan, wait_enter=not_called,
                          log=lambda _: None, now_fn=lambda: NOW)
    assert receipt["risk"] == risk_text
    df.print_receipt(receipt)
    out_receipt = capsys.readouterr().out
    assert "发布风险（录后）—— 点发布前最后看一眼：" in out_receipt
    assert "这只股票必涨" in out_receipt

    # 无风险时只打印确认行、不追加风险警告
    plan_clear = df.build_plan(make_pack() | {"risk": "无"}, tmp_path / "publish.json",
                               video=video, cover=cover, now=NOW)
    assert plan_clear.risk == "无"
    assert not any("发布风险（录后）" in w for w in plan_clear.warnings)
    df.print_plan(plan_clear)
    assert "发布风险（录后）：无" in capsys.readouterr().out
