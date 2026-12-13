"""混音：人声（审核通过的粗剪）+ 音效轨（render_seq.py 渲的全片的音轨：音效 + 环境声，出镜层静音）+ BGM（可选）→ 一条
48 kHz 立体声 16 位 PCM WAV，长度 = 片长。deliver.py 再把它编成 AAC 192k 合进成片。

用法（在 工具/video-render 下）：
  python scripts/mix.py <人声来源> <音效来源> <输出.wav> [--duration 秒] [--report 报告.md] [--bgm 配乐] [--bgm-db dB]
  人声来源    粗剪审核通过.mp4（或抽好的 wav）
  音效来源    out/<期>-full.mp4
  --duration  片长，默认取音效来源的画面时长（没有画面取音轨时长）；人声短了补静音、长了截掉
  --report    响度报告写到哪（markdown）；不写只在终端打印摘要
  --bgm       配乐（Suno 出的纯器乐；mp3 / wav / m4a / flac，ffmpeg 解得开的都行）：有人声处自动压低，停顿和换章处抬起，
              方法见下面「BGM」。不给就不混，跟没有这个参数时一模一样
  --bgm-db    BGM 整体再加减几 dB，默认 0：听着配乐偏大给 -2、偏小给 2，人声和音效不动
不合格（人声不在 −16 ± 1 LUFS、成片整体低于 −17，或 AAC 真峰值超过 −1 dBTP）时 WAV 照样写出，退出码 1。

数值出自用户《视频配乐与音效生产 SOP》第五节：
  人声  整体 −16 LUFS-I（±1 LU）：ebur128 量一遍，乘一个线性增益。
  音效  整轨一个增益，让主音效峰值（采样峰值）落在 −18 ~ −12 dBFS。先按峰值中位数对到 −15 算；挪一点能让更多主音效
        落进范围，就在落进最多的增益里取离「中位数 −15」最近的。各条音效本身差出 6 dB 以上时一个增益装不下，报告列出
        超出 / 偏小的位置，回 photo.json 调那一条的 vol。音效库入库时短促的音效都按峰值对齐到 −3 dBFS（import_sfx.py），
        各处的差别只剩 vol：AI07 整轨 −3.0 dB，44 处全在范围里（库按响度对齐时同类版本峰值差 8 dB，只能放进 43 处）。
  成片  AAC 192k 编完真峰值 ≤ −1 dBTP：先用采样峰值限制器压到 −2.5 dBFS（AAC 过冲约 1 dB，见 工具/aroll-prep/README.md；
        AI07 手混的成片也压在 −2.5，编完 −1.8 dBTP），再照交付的编法真编一遍临时 AAC 量真峰值；超了把限制线再压低重混，
        最多 3 遍。ffmpeg 的 AAC 编码是确定的：deliver.py 用同样的 -c:a aac -b:a 192k -ar 48000 编这个 WAV，量出来就是这个数。

主音效怎么找（音效轨 10 ms 一块算 RMS）：
  底噪线：左右各看 3 秒，有声的块（比全轨最响的块低不到 50 dB）占满 90% 的那一侧取中位数，两侧都满取低的；
  两侧都不满就是没有铺底（音效之间是静音）。所以环境声铺底本身、铺底的淡入都不算音效。
  音效：从静音里冒出来、或高出底噪线 18 dB 以上的块触发一处（音效库三条环境声逐块比底噪线最多高 14.9 dB，留 3 dB），
  往两边延到落回底噪线 +6 dB 或静音为止；前后相隔 ≤ 0.3 秒的并成一处（连续打字、紧挨着的两声算一处，取最响的峰值）。
  比主音效峰值上四分位低 20 dB 以上的算点缀，不进范围统计，报告里只写处数。
  AI07 验证：拿音效库逐条做模板匹配，找出 47 次放置；检测出 44 处，差的 3 处都是紧挨着的两声并成了一处，没漏、没多，
  每处峰值和其中最响那声差不到 0.3 dB。给 AI07 叠上三段环境声（vol 0.2，跟 engine.tsx 一样）后还是这 44 处
  （一声慢起的 whoosh 开头被铺底盖住，起点晚 0.4 秒）。

可能压人声：人声在说话（瞬时响度 ≥ −26 LUFS，即目标 −10 LU，同 BS.1770 的相对门限）时，音效的瞬时响度
  （momentary，400 ms 窗）离人声不到 3 dB 或比人声响；相隔 ≤ 0.2 秒的并成一段。
  用瞬时不用短时（3 秒窗）：音效多是 0.2–1.6 秒的短声，3 秒窗把一声 0.3 秒的 pop 摊薄约 10 dB。
  AI07 用短时一处都标不出来，用瞬时标出 3 处，都是揭晓点的重音效压在句子里：open「被董事会请了回来」的 impact、price 的 +30% 砸入、keyrisk「关键人风险」的 impact。

BGM（--bgm 给了才混；数值的依据见 工具/video-broll-maker/references/audio-mix.md「BGM」）：
  铺底  解成 48 kHz 立体声浮点，去掉首尾静音（10 ms 块 RMS 低于 −60 dBFS）。比片长：截到片长；比片短：首尾交叉淡化 3 秒
        （等功率：前后两遍是不相关的音乐，接缝处响度不掉）一遍遍接上铺满，报告写共几遍、接缝在哪。片头淡入 0.4 秒、片尾淡出 2.5 秒。
  哪里有人声  人声 10 ms 一块算 RMS，增益后不低于 −42 dBFS（目标 −16 再低 26 dB）的块算有声；中间停不到 0.7 秒的连成一段：
        句内气口、词间停顿都压着不抬，不会一字一抽；一段里有声的块加起来不到 0.1 秒的不算（咂嘴、碰麦）。
  两档增益  无人声段：铺底整体响度对到 −21 LUFS（−22 ~ −20 的中间）；没压到底的地方采样峰值会超过 −12 dBFS（SOP 无人声段
        −16 ~ −12 的上沿）就整档往下压。有人声段：对到 −36 LUFS，比人声低 20 dB（口播常用 18 ~ 22 dB）。两档之差就是压低量，
        峰值没封顶时 15 dB。主音效（上面找出来的那批，不含点缀）响的时候再降 3 dB。--bgm-db 最后加在两档上。
  起落  离线混音看得到后面：开口前 0.05 秒压到底，往下压用 0.12 秒；说完停 0.15 秒（尾音）再抬，抬起来用 0.6 秒；都是 dB 上的
        升余弦。停顿不到 0.05 + 0.12 + 0.15 + 0.6 ≈ 0.9 秒抬不满，抬多少跟停多久走。主音效那 3 dB：提前 0.02 秒、用 0.05 秒降，
        完了停 0.05 秒、用 0.3 秒回来。
  报告  无人声段（完全抬起来、不在淡入淡出里的块接起来量）的采样峰值和响度，配乐自己在这几处比整首轻 / 响多少；有人声段（完全
        压着、人声在说话的 400 ms 窗）BGM 的响度、比人声低多少、平均压低多少；抬起来的位置，对着听。
  EP13 验证（7 分 27 秒，配 172 秒的 After Hours Ledger）：循环 3 遍；≥ 0.7 秒的停顿只有三张章节卡（各 1.2 秒），0.6 ~ 0.7 秒的
        5 处不抬；有人声段 BGM −36.1 LUFS、比人声低 20.2 dB，平均压低 15.2 dB；成片 −16.1 LUFS-I、AAC −2.2 dBTP，和不混 BGM 一样。
        不给 --bgm 时输出的 WAV 和接 BGM 之前的 mix.py 逐字节一样。
"""
import argparse, json, os, re, subprocess, sys, tempfile, time

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import write_text  # noqa: E402

