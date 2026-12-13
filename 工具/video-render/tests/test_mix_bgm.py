"""mix.py 接 BGM：tmp_path 里合成——三句像人声的音节串（第一、三句每三个音节停 0.2 秒换气，第二句停 0.45 秒），句间各停 2 秒
（模拟章节卡空档）；一声主音效压在第二句里、一声在第二个停顿里；BGM 是 7 秒的噪声铺底（flac），比 18 秒的片子短，要循环。
带 BGM 和不带各混一遍：两个 WAV 相减就是 BGM 那一路（这几段信号碰不到限制线），量它在说话、停顿、换气、主音效处的电平。
deliver.py 找配乐：BGM/ 里 0 个 / 1 个 / 多个音频、--no-bgm、--bgm。
在 工具/video-render 下跑：python -m pytest tests/test_mix_bgm.py -q
"""
import os
import subprocess
import sys
import types
import wave

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import deliver  # noqa: E402
import mix  # noqa: E402

SR = 48000
DUR = 18.0
TALK = [(0.3, 5.0, 0.2), (7.0, 11.5, 0.45), (13.5, 15.5, 0.2)]   # (起, 止, 每三个音节多停几秒换气)
PAUSES = [(5.0, 7.0), (11.5, 13.5)]
SFX = [(10.5, -6.0), (12.3, -6.0)]                               # (起点秒, 增益前峰值 dBFS)
BGM_LEN = 7.0
LEGACY_KEYS = {"voice_lufs", "voice_gain_db", "voice_lufs_after", "sfx_gain_db", "sfx_events", "sfx_in", "sfx_over",
               "sfx_under", "sfx_subtle", "masking", "lufs", "tp_wav", "tp_aac", "limit_db", "duration", "ok"}


def write_wav(path, x):
    x = np.repeat(x[:, None], 2, axis=1) if x.ndim == 1 else x
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).round().astype("<i2").tobytes())


def read_wav(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2) / 32768.0


def voice_like(rng):
    """每个音节 0.22 秒升余弦包络、隔 0.06 秒，每三个音节多停一口气；载波 150 Hz 上下飘的谐波（1/k）加一点噪声"""
    t = np.arange(int(DUR * SR)) / SR
    ph = 2 * np.pi * np.cumsum(150 + 20 * np.sin(2 * np.pi * 0.7 * t)) / SR
    car = sum(np.sin(k * ph) / k for k in range(1, 26)) + 0.05 * rng.standard_normal(t.size)
    env = np.zeros(t.size)
    n = int(0.22 * SR)
    syl = np.sin(np.pi * np.arange(n) / n) ** 2
    for a, b, breath in TALK:
        s, i = a, 0
        while s + 0.22 <= b:
            env[int(s * SR):int(s * SR) + n] = syl
            i += 1
            s += 0.28 + (breath if i % 3 == 0 else 0)
    return car * env


def level(x, t0, t1):
    """x 在 [t0, t1) 秒里的 RMS dB"""
    seg = x[int(round(t0 * SR)):int(round(t1 * SR))]
    return 10 * np.log10(np.mean(seg ** 2) + 1e-20)


def curve(x, t0, t1, win):
    """[t0, t1) 里每 win 秒一个 RMS dB"""
    return np.array([level(x, a, a + win) for a in np.arange(t0, t1 - win / 2, win)])


@pytest.fixture(scope="module")
def mixes(tmp_path_factory):
    d = tmp_path_factory.mktemp("bgm")
    rng = np.random.default_rng(11)
    v = voice_like(rng)
    write_wav(d / "v0.wav", v * 0.1)
    write_wav(d / "voice.wav", v * 0.1 * 10 ** ((-20.0 - mix.measure(str(d / "v0.wav"))["lufs"]) / 20))
    s = np.zeros(int(DUR * SR))
    for t0, pk in SFX:                                     # 0.3 秒指数衰减的噪声，峰值正好是 pk
        n = int(0.3 * SR)
        b = rng.standard_normal(n) * np.exp(-np.arange(n) / (0.06 * SR))
        s[int(t0 * SR):int(t0 * SR) + n] += b / np.abs(b).max() * 10 ** (pk / 20)
    write_wav(d / "sfx.wav", s)
    write_wav(d / "bgm.wav", rng.standard_normal((int(BGM_LEN * SR), 2)) * 0.1)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(d / "bgm.wav"), str(d / "bgm.flac")], check=True)
    plain = mix.mix(str(d / "voice.wav"), str(d / "sfx.wav"), str(d / "plain.wav"), report_md=str(d / "plain.md"))
    withb = mix.mix(str(d / "voice.wav"), str(d / "sfx.wav"), str(d / "bgm-mix.wav"), report_md=str(d / "bgm.md"),
                    bgm=str(d / "bgm.flac"))
    return d, plain, withb, read_wav(d / "bgm-mix.wav") - read_wav(d / "plain.wav")


