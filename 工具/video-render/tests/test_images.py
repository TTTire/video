"""换图这条路上会悄悄用错图的几处：同一个编号新旧两个文件、文件名认错编号、原图换了没重新入库、改了东西沿用旧的全片 / 旧帧。
在 工具/video-render 下跑：python -m pytest tests/test_images.py
"""
import os
import sys
import time

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import common  # noqa: E402
import import_photos  # noqa: E402


def img(path, size=(64, 36), color="white"):
    Image.new("RGB", size, color).save(path)


def test_codes_and_duplicates(tmp_path):
    for n in ("S06.jpeg", "S06 新账本.png", "S06new.jpg", "S20A.jpg", "C01 光伏板.png", "#C8A16B.png", "d02.png", "说明.txt"):
        (tmp_path / n).write_bytes(b"x")
    files, dups = common.raw_images(tmp_path, "S")
    assert dups == {"S06": ["S06 新账本.png", "S06.jpeg"]}            # 新旧并存：报出来，不悄悄挑一张
    assert set(files) == {"S06", "S20A"}                              # S06new.jpg 不会被认成 S06N
    assert common.raw_images(tmp_path, "C") == ({"C01": "C01 光伏板.png"}, {})   # #C8A16B 是颜色值
    assert common.raw_images(tmp_path, "D")[0] == {"D02": "d02.png"}
    assert "S06 有 S06 新账本.png、S06.jpeg" in common.duplicate_note(dups)


def test_import_stops_on_duplicates(tmp_path, monkeypatch):
    src = tmp_path / "图片素材"
    src.mkdir()
    img(src / "S06.jpeg", color="black")
    img(src / "S06.png")
    monkeypatch.setattr(import_photos, "ROOT", str(tmp_path / "vr"))
    monkeypatch.setattr(sys, "argv", ["import_photos.py", str(src), "t01"])
    with pytest.raises(SystemExit) as e:
        import_photos.main()
    assert "S06 有 S06.jpeg、S06.png" in str(e.value)
    assert not (tmp_path / "vr" / "public" / "t01" / "photos" / "S06.jpg").exists()


def test_swapped_raw_image_is_noticed_until_reimported(tmp_path, monkeypatch):
    src = tmp_path / "图片素材"
    src.mkdir()
    img(src / "S06.jpeg", color="black")
    monkeypatch.setattr(import_photos, "ROOT", str(tmp_path / "vr"))
    monkeypatch.setattr(sys, "argv", ["import_photos.py", str(src), "t01"])
    import_photos.main()
    out = tmp_path / "vr" / "public" / "t01" / "photos"
    pub = out / "S06.jpg"
    assert not common.source_changed(pub, "S06", src / "S06.jpeg")
    os.remove(src / "S06.jpeg")
    img(src / "S06.png", size=(128, 72))                              # 用户换了一张新图（扩展名也变了）
    assert common.source_changed(pub, "S06", src / "S06.png")
    import_photos.main()
    assert not common.source_changed(pub, "S06", src / "S06.png")
    os.remove(out / "来源.json")                                      # 有 来源.json 之前入的库：退回比修改时间
    assert not common.source_changed(pub, "S06", src / "S06.png")
    later = os.path.getmtime(pub) + 60
    os.utime(src / "S06.png", (later, later))
    assert common.source_changed(pub, "S06", src / "S06.png")


def test_newer_inputs_cover_photo_json_and_images(tmp_path, monkeypatch):
    root = tmp_path / "vr"
    (root / "src" / "t01").mkdir(parents=True)
    (root / "public" / "t01" / "photos").mkdir(parents=True)
    (root / "src" / "t01" / "photo.json").write_text("{}", encoding="utf-8")
    img(root / "public" / "t01" / "photos" / "S06.jpg")
    monkeypatch.setattr(common, "ROOT", str(root))
    old = time.time() - 100
    for p in (root / "src" / "t01" / "photo.json", root / "public" / "t01" / "photos" / "S06.jpg"):
        os.utime(p, (old, old))
    assert common.newer_inputs("t01", old + 10) == []
    img(root / "public" / "t01" / "photos" / "S06.jpg", color="red")  # 换图重新入库
    assert [os.path.basename(p) for p in common.newer_inputs("t01", old + 10)] == ["S06.jpg"]