SR = 48000
VOICE_I, VOICE_TOL = -16.0, 1.0                # 人声整体响度目标 LUFS-I、允许误差 LU
SFX_LO, SFX_HI, SFX_AIM = -18.0, -12.0, -15.0  # 主音效峰值范围、中位数对齐点 dBFS
TP_MAX = -1.0                                  # AAC 192k 编完的真峰值上限 dBTP
LIMIT0 = -2.5                                  # 限制线起点 dBFS（采样峰值）
MASK_DB = 3.0                                  # 音效离人声不到几 dB 算可能压人声
ACTIVE_LU = 10.0                               # 人声瞬时响度比目标低不到几 LU 算在说话

BLOCK = 480        # 音效检测一块 10 ms
BED_WIN = 300      # 底噪线左右各看 3 秒（块数）
BED_FULL = 0.9     # 一侧有声的块占到 90% 才算有铺底
FLOOR_DB = 50.0    # 比全轨最响的块低 50 dB 以下当静音
TRIG_DB = 18.0     # 高出底噪线多少 dB 触发一处音效
KEEP_DB = 6.0      # 往两边延到落回底噪线 +6 dB
MERGE = 30         # 相隔 ≤ 0.3 秒（块数）并成一处
SUBTLE_DB = 20.0   # 比主音效峰值上四分位低这么多算点缀

# BGM（--bgm 给了才混，方法见文件头「BGM」）
BGM_LUFS = -21.0                  # 无人声段：铺底整体响度对到这里
BGM_PEAK = -12.0                  # 无人声段采样峰值上限 dBFS
BGM_TALK = VOICE_I - 20.0         # 有人声段：比人声低 20 dB
SFX_DIP = 3.0                     # 主音效响的时候再降几 dB
TALK_DB = 26.0                    # 人声 10 ms 块的 RMS 比目标低不到几 dB 算有声
PAUSE = 0.7                       # 停顿不到几秒不抬
MIN_TALK = 0.1                    # 一段里有声的块加起来不到几秒不算
LEAD, ATTACK = 0.05, 0.12         # 开口前几秒压到底、往下压用几秒
HOLD, RELEASE = 0.15, 0.6         # 说完停几秒再抬、抬起来用几秒
SFX_LEAD, SFX_ATTACK, SFX_HOLD, SFX_RELEASE = 0.02, 0.05, 0.05, 0.3
FADE_IN, FADE_OUT = 0.4, 2.5      # 片头淡入、片尾淡出（秒）
XFADE = 3.0                       # BGM 比片短时首尾交叉淡化几秒
SILENCE_DB = -60.0                # BGM 首尾 10 ms 块 RMS 低于这个算静音


def _ffmpeg(args):
    """跑 ffmpeg，返回 (stdout 字节, stderr 文本)；失败抛 RuntimeError 带 stderr 末尾"""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], capture_output=True)
    err = r.stderr.decode("utf-8", "replace")
    if r.returncode:
        raise RuntimeError("ffmpeg 失败：" + err.strip()[-800:])
    return r.stdout, err