def test_without_bgm_mix_is_unchanged(mixes):
    """不给 BGM：结果、报告、摘要跟以前一样（没有 bgm 这项、没有「BGM」那一节），输出就是人声 × 增益 + 音效 × 增益；
    给了 BGM 人声、音效的增益和检查结果也不变"""
    d, plain, withb, _ = mixes
    assert set(plain) == LEGACY_KEYS
    assert "BGM" not in (d / "plain.md").read_text(encoding="utf-8")
    assert not any("BGM" in line for line in mix.summary_lines(plain))
    want = read_wav(d / "voice.wav") * 10 ** (plain["voice_gain_db"] / 20) + read_wav(d / "sfx.wav") * 10 ** (plain["sfx_gain_db"] / 20)
    assert np.abs(read_wav(d / "plain.wav") - want).max() <= 2 / 32768
    for k in ("voice_lufs", "voice_gain_db", "voice_lufs_after", "sfx_gain_db", "sfx_events", "masking"):
        assert withb[k] == plain[k]


def test_ducks_under_voice_and_lifts_smoothly_in_long_pause(mixes):
    _, _, _, b = mixes
    talk, pause = level(b, 1.0, 4.6), level(b, 5.9, 6.7)
    assert pause - talk >= 8                                   # 说话时明显压低
    assert abs(level(b, 6.97, 7.0) - talk) <= 1.5              # 下一句开口前就压到底
    rise = curve(b, 4.9, 6.0, 0.1)
    assert np.all(np.diff(rise) > -0.5)                        # 一路往上
    assert ((rise > talk + 1) & (rise < pause - 1)).sum() >= 3  # 慢慢抬，不是一下跳上去
    assert level(b, 12.0, 12.2) - talk >= 8                    # 第二个停顿也抬


def test_breaths_inside_sentences_do_not_pump(mixes):
    """句内 0.2 秒、0.45 秒的换气不抬：一路压着，每 50 ms 的电平都在中位数 ±1.5 dB 里"""
    _, _, _, b = mixes
    for t0, t1 in ((0.8, 4.6), (7.4, 10.3)):
        c = curve(b, t0, t1, 0.05)
        assert c.max() - np.median(c) <= 1.5 and np.median(c) - c.min() <= 1.5


def test_dips_a_little_more_under_main_sfx(mixes):
    _, _, _, b = mixes
    assert -4.5 <= level(b, 10.55, 10.75) - level(b, 7.4, 10.3) <= -1.5


def test_short_bgm_loops_aligned_and_fades(mixes):
    d, _, withb, b = mixes
    bg = withb["bgm"]
    assert bg["passes"] == 4 and len(bg["seams"]) == 3          # 7 秒铺 18 秒：首尾交叉淡化 2.3 秒，接 3 次
    with wave.open(str(d / "bgm-mix.wav")) as w:
        assert w.getnframes() == int(DUR * SR)
    assert 5.6 < bg["seams"][0] < 6.0
    c = curve(b, 5.8, 6.8, 0.05)                               # 第一个接缝在停顿里，完全抬着：接缝处不掉不鼓
    assert c.max() - c.min() <= 1.5
    assert level(b, 0.0, 0.05) <= level(b, 0.6, 0.8) - 6       # 片头淡入
    assert level(b, DUR - 0.05, DUR) <= level(b, 16.5, 16.8) - 20   # 片尾淡出


