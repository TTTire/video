"""5.3：Windows / Mac 两边的分支（venv 路径、CUDA、转写设备、编码器顺序和画质参数、setup 装哪些包、路径和换行）
和 5.4：sync.py 认选题文件夹下的 原片/。Mac 分支都传 platform="darwin" 在 Windows 上测。

用法: .venv/Scripts/python.exe -m unittest tests.test_platform -v   （Mac 上 .venv/bin/python；在 工具/aroll-prep 下）
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import _common  # noqa: E402
import setup  # noqa: E402
import smoke  # noqa: E402
import sync  # noqa: E402


class VenvTest(unittest.TestCase):
    def test_venv_python_per_platform(self):
        v = Path("venv")
        self.assertEqual(_common.venv_python(v, "win32"), v / "Scripts" / "python.exe")
        self.assertEqual(_common.venv_python(v, "darwin"), v / "bin" / "python")
        self.assertEqual(_common.python_cmd("win32"), "python")
        self.assertEqual(_common.python_cmd("darwin"), "python3")

    def test_no_cuda_dlls_on_mac(self):
        path = os.environ.get("PATH")
        self.assertEqual(_common.add_cuda_dlls("darwin"), [])
        self.assertEqual(os.environ.get("PATH"), path)


class DeviceTest(unittest.TestCase):
    def test_choices(self):
        cpu = {"float32", "int8", "int8_float32"}
        self.assertEqual(_common.pick_device("auto", 0, cpu, "darwin"), ("cpu", "int8"))
        self.assertEqual(_common.pick_device("auto", 0, {"float32"}, "darwin"), ("cpu", "float32"))
        self.assertEqual(_common.pick_device("auto", 1, cpu, "win32"), ("cuda", "float16"))
        self.assertEqual(_common.pick_device("cpu", 1, cpu, "win32"), ("cpu", "int8"))
        self.assertEqual(_common.pick_device("auto", 0, cpu, "win32"), ("cpu", "int8"))

    def test_cuda_on_mac_explains(self):
        with self.assertRaises(SystemExit) as cm:
            _common.pick_device("cuda", 0, {"int8"}, "darwin")
        self.assertIn("Mac", str(cm.exception))


class EncoderTest(unittest.TestCase):
    def test_order(self):
        self.assertEqual(_common.encoder_order("darwin"), ["h264_videotoolbox", "libx264"])
        self.assertEqual(_common.encoder_order("win32"), ["h264_nvenc", "libx264"])

    def test_fallback_and_libx264_never_probed(self):
        tried = []

        def fails(enc):
            tried.append(enc)
            return False

        self.assertEqual(_common.first_working(_common.encoder_order("darwin"), fails), "libx264")
        self.assertEqual(tried, ["h264_videotoolbox"])
        self.assertEqual(_common.first_working(_common.encoder_order("darwin"), lambda e: True), "h264_videotoolbox")

    def test_videotoolbox_quality_flags(self):
        a = _common.h264_args("h264_videotoolbox")
        self.assertEqual(a[a.index("-c:v") + 1], "h264_videotoolbox")
        self.assertEqual(a[a.index("-q:v") + 1], "80")      # 对着 x264 crf 18
        self.assertEqual(a[a.index("-g") + 1], "250")
        self.assertNotIn("-crf", a)
        for enc in _common.ENCODERS:
            self.assertEqual(_common.h264_args(enc)[1], enc)
            self.assertIn("yuv420p", _common.h264_args(enc))


class SetupTest(unittest.TestCase):
    def test_packages(self):
        self.assertEqual(setup.packages("darwin", False), setup.BASE_PKGS)   # Mac 自动不装 CUDA
        self.assertEqual(setup.packages("win32", True), setup.BASE_PKGS)
        self.assertTrue(set(setup.GPU_PKGS) <= set(setup.packages("win32", False)))
        self.assertNotIn("nvidia", setup.import_check(setup.packages("darwin", False)))
        self.assertIn("nvidia.cudnn", setup.import_check(setup.packages("win32", False)))


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aroll-platform-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rel_path_uses_slashes(self):
        base = self.tmp / "选题" / "A-roll粗剪"
        self.assertEqual(_common.rel_path(self.tmp / "选题" / "同步" / "全部.mp4", base), "../同步/全部.mp4")
        self.assertEqual(_common.rel_path(base / "粗剪.mp4", base), "粗剪.mp4")

    @unittest.skipUnless(sys.platform == "win32", "跨盘只有 Windows 有")
    def test_rel_path_across_drives(self):
        self.assertEqual(_common.rel_path("D:/素材/a.mp4", "C:/工作"), "D:/素材/a.mp4")

    def test_write_text_lf_everywhere(self):
        p = self.tmp / "a.md"
        _common.write_text(p, "一\n二\n")
        self.assertEqual(p.read_bytes(), "一\n二\n".encode())
        _common.write_text(p, "1\n2\n", newline="\r\n")
        self.assertEqual(p.read_bytes(), b"1\r\n2\r\n")

    def test_footage_dir(self):
        pkg = self.tmp / "AI08-选题"
        (pkg / "原片").mkdir(parents=True)
        (pkg / "选题-讲稿卡.md").write_text("# 卡", encoding="utf-8")
        self.assertEqual(sync.footage_dir(pkg), pkg / "原片")
        self.assertEqual(sync.footage_dir(pkg / "原片"), pkg / "原片")      # 直接给原片文件夹也行
        raw = self.tmp / "随便一个素材夹"
        raw.mkdir()
        self.assertEqual(sync.footage_dir(raw), raw)

    def test_old_package_without_footage_stops(self):
        old = self.tmp / "AI05-老一期"
        (old / "粗剪素材").mkdir(parents=True)
        (old / "老一期-发布清单.md").write_text("# 清单", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            sync.footage_dir(old)
        self.assertIn("原片/", str(cm.exception))
        self.assertIn("粗剪素材", str(cm.exception))


class SmokeTtsTest(unittest.TestCase):
    LISTING = ("Alex                en_US    # Most people recognize me by my voice.\n"
               "Eddy (Chinese (China mainland)) zh_CN    # 你好！我叫Eddy。\n"
               "Meijia              zh_TW    # 你好，我叫美佳。\n"
               "Tingting            zh_CN    # 你好，我叫婷婷。\n")

    def test_mac_voice(self):
        self.assertEqual(smoke.mac_zh_voice(self.LISTING), "Tingting")
        self.assertEqual(smoke.mac_zh_voice(self.LISTING.replace("Tingting", "Sinji")), "Eddy (Chinese (China mainland))")
        self.assertIsNone(smoke.mac_zh_voice("Alex                en_US    # hi\n"))

    def test_same_script_both_engines(self):
        say, ssml = smoke.say_text(), smoke.ssml()
        self.assertIn("[[slnc 3000]]", say)
        self.assertIn('<break time="3000ms"/>', ssml)
        for text, _ in smoke.SPEECH:
            self.assertIn(text, say)
            self.assertIn(text, ssml)


if __name__ == "__main__":
    unittest.main()
