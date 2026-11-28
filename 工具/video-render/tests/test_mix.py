"""mix.py 回归：tmp_path 里合成信号——像人声的谐波音节串量到 −23 LUFS、几声已知峰值的音效短促声（其中一声落在一段
低电平铺底上）、一段跟人声一样响的长噪声。人声要抬到 −16 ± 1 LUFS；音效整轨一个增益、主音效峰值中位数对到 −15；
铺底不算音效；那段长噪声报「可能压人声」；AAC 192k 编完真峰值 ≤ −1 dBTP，过不了线就压低限制线重混。
在 工具/video-render 下跑：python -m pytest tests/test_mix.py -q
"""
import os
import sys
import wave

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import mix  # noqa: E402

SR = 48000
VOICE_DUR, SFX_DUR = 20.0, 21.0
QUIET = [(1.0, -31.0), (3.0, -30.0), (5.0, -29.0), (9.5, -28.0), (11.0, -27.0), (15.0, -26.0)]   # (起点秒, 增益前峰值 dBFS)
LOUD = (7.0, 8.0)                                                                                # 跟人声一样响的长噪声
BED = (12.0, 19.0)                                                                               # 低电平铺底


def write_wav(path, x):
    x = np.repeat(x[:, None], 2, axis=1) if x.ndim == 1 else x
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).round().astype("<i2").tobytes())


def voice_like(rng):
    """一句 4–5 秒、句间停 0.8 秒；每个音节 0.22 秒升余弦包络、隔 0.06 秒；载波 150 Hz 上下飘的谐波（1/k）加一点噪声"""
    t = np.arange(int(VOICE_DUR * SR)) / SR
    f0 = 150 + 20 * np.sin(2 * np.pi * 0.7 * t)
    ph = 2 * np.pi * np.cumsum(f0) / SR
    car = sum(np.sin(k * ph) / k for k in range(1, 26)) + 0.05 * rng.standard_normal(t.size)
    env = np.zeros(t.size)
    syl = np.sin(np.pi * np.arange(int(0.22 * SR)) / int(0.22 * SR)) ** 2
    s = 0.5
    while s < VOICE_DUR - 1.0:
        end = min(s + 4.5, VOICE_DUR - 0.5)
        a = s
        while a + 0.22 < end:
            i = int(a * SR)
            env[i:i + syl.size] = syl
            a += 0.28
        s = end + 0.8
    return car * env


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    d = tmp_path_factory.mktemp("mix")
    rng = np.random.default_rng(7)

    v = voice_like(rng)
    write_wav(d / "v0.wav", v * 0.1)
    v *= 0.1 * 10 ** ((-23.0 - mix.measure(str(d / "v0.wav"))["lufs"]) / 20)
    write_wav(d / "voice.wav", v)

    s = np.zeros(int(SFX_DUR * SR))
    for t0, pk in QUIET:                                   # 0.3 秒指数衰减的噪声，峰值正好是 pk
        n = int(0.3 * SR)
        b = rng.standard_normal(n) * np.exp(-np.arange(n) / (0.06 * SR))
        s[int(t0 * SR):int(t0 * SR) + n] += b / np.abs(b).max() * 10 ** (pk / 20)
    a, b = (int(x * SR) for x in LOUD)                     # 增益前约 −27 LUFS，增益 +13 后跟人声差不多响
    fade = np.minimum(1, np.minimum(np.arange(b - a), np.arange(b - a)[::-1]) / (0.02 * SR))
    s[a:b] += rng.standard_normal(b - a) * fade * 10 ** (-30 / 20)
    a, b = (int(x * SR) for x in BED)                      # 铺底 RMS −72 dB，首尾淡 0.8 秒
    fade = np.minimum(1, np.minimum(np.arange(b - a), np.arange(b - a)[::-1]) / (0.8 * SR))
    s[a:b] += rng.standard_normal(b - a) * fade * 10 ** (-72 / 20)
    write_wav(d / "sfx.wav", s)

    out = d / "mix.wav"
    r = mix.mix(str(d / "voice.wav"), str(d / "sfx.wav"), str(out), report_md=str(d / "mix.md"))
    return r, d


def test_voice_lifted_to_target(result):
    r, _ = result
    assert abs(r["voice_lufs"] - -23.0) <= 0.3
    assert abs(r["voice_gain_db"] - 7.0) <= 0.4
    assert abs(r["voice_lufs_after"] - -16.0) <= 1.0


def test_sfx_one_gain_median_minus_15(result):
    r, _ = result
    peaks = [e["peak_db"] for e in r["sfx_events"]]
    assert len(peaks) == len(QUIET) + 1                    # 铺底本身不算一处
    assert abs(r["sfx_gain_db"] - 13.0) <= 0.2
    assert abs(float(np.median(peaks)) - -15.0) <= 0.3
    assert (r["sfx_in"], r["sfx_over"], r["sfx_under"]) == (len(QUIET), 1, 0)
    for (t0, pk), e in zip(QUIET, [e for e in r["sfx_events"] if abs(e["t"] - LOUD[0]) > 0.5]):
        assert abs(e["t"] - t0) <= 0.05 and abs(e["peak_db"] - (pk + r["sfx_gain_db"])) <= 0.4


def test_loud_burst_reported_as_masking(result):
    r, _ = result
    assert any(m["t"] <= LOUD[1] and m["t"] + m["dur"] >= LOUD[0] for m in r["masking"])
    assert all(m["t"] <= LOUD[1] and m["t"] + m["dur"] >= LOUD[0] for m in r["masking"])   # 短促声不该报


def test_true_peak_and_output(result):
    r, d = result
    assert r["tp_aac"] <= -1.0 and r["tp_wav"] <= -1.0
    assert r["ok"]
    with wave.open(str(d / "mix.wav")) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (SR, 2, 2)
        assert w.getnframes() == int(SFX_DUR * SR)
    m = mix.measure(str(d / "mix.wav"))
    assert set(m) == {"lufs", "tp", "duration"} and abs(m["duration"] - SFX_DUR) < 0.01
    assert "可能压人声" in (d / "mix.md").read_text(encoding="utf-8")


def test_pick_gain_spread_wider_than_range():
    """各条差出 6 dB 以上时取落进范围最多的增益（中位数规则 −0.75 dB 只有 4 处在范围，+0.1 dB 有 5 处）"""
    assert mix.pick_gain([-12.5, -12.5, -12.5, -16.0, -18.1, -20.7]) == 0.1
    assert mix.pick_gain([-30.0, -28.0, -26.0]) == 13.0
    assert mix.pick_gain([]) == 0.0


def test_limiter_tightens_until_aac_passes(result, monkeypatch):
    """AAC 真峰值没过线就把限制线压低重混：上限临时改成 −4 dBTP（限制线 −2.5 起步时这段混音编完约 −2.4 dBTP）"""
    _, d = result
    monkeypatch.setattr(mix, "TP_MAX", -4.0)
    r = mix.mix(str(d / "voice.wav"), str(d / "sfx.wav"), str(d / "mix2.wav"))
    assert r["limit_db"] < mix.LIMIT0 and r["tp_aac"] <= -4.0 and r["ok"]