def test_report_and_targets(mixes):
    d, _, withb, _ = mixes
    bg = withb["bgm"]
    assert withb["ok"] and withb["tp_aac"] <= -1.0 and abs(withb["voice_lufs_after"] - -16.0) <= 1.0
    assert 17 <= bg["margin_db"] <= 23                         # 有人声段比人声低 20 dB 上下
    assert bg["gap_peak_db"] <= mix.BGM_PEAK + 0.1 and bg["duck_db"] >= 8
    inner = [(x["t"], x["t"] + x["dur"]) for x in bg["lifts"] if x["t"] > 0 and x["t"] + x["dur"] < DUR]
    assert len(inner) == len(PAUSES)                            # 只在两个 2 秒停顿抬
    for (a, b), (p0, p1) in zip(inner, PAUSES):
        assert p0 - 0.3 <= a <= p0 + 0.05 and p1 - 0.05 <= b <= p1 + 0.05
    text = (d / "bgm.md").read_text(encoding="utf-8")
    assert "## BGM" in text and "共 4 遍" in text and "无人声段" in text and "有人声段" in text
    assert any(line.startswith("- BGM：bgm.flac") for line in mix.summary_lines(withb))


def test_talk_mask_bridges_pauses_shorter_than_threshold():
    """停不到 0.7 秒的连成一段（不抬），停够 0.7 秒才断开；停顿里一下 30 ms 的咂嘴不算说话"""
    def blocks(*parts):
        return np.concatenate([np.full(int(round(s * 100)), -20.0 if on else -70.0) for s, on in parts])
    assert mix.talk_mask(blocks((1, True), (0.69, False), (1, True))).all()
    m = mix.talk_mask(blocks((1, True), (0.7, False), (1, True)))
    assert m[:100].all() and not m[100:170].any() and m[170:].all()
    m = mix.talk_mask(blocks((1, True), (1.0, False), (0.03, True), (1.0, False), (1, True)))
    assert m[:100].all() and not m[100:303].any() and m[303:].all()


def test_bgm_bed_trims_silence_and_long_tracks():
    rng = np.random.default_rng(3)
    x = np.concatenate([np.zeros((SR // 2, 2)), rng.standard_normal((4 * SR, 2)) * 0.1, np.zeros((SR // 4, 2))]).astype(np.float32)
    bed, used, passes, seams, xf = mix.bgm_bed(x.copy(), 10 * SR)
    assert abs(used - 4.0) < 0.02 and passes == 4 and len(seams) == 3   # 首尾静音去掉再循环
    c = 10 * np.log10(np.mean(bed[SR // 2:-3 * SR].reshape(-1, SR // 10, 2) ** 2, axis=(1, 2)))
    assert c.max() - c.min() <= 1.5                            # 接缝处不掉
    bed, _, passes, seams, _ = mix.bgm_bed(x.copy(), 3 * SR)
    assert bed.shape == (3 * SR, 2) and passes == 1 and not seams
    assert np.abs(bed[:SR // 10]).max() > 0.01                 # 从音乐开始的地方开始，不是那 0.5 秒静音


def test_deliver_picks_bgm_from_folder(tmp_path):
    """deliver.py：没有 BGM/、里面只有别的文件 → 不混；一个音频 → 用它；不止一个 → 停下来让 --bgm 指定；
    --no-bgm 不混；--bgm 指定的优先"""
    def args(bgm=None, no_bgm=False):
        return types.SimpleNamespace(bgm=bgm, no_bgm=no_bgm)
    folder = str(tmp_path)
    assert deliver.pick_bgm(folder, args()) is None
    d = tmp_path / "BGM"
    d.mkdir()
    (d / "说明.txt").write_text("Suno 第 2 版", encoding="utf-8")
    (d / "._配乐.mp3").write_bytes(b"")                         # macOS 拷盘留下的
    assert deliver.pick_bgm(folder, args()) is None
    (d / "配乐.MP3").write_bytes(b"x")
    assert deliver.pick_bgm(folder, args()) == str(d / "配乐.MP3")
    assert deliver.pick_bgm(folder, args(no_bgm=True)) is None
    (d / "备选.m4a").write_bytes(b"x")
    with pytest.raises(SystemExit, match="--bgm"):
        deliver.pick_bgm(folder, args())
    assert deliver.pick_bgm(folder, args(bgm=str(d / "备选.m4a"))) == str(d / "备选.m4a")
    with pytest.raises(SystemExit):
        deliver.pick_bgm(folder, args(bgm=str(tmp_path / "没有.mp3")))