def _duration(path, kind="audio"):
    """kind="video"：有画面取画面时长，否则取音轨时长；没有音轨报错"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration:format=duration",
                        "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"读不了 {path}：{r.stderr.strip()}")
    info = json.loads(r.stdout)
    streams = info.get("streams", [])
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise RuntimeError(f"{path} 没有音轨")
    for want in (["video", "audio"] if kind == "video" else ["audio"]):
        for s in streams:
            if s.get("codec_type") == want and s.get("duration") not in (None, "N/A"):
                return float(s["duration"])
    return float(info["format"]["duration"])


def _summary(err, name):
    """ebur128@name 结束时打印的汇总 → (整体响度 LUFS, 峰值 dB)；没开峰值的那项是 None"""
    m = re.search(rf"\[ebur128@{name} @ [^\]]*\] Summary:(.*?)(?=\n\[|\Z)", err, re.S)
    if not m:
        raise RuntimeError(f"ebur128 没出汇总：{err.strip()[-500:]}")
    i = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", m.group(1))
    pk = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", m.group(1))
    return (float(i.group(1)) if i else None), (float(pk.group(1)) if pk else None)


def _momentary(stdout):
    """ametadata 打出来的 lavfi.r128.M：每 100 ms 一个，第 k 个的窗是 [0.1k − 0.3, 0.1k + 0.1] 秒"""
    m = np.array([float(v) for v in re.findall(rb"lavfi\.r128\.M=(\S+)", stdout)])
    return np.nan_to_num(m, nan=-200.0, neginf=-200.0)


def _prep(n):
    """两路共用的前处理：48 kHz 立体声浮点，补静音 / 截到 n 个采样"""
    return f"aresample={SR},aformat=sample_fmts=flt:channel_layouts=stereo,apad=whole_len={n},atrim=end_sample={n}"


R128 = "ebur128@{}=metadata=1,ametadata=mode=print:file=-"


def measure(path):
    """任意媒体文件第一条音轨的整体响度 LUFS-I、真峰值 dBTP、音轨时长（秒）"""
    _, err = _ffmpeg(["-i", path, "-map", "0:a:0", "-af", "ebur128@m=peak=true:framelog=verbose", "-f", "null", "-"])
    lufs, tp = _summary(err, "m")
    return {"lufs": lufs, "tp": tp, "duration": _duration(path)}


def _runs(mask, gap=0):
    """布尔序列里为真的段 → [(起, 止)]（止不含），相隔 ≤ gap 的并起来"""
    m = np.concatenate([[False], mask, [False]])
    d = np.flatnonzero(m[1:] != m[:-1])
    out = []
    for a, b in zip(d[::2], d[1::2]):
        if out and a - out[-1][1] <= gap:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(int(a), int(b)) for a, b in out]


def _blocks(x):
    """n×2 浮点 → 每 10 ms 一块的 (RMS dBFS, 采样峰值)；尾巴不满一块的不算"""
    nb = len(x) // BLOCK
    xb = x[:nb * BLOCK].reshape(nb, BLOCK * 2)
    e = 10 * np.log10(np.maximum(np.einsum("ij,ij->i", xb, xb, dtype=np.float64) / (BLOCK * 2), 1e-20))
    return e, np.maximum(xb.max(axis=1), -xb.min(axis=1))


def find_events(x):
    """音效轨（n×2 浮点）里一处处离散的音效 → [(起点秒, 采样峰值 dBFS, 终点秒)]，增益前；环境声铺底不算（方法见文件头）"""
    nb = len(x) // BLOCK
    if not nb:
        return []
    e, peak = _blocks(x)
    e = e.astype(np.float32)
    if e.max() < -100:
        return []
    floor = float(e.max()) - FLOOR_DB
    pad = np.full(BED_WIN, -200, np.float32)
    med = np.median(sliding_window_view(np.concatenate([pad, e, pad]), BED_WIN), axis=1)
    cs = np.concatenate([[0], np.cumsum(np.concatenate([np.zeros(BED_WIN), e > floor, np.zeros(BED_WIN)]))])
    full = (cs[BED_WIN:] - cs[:-BED_WIN]) / BED_WIN >= BED_FULL
    left = np.arange(nb)                   # 第 k 块左边 3 秒窗的下标（补过头的序列里）
    right = left + BED_WIN + 1             # 右边 3 秒窗
    bed = np.minimum(np.where(full[left], med[left], np.inf), np.where(full[right], med[right], np.inf))
    bed = np.where(np.isfinite(bed), bed, -np.inf)
    trig = e >= np.maximum(bed, floor) + TRIG_DB
    keep = (e > floor) & (e >= bed + KEEP_DB)
    out = []
    for a, b in _runs(keep):
        if not trig[a:b].any():
            continue
        if out and a - out[-1][1] <= MERGE:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a * BLOCK / SR, 20 * float(np.log10(max(float(peak[a:b].max()), 1e-10))), b * BLOCK / SR) for a, b in out]


def pick_gain(peaks):
    """主音效峰值（增益前 dBFS）→ 整轨增益 dB：落进 −18 ~ −12 的最多，其中离「中位数对到 −15」最近的；0.1 dB 一档"""
    p = np.asarray(peaks, float)
    if not p.size:
        return 0.0
    g0 = SFX_AIM - float(np.median(p))
    lo, hi = int(np.floor((SFX_LO - p.max()) * 10)) - 1, int(np.ceil((SFX_HI - p.min()) * 10)) + 1
    grid = np.union1d(np.arange(lo, hi + 1) / 10, [round(g0, 1)])
    r = np.round(p[None, :] + grid[:, None], 1)
    n_in = ((r >= SFX_LO) & (r <= SFX_HI)).sum(axis=1)
    cand = grid[n_in == n_in.max()]
    return round(float(cand[np.argmin(np.abs(cand - g0))]), 1)


def find_masking(vm, sm, dur):
    """增益后的人声 / 音效瞬时响度（每 100 ms 一个）→ 可能压人声的段 [{"t", "dur", "gap_db"}]，gap_db = 段内人声减音效最小值"""
    k = min(len(vm), len(sm))
    vm, sm = vm[:k], sm[:k]
    hit = (vm >= VOICE_I - ACTIVE_LU) & (sm >= vm - MASK_DB)
    out = []
    for a, b in _runs(hit, gap=2):
        t0, t1 = max(0.0, 0.1 * a - 0.3), min(dur, 0.1 * (b - 1) + 0.1)
        gap = float((vm[a:b] - sm[a:b])[hit[a:b]].min())
        out.append({"t": round(t0, 1), "dur": round(t1 - t0, 1), "gap_db": round(gap, 1)})
    return out


def _gated(m):
    """一组 400 ms 窗的瞬时响度 LUFS → 照 BS.1770 的门限（绝对 −70、相对 −10 LU）算的整体响度；没有窗过门限 → None"""
    m = np.asarray(m, float)
    m = m[m > -70]
    if not m.size:
        return None
    z = 10 ** ((m + 0.691) / 10)
    z = z[m > 10 * np.log10(z.mean()) - 0.691 - 10]
    return float(10 * np.log10(z.mean()) - 0.691)


def _r128_raw(path):
    """48 kHz 立体声浮点裸数据 → (整体响度 LUFS，几乎没声音是 None, 瞬时响度序列)"""
    out, err = _ffmpeg(["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", path, "-af", R128.format("b"), "-f", "null", "-"])
    lufs = _summary(err, "b")[0]
    return (lufs if lufs is not None and lufs > -70 else None), _momentary(out)


def talk_mask(db):
    """人声每 10 ms 块的 RMS（dBFS，增益后）→ 每块在不在说话：不低于目标 TALK_DB 的算有声，中间停不到 PAUSE 秒的连成一段，
    一段里有声的块加起来不到 MIN_TALK 秒的不算"""
    act = np.asarray(db) >= VOICE_I - TALK_DB
    out = np.zeros(len(act), bool)
    for a, b in _runs(act, gap=int(round(PAUSE * SR / BLOCK)) - 1):
        if act[a:b].sum() * BLOCK >= MIN_TALK * SR:
            out[a:b] = True
    return out


def _ramp(s, w):
    """离边 s 秒 → 升余弦 1 ~ 0：s ≤ 0 是 1，s ≥ w 是 0"""
    return 0.5 + 0.5 * np.cos(np.pi * np.clip(s / w, 0, 1))


def envelope(on, lead, attack, hold, release):
    """10 ms 一块的真假序列 → 每块 0 ~ 1：真的块和它前 lead 秒、后 hold 秒是 1，再往前 attack 秒、往后 release 秒升余弦落到 0"""
    on = np.asarray(on, bool)
    idx = np.arange(len(on))
    last = np.maximum.accumulate(np.where(on, idx, -10 ** 9))               # 往前最近一个真的块
    nxt = np.minimum.accumulate(np.where(on, idx, 10 ** 9)[::-1])[::-1]     # 往后最近一个
    blk = BLOCK / SR
    return np.maximum(_ramp((idx - last) * blk - hold, release), _ramp((nxt - idx) * blk - lead, attack))


def _fade_in(k):
    """k 个采样的升余弦淡入 0 → 1"""
    return (0.5 - 0.5 * np.cos(np.pi * (np.arange(k) + 0.5) / k)).astype(np.float32)


def _fade_len(n):
    """片长 n 个采样 → (片头淡入, 片尾淡出) 各几个采样；片子太短时各不超过 n / 4"""
    return min(int(FADE_IN * SR), n // 4), min(int(FADE_OUT * SR), n // 4)


def bgm_bed(x, n):
    """解出来的 BGM（m×2 浮点）→ (片长 n 的铺底, 去掉首尾静音后几秒, 共几遍, 接缝在哪几秒, 交叉淡化几秒)：比片长就截掉，
    比片短就首尾交叉淡化（等功率）一遍遍接上；再做片头淡入、片尾淡出"""
    e, _ = _blocks(x)
    loud = np.flatnonzero(e >= SILENCE_DB)
    if not loud.size:
        raise RuntimeError("BGM 几乎没有声音")
    x = x[loud[0] * BLOCK:(loud[-1] + 1) * BLOCK]
    m, passes, seams, xf = len(x), 1, [], 0
    if m >= n:
        bed = x[:n]
    else:
        xf = int(min(XFADE, m / SR / 3) * SR)
        step = m - xf
        passes = 1 + -(-(n - m) // step)
        up = np.sin(np.pi / 2 * (np.arange(xf) + 0.5) / xf).astype(np.float32)[:, None]   # 等功率：up² + down² = 1
        down = up[::-1]
        bed = np.empty((n, 2), np.float32)
        for j in range(passes):
            s = j * step
            k = min(m, n - s)
            bed[s:s + k] = x[:k]
            if j:                                   # 和上一遍的尾巴（x[step:]）交叉淡化
                c = min(xf, k)
                bed[s:s + c] = x[step:step + c] * down[:c] + x[:c] * up[:c]
                seams.append((s + xf / 2) / SR)
    fi, fo = _fade_len(n)
    bed[:fi] *= _fade_in(fi)[:, None]
    bed[n - fo:] *= _fade_in(fo)[::-1, None]
    return bed, m / SR, passes, seams, xf / SR


def _upsample(g, n):
    """每 10 ms 块一个值（记在块头）→ 每个采样一个，块和块之间线性插值；最后不满一块的跟着最后一个值"""
    nb = -(-n // BLOCK)
    g = np.asarray(g, np.float32)
    g = np.concatenate([g[:nb + 1], np.full(nb + 1 - min(len(g), nb + 1), g[-1], np.float32)])
    out = np.empty((nb, BLOCK), np.float32)
    out[:] = np.arange(BLOCK, dtype=np.float32) / BLOCK
    out *= (g[1:] - g[:-1])[:, None]
    out += g[:-1, None]
    return out.reshape(-1)[:n]


def _gap_lufs(x, gap, tmp):
    """x 里 gap 那些 10 ms 块接起来的响度 LUFS；没有这样的块 → None。不到 2 秒就首尾相接重复几遍再量：
    积分响度是均方，重复不改它，只是凑够 400 ms 的窗"""
    if not gap.any():
        return None
    seg = x[:len(gap) * BLOCK].reshape(len(gap), BLOCK, 2)[gap].reshape(-1, 2)
    path = os.path.join(tmp, "gap.f32")
    np.tile(seg, (-(-2 * SR // len(seg)), 1)).tofile(path)
    return _r128_raw(path)[0]


def _bgm(path, bgm_db, n, talk, vm, spans, raw, tmp):
    """BGM → 铺底、两档增益、人声处压低、主音效处再降，写成 48 kHz 立体声浮点裸数据 raw（_render 的第三路）；返回报告用的数。
    talk 每 10 ms 块在不在说话（talk_mask），vm 增益后的人声瞬时响度，spans 主音效 [(起, 止) 秒]"""
    orig = _duration(path)
    _ffmpeg(["-t", f"{n / SR + 60:.3f}", "-i", path, "-map", "0:a:0",
             "-af", f"aresample={SR},aformat=sample_fmts=flt:channel_layouts=stereo", "-f", "f32le", "-y", raw])
    bed, used, passes, seams, xf = bgm_bed(np.fromfile(raw, np.float32).reshape(-1, 2), n)
    bed.tofile(raw)
    bed_lufs = _r128_raw(raw)[0]
    if bed_lufs is None or bed_lufs < -60:
        raise RuntimeError(f"BGM 几乎没有声音（{bed_lufs} LUFS）：{path}")

    nb = len(talk)
    env_v = envelope(talk, LEAD, ATTACK, HOLD, RELEASE)
    hit = np.zeros(nb, bool)
    for t0, t1 in spans:
        hit[int(round(t0 * SR / BLOCK)):int(round(t1 * SR / BLOCK))] = True
    env_s = envelope(hit, SFX_LEAD, SFX_ATTACK, SFX_HOLD, SFX_RELEASE)
    g_gap, g_talk = BGM_LUFS - bed_lufs, BGM_TALK - bed_lufs
    up = env_v < 1                                     # 没压到底的块：铺底峰值 + 这块的增益（两档按 env_v 插）不超过 BGM_PEAK
    _, pk = _blocks(bed)
    cap = (BGM_PEAK - 20 * np.log10(np.maximum(pk[up], 1e-10)) - g_talk * env_v[up]) / (1 - env_v[up])
    capped = bool(cap.size) and float(cap.min()) < g_gap
    if capped:
        g_gap = float(cap.min())
    g_talk = min(g_talk, g_gap)
    fi, fo = _fade_len(n)
    gap = env_v == 0                                   # 无人声段：完全抬起来、不在片头片尾淡入淡出里的块
    gap[:(fi + BLOCK - 1) // BLOCK] = False
    gap[nb - (fo + BLOCK - 1) // BLOCK:] = False
    gap_music = _gap_lufs(bed, gap, tmp)               # 配乐自己在这几处多响（增益前）
    gdb = g_gap + bgm_db - (g_gap - g_talk) * env_v - SFX_DIP * env_s
    bed *= _upsample(10 ** (gdb / 20), n)[:, None]
    bed.tofile(raw)
    bm = _r128_raw(raw)[1]

    _, spk = _blocks(bed)
    gap_peak = 20 * np.log10(max(float(spk[gap].max()), 1e-10)) if gap.any() else None
    gap_lufs = _gap_lufs(bed, gap, tmp)
    # 有人声段：整个 400 ms 窗都压到底、人声在说话的瞬时响度窗
    hop = SR // 10 // BLOCK                                            # 瞬时响度 100 ms 一个 = 10 块
    k = np.arange(min(len(vm), len(bm)))
    lo, hi = (k - 3) * hop, (k + 1) * hop                              # 第 k 个窗 [0.1k − 0.3, 0.1k + 0.1] 秒
    down = env_v >= 1
    cs = np.concatenate([[0], np.cumsum(down)])
    ok = (lo >= 0) & (hi <= nb)
    win = np.zeros(len(k), bool)
    win[ok] = cs[hi[ok]] - cs[lo[ok]] == 4 * hop
    v, m = vm[:len(k)], bm[:len(k)]
    sel = win & (v >= VOICE_I - ACTIVE_LU)
    talk_lufs, voice_talk = _gated(m[sel]), _gated(v[sel])
    blk = BLOCK / SR
    return {"path": path, "orig_s": orig, "used_s": used, "passes": passes, "seams": seams, "xfade_s": xf,
            "fade_in_s": fi / SR, "fade_out_s": fo / SR, "bed_lufs": bed_lufs, "capped": capped, "bgm_db": bgm_db,
            "gain_gap_db": g_gap + bgm_db, "gain_talk_db": g_talk + bgm_db,
            "gap_s": float(gap.sum()) * blk, "gap_peak_db": gap_peak, "gap_lufs": gap_lufs,
            "gap_music_db": None if gap_music is None else gap_music - bed_lufs,
            "talk_s": float(down.sum()) * blk, "talk_lufs": talk_lufs,
            "margin_db": None if talk_lufs is None or voice_talk is None else voice_talk - talk_lufs,
            "margin_p5_db": float(np.percentile(v[sel] - m[sel], 5)) if sel.any() else None,
            "duck_db": float(np.mean(g_gap + bgm_db - gdb[down])) if down.any() else None,
            "lifts": [{"t": round(a * blk, 2), "dur": round((b - a) * blk, 2)} for a, b in _runs(~talk)]}


def _render(voice, raw, n, gv, gs, limit_db, wav, bgm=None):
    """混一遍写 wav → (增益后人声整体响度, 限制前采样峰值)；bgm 是压好的 BGM 裸数据（48 kHz 立体声浮点），给了就作第三路混进去"""
    mixer = "[v][s][2:a]amix=inputs=3" if bgm else "[v][s]amix=inputs=2"
    graph = (f"[0:a:0]{_prep(n)},volume={gv:.2f}dB,asplit[v][vm];[vm]ebur128@v=framelog=verbose,anullsink;"
             f"[1:a]volume={gs:.2f}dB[s];"
             f"{mixer}:normalize=0:duration=longest,asplit[m][mm];"
             f"[mm]ebur128@pre=peak=sample:framelog=verbose,anullsink;"
             f"[m]alimiter=limit={10 ** (limit_db / 20):.4f}:attack=5:release=50:level=false:latency=true,"
             f"apad=whole_len={n},atrim=end_sample={n}[out]")
    args = ["-i", voice, "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", raw]
    if bgm:
        args += ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", bgm]
    _, err = _ffmpeg(args + ["-filter_complex", graph, "-map", "[out]", "-c:a", "pcm_s16le", "-f", "wav", "-y", wav])
    return _summary(err, "v")[0], _summary(err, "pre")[1]


def _aac_tp(wav, tmp):
    """照交付的编法（AAC 192k 48 kHz）编一遍临时文件，量真峰值"""
    m4a = os.path.join(tmp, "check.m4a")
    _ffmpeg(["-i", wav, "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-y", m4a])
    return measure(m4a)["tp"]


def _mmss(t):
    t = round(t, 1)
    return f"{int(t // 60):02d}:{t - 60 * int(t // 60):04.1f}"


def _num(v, unit):
    return "量不出（太短）" if v is None else f"{v:.1f} {unit}"


def mix(voice, sfx, out_wav, duration=None, report_md=None, bgm=None, bgm_db=0.0):
    """混音主流程。report_md 给了就写响度报告；bgm 给了就把配乐压低后混进去，bgm_db 是它整体再加减的 dB。返回：
      voice_lufs / voice_gain_db / voice_lufs_after  人声原响度 LUFS-I、增益 dB、增益后响度（限制器前）
      sfx_gain_db  音效整轨增益；sfx_events  主音效 [{"t": 起点秒, "peak_db": 增益后采样峰值}]
      sfx_in / sfx_over / sfx_under  在 −18 ~ −12 里 / 超出 / 偏小的处数；sfx_subtle  点缀处数（不在 sfx_events 里）
      masking  可能压人声 [{"t": 起点秒, "dur": 秒, "gap_db": 段内人声减音效的最小值}]
      lufs / tp_wav / tp_aac  成片整体响度、WAV 真峰值、AAC 192k 编完的真峰值；limit_db  用的限制线；duration  片长
      bgm  给了 bgm 才有：铺法、两档增益、无人声段 / 有人声段实测、抬起来的位置（_bgm 返回的）
      ok  人声增益后在 −16 ± 1、成片整体不低于 −17（限制器压掉太多人声就到不了）、tp_aac ≤ −1"""
    t_start = time.time()
    voice, sfx, out_wav = os.fspath(voice), os.fspath(sfx), os.fspath(out_wav)
    bgm = os.fspath(bgm) if bgm else None
    dur = float(duration) if duration else _duration(sfx, "video")
    n = int(round(dur * SR))
    voice_dur = _duration(voice)
    os.makedirs(os.path.dirname(os.path.abspath(out_wav)), exist_ok=True)
    tmp_wav = out_wav + ".tmp"
    with tempfile.TemporaryDirectory(prefix="mix-") as tmp:
        raw, vraw, braw = (os.path.join(tmp, f) for f in ("sfx.f32", "voice.f32", "bgm.f32"))
        if bgm:   # 压 BGM 要知道哪里在说话：量人声响度的这一遍顺手把波形写出来
            out, err = _ffmpeg(["-i", voice, "-filter_complex", f"[0:a:0]{_prep(n)},asplit[o][m];[m]{R128.format('v')},anullsink",
                                "-map", "[o]", "-f", "f32le", "-y", vraw])
        else:
            out, err = _ffmpeg(["-i", voice, "-map", "0:a:0", "-af", f"{_prep(n)},{R128.format('v')}", "-f", "null", "-"])
        voice_lufs, vm = _summary(err, "v")[0], _momentary(out)
        if voice_lufs is None or voice_lufs < -60:
            raise RuntimeError(f"人声来源几乎没有声音（{voice_lufs} LUFS）：{voice}")
        out, err = _ffmpeg(["-i", sfx, "-filter_complex", f"[0:a:0]{_prep(n)},asplit[o][m];[m]{R128.format('s')},anullsink",
                            "-map", "[o]", "-f", "f32le", "-y", raw])
        sm = _momentary(out)
        events = find_events(np.fromfile(raw, np.float32).reshape(-1, 2))

        peaks = np.array([p for _, p, _ in events])
        main = peaks >= np.percentile(peaks, 75) - SUBTLE_DB if peaks.size else np.zeros(0, bool)
        gv = round(VOICE_I - voice_lufs, 1)
        gs = pick_gain(peaks[main])
        sfx_events = [{"t": round(t, 2), "peak_db": float(np.round(p + gs, 1))} for (t, p, _), m in zip(events, main) if m]
        masking = find_masking(vm + gv, sm + gs, dur)
        if bgm:
            talk = talk_mask(_blocks(np.fromfile(vraw, np.float32).reshape(-1, 2))[0] + gv)
            bgm_info = _bgm(bgm, bgm_db, n, talk, vm + gv, [(t0, t1) for (t0, _, t1), m in zip(events, main) if m], braw, tmp)

        limit_db = LIMIT0
        try:
            for attempt in range(3):
                voice_after, pre_peak = _render(voice, raw, n, gv, gs, limit_db, tmp_wav, braw if bgm else None)
                tp_aac = _aac_tp(tmp_wav, tmp)
                if tp_aac <= TP_MAX or attempt == 2:
                    break
                limit_db = round(min(limit_db, pre_peak) - (tp_aac - TP_MAX) - 0.3, 1)   # 限制器没压到时从实际峰值往下压
            os.replace(tmp_wav, out_wav)
        finally:
            if os.path.exists(tmp_wav):
                os.remove(tmp_wav)
    final = measure(out_wav)

    over = [e for e in sfx_events if e["peak_db"] > SFX_HI]
    under = [e for e in sfx_events if e["peak_db"] < SFX_LO]
    res = {"voice_lufs": voice_lufs, "voice_gain_db": gv, "voice_lufs_after": voice_after,
           "sfx_gain_db": gs, "sfx_events": sfx_events, "sfx_in": len(sfx_events) - len(over) - len(under),
           "sfx_over": len(over), "sfx_under": len(under), "sfx_subtle": int((~main).sum()),
           "masking": masking, "lufs": final["lufs"], "tp_wav": final["tp"], "tp_aac": tp_aac,
           "limit_db": limit_db, "duration": dur}
    if bgm:
        res["bgm"] = bgm_info
    res["ok"] = not problems(res)
    if report_md:
        os.makedirs(os.path.dirname(os.path.abspath(report_md)), exist_ok=True)
        write_text(report_md, report(res, voice, sfx, out_wav, voice_dur, peaks[main], pre_peak, time.time() - t_start))
    return res


def problems(r):
    """不合格的原因；空表就是合格"""
    out = []
    if abs(r["voice_lufs_after"] - VOICE_I) > VOICE_TOL:
        out.append(f"人声增益后 {r['voice_lufs_after']:.1f} LUFS，不在 {VOICE_I:.0f} ± {VOICE_TOL:.0f}")
    if r["lufs"] < VOICE_I - VOICE_TOL:
        out.append(f"成片整体只有 {r['lufs']:.1f} LUFS，限制器压掉的人声太多")
    if r["tp_aac"] > TP_MAX:
        out.append(f"AAC 192k 真峰值 {r['tp_aac']:.1f} dBTP，超过 {TP_MAX:.0f}")
    return out


def summary_lines(r, voice_dur=None):
    """报告和终端共用的几行摘要"""
    pad = ""
    if voice_dur is not None and abs(voice_dur - r["duration"]) >= 0.05:
        pad = (f"，比片长短 {r['duration'] - voice_dur:.1f} 秒，补了静音" if voice_dur < r["duration"]
               else f"，比片长长 {voice_dur - r['duration']:.1f} 秒，截掉了")
    med = np.median([e["peak_db"] for e in r["sfx_events"]]) if r["sfx_events"] else None
    lines = [
        f"- 人声：{r['voice_lufs']:.1f} → {r['voice_lufs_after']:.1f} LUFS-I（增益 {r['voice_gain_db']:+.1f} dB，"
        f"目标 {VOICE_I:.0f} ± {VOICE_TOL:.0f}）{pad}",
        f"- 音效：整轨增益 {r['sfx_gain_db']:+.1f} dB；主音效 {len(r['sfx_events'])} 处"
        + (f"，峰值中位数 {med:.1f} dBFS" if med is not None else "")
        + f"：在 {SFX_LO:.0f} ~ {SFX_HI:.0f} dBFS {r['sfx_in']} 处，超出 {r['sfx_over']} 处，偏小 {r['sfx_under']} 处"
        + (f"；另有 {r['sfx_subtle']} 处很轻的点缀不计" if r["sfx_subtle"] else ""),
        f"- 可能压人声：{len(r['masking'])} 处",
    ]
    b = r.get("bgm")
    if b:
        lines.append(f"- BGM：{os.path.basename(b['path'])}" + (f"，循环铺了 {b['passes']} 遍" if b["passes"] > 1 else "")
                     + f"；无人声段 {_num(b['gap_lufs'], 'LUFS')}{_music_note(b)}、峰值 {_num(b['gap_peak_db'], 'dBFS')}，"
                     f"有人声段 {_num(b['talk_lufs'], 'LUFS')}（比人声低 {_num(b['margin_db'], 'dB')}，平均压低 {_num(b['duck_db'], 'dB')}）")
    lines += [
        f"- 成片：{r['lufs']:.1f} LUFS-I；真峰值 WAV {r['tp_wav']:.1f} dBTP，AAC 192k {r['tp_aac']:.1f} dBTP"
        f"（上限 {TP_MAX:.0f}）；限制线 {r['limit_db']:.1f} dBFS",
        f"- 结论：{'合格' if r['ok'] else '不合格：' + '；'.join(problems(r))}",
    ]
    return lines


def _music_note(b):
    """无人声段量出来偏离铺底的目标，多半是停顿正好落在配乐自己轻（前奏、休止）或响的地方：差 2 dB 以上就注一句"""
    g = b["gap_music_db"]
    return "" if g is None or abs(g) < 2 else f"（配乐自己在这几处比整首{'轻' if g < 0 else '响'} {abs(g):.1f} dB）"


def bgm_report(r):
    """报告里「BGM」那一节"""
    b = r["bgm"]
    L = ["", "## BGM（有人声处自动压低）", "", f"- 来源：`{b['path']}`，{b['orig_s']:.1f} 秒"]
    if b["passes"] > 1:
        L.append(f"- 比片长短（去掉首尾静音后 {b['used_s']:.1f} 秒）：首尾交叉淡化 {b['xfade_s']:.1f} 秒循环铺满，共 {b['passes']} 遍"
                 f"（循环 {b['passes'] - 1} 次），接缝在 " + "、".join(_mmss(t) for t in b["seams"]) + "，对着听")
    else:
        L.append(f"- 够长：截到片长 {r['duration']:.1f} 秒")
    L.append(f"- 片头淡入 {b['fade_in_s']:.1f} 秒、片尾淡出 {b['fade_out_s']:.1f} 秒")
    cap = f"，再压低到没压到底的地方峰值 {BGM_PEAK:.0f} dBFS" if b["capped"] else ""
    L.append(f"- 增益：无人声段 {b['gain_gap_db']:+.1f} dB、有人声段 {b['gain_talk_db']:+.1f} dB（铺底整体 {b['bed_lufs']:.1f} LUFS；"
             f"无人声段按 {BGM_LUFS:.0f} LUFS 定{cap}；有人声段按比人声低 {VOICE_I - BGM_TALK:.0f} dB 定"
             + (f"；都含 --bgm-db {b['bgm_db']:+.1f}" if b["bgm_db"] else "") + "）")
    L.append(f"- 无人声段（完全抬起来、不在淡入淡出里，共 {b['gap_s']:.1f} 秒）：采样峰值 {_num(b['gap_peak_db'], 'dBFS')}"
             f"（SOP -16 ~ -12），响度 {_num(b['gap_lufs'], 'LUFS')}{_music_note(b)}")
    L.append(f"- 有人声段（完全压着，共 {b['talk_s']:.1f} 秒）：BGM {_num(b['talk_lufs'], 'LUFS')}，比人声低 {_num(b['margin_db'], 'dB')}"
             f"（逐 400 ms 看，95% 的时候低 {_num(b['margin_p5_db'], 'dB')} 以上）；平均压低 {_num(b['duck_db'], 'dB')}"
             f"（两档差 {b['gain_gap_db'] - b['gain_talk_db']:.1f} dB，主音效响时再降 {SFX_DIP:.0f} dB）")
    L.append(f"- 成片：{r['lufs']:.1f} LUFS-I；真峰值 WAV {r['tp_wav']:.1f} dBTP，AAC 192k {r['tp_aac']:.1f} dBTP（上限 {TP_MAX:.0f}）")
    lifts = [x for x in b["lifts"] if x["t"] > 0 and x["t"] + x["dur"] < r["duration"] - 0.05]
    L.append(f"- 抬起来的地方（停顿 ≥ {PAUSE} 秒，片头片尾不算，{len(lifts)} 处，对着听起落顺不顺）："
             + ("、".join(f"{_mmss(x['t'])}（{x['dur']:.1f} 秒）" for x in lifts[:30]) + (" 等" if len(lifts) > 30 else "") if lifts else "没有，全程压着"))
    L.append(f"- 起落：停顿 ≥ {PAUSE} 秒才抬；开口前 {LEAD} 秒压到底、往下压用 {ATTACK} 秒；说完停 {HOLD} 秒再抬、抬起来用 {RELEASE} 秒；"
             f"主音效处提前 {SFX_LEAD} 秒、用 {SFX_ATTACK} 秒再降 {SFX_DIP:.0f} dB，完了停 {SFX_HOLD} 秒、用 {SFX_RELEASE} 秒回来")
    L.append("- 听着配乐整体偏大 / 偏小：加 `--bgm-db -2` / `--bgm-db 2` 重混（deliver.py 也认），只挪 BGM，人声和音效不动")
    return L


def report(r, voice, sfx, out_wav, voice_dur, raw_peaks, pre_peak, secs):
    """响度报告 markdown"""
    L = ["# 混音报告", "",
         f"- 人声来源：`{voice}`（{voice_dur:.1f} 秒）",
         f"- 音效来源：`{sfx}`；片长 {r['duration']:.3f} 秒",
         f"- 输出：`{out_wav}`（48 kHz 立体声 16 位 PCM）", ""]
    L += summary_lines(r, voice_dur)
    if raw_peaks.size:
        L.append(f"- 音效增益前峰值中位数 {np.median(raw_peaks):.1f} dBFS；混好后限制前峰值 {pre_peak:.1f} dBFS"
                 f"（限制器最多压 {max(0.0, pre_peak - r['limit_db']):.1f} dB）")
    L.append(f"- 用时 {secs:.1f} 秒")
    if r.get("bgm"):
        L += bgm_report(r)
    L += ["", "## 可能压人声（看成片时对着听）", "",
          f"人声在说话（瞬时响度 ≥ {VOICE_I - ACTIVE_LU:.0f} LUFS）时，音效的瞬时响度（400 ms 窗）离人声不到 {MASK_DB:.0f} dB 或比人声响。", ""]
    if r["masking"]:
        L += ["| 起点 | 时长 | 音效比人声 |", "|---|---|---|"]
        for m in r["masking"]:
            g = m["gap_db"]
            L.append(f"| {_mmss(m['t'])} | {m['dur']:.1f} 秒 | {'低' if g > 0 else '高'} {abs(g):.1f} dB |")
    else:
        L.append("没有。")
    out_of = [e for e in r["sfx_events"] if not SFX_LO <= e["peak_db"] <= SFX_HI]
    L += ["", f"## 主音效峰值（目标 {SFX_LO:.0f} ~ {SFX_HI:.0f} dBFS，中位数 {SFX_AIM:.0f} 附近）", ""]
    if out_of:
        L += ["不在范围里的（回 photo.json 调那一条的 vol）：", "", "| 位置 | 峰值 | |", "|---|---|---|"]
        L += [f"| {_mmss(e['t'])} | {e['peak_db']:.1f} dBFS | {'超出' if e['peak_db'] > SFX_HI else '偏小'} |" for e in out_of]
        L.append("")
    if r["sfx_events"]:
        L.append("全部（起点 峰值 dBFS）：" + "；".join(f"{_mmss(e['t'])} {e['peak_db']:.1f}" for e in r["sfx_events"]))
    else:
        L.append("音效轨里没找到离散的音效。")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("voice", help="人声来源：粗剪审核通过.mp4 或 wav")
    ap.add_argument("sfx", help="音效来源：out/<期>-full.mp4")
    ap.add_argument("out", help="输出 .wav")
    ap.add_argument("--duration", type=float, help="片长（秒），默认取音效来源的画面时长")
    ap.add_argument("--report", help="响度报告 .md")
    ap.add_argument("--bgm", help="配乐（mp3 / wav / m4a / flac）：有人声处自动压低；不给就不混 BGM")
    ap.add_argument("--bgm-db", type=float, default=0.0, help="BGM 整体再加减几 dB，默认 0")
    a = ap.parse_args()
    if a.bgm_db and not a.bgm:
        ap.error("--bgm-db 要和 --bgm 一起用")
    t0 = time.time()
    try:
        r = mix(a.voice, a.sfx, a.out, a.duration, a.report, a.bgm, a.bgm_db)
    except RuntimeError as e:
        sys.exit(str(e))
    print("\n".join(summary_lines(r, _duration(a.voice))))
    for m in r["masking"]:
        print(f"    可能压人声 {_mmss(m['t'])} 起 {m['dur']:.1f} 秒（人声减音效 {m['gap_db']:+.1f} dB）")
    print(f"输出：{a.out}" + (f"；报告：{a.report}" if a.report else "") + f"；用时 {time.time() - t0:.1f} 秒")
    if not r["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
