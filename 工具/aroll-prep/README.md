# aroll-prep — 相机视频 + 录音笔音频 → 对齐、转写、提议剪点、按清单剪

本地脚本，Windows（RTX 4060，转写走 CUDA）和 Mac（Apple Silicon，转写走 CPU）都能跑；要 Python 3.12+ 和 ffmpeg（在 PATH 里）。
全部命令在 `工具/aroll-prep/` 目录下用系统 Python 直接跑——Windows 是 `python`，Mac 是 `python3`，下面统一写 `python`；
除 `setup.py`、`edit_cuts.py` 外的脚本会自动用 venv 里的 Python 重新执行自己（Windows `.venv\Scripts\python.exe`，Mac `.venv/bin/python`），不用手动激活。

## 流程

```
选题文件夹/原片/      ← 相机 mp4/mov（含机内麦原声，可多段）+ 录音笔 wav/mp3/m4a/flac（一条或多条，自动配对）
   │  python scripts/sync.py 选题文件夹 [--concat]     （用它下面的 原片/；也可以直接给原片文件夹。先看配对：加 --dry-run）
   ▼
选题文件夹/同步/      ← <原名>-同步.mp4（视频 copy，音轨换成录音笔+响度归一）
                         <原名>-口型核对.mp4（10 秒 1080p，人眼核对口型）
                         同步报告.md / .json
                         A-roll-同步-全部.mp4（--concat 时）
   │  python scripts/transcribe.py 同步/xxx-同步.mp4 --hotwords "海底捞,需求价格弹性"
   ▼
xxx-同步.words.json    ← 分段 + 字级时间戳
xxx-同步.转写.txt      ← 每段一行 [mm:ss.s] 文本   → 读它、决定怎么剪
   │  python scripts/propose_cuts.py 同步/xxx-同步.words.json      （自动读同名音频和 同步报告.json 的接缝）
   ▼
剪切清单.md            ← 按规则直接定的剪点 + 表后「拿不准」一节；人工改 `处理` 列或时间（状态: 草稿）；已存在时重跑只写 剪切清单.new.md，--merge 才并进去
   │  python scripts/cut.py 同步/xxx-同步.mp4 同步/剪切清单.md --words 同步/xxx-同步.words.json --snap 0 --margin 0
   ▼
xxx-同步-成片.mp4      ← 1080p30 h264 + AAC 192k（剪点都在整帧上）
xxx-同步-成片.srt / .words.json / 剪辑映射.json；剪切清单状态改成「已执行（成片 mm:ss.sss）」
```

粗剪的 `xxx-同步-成片.srt`（和同名 `.words.json`）用来填 video-render 的要点起点表 `src/<ep>/starts.json`，见 `工具/video-broll-maker/SKILL.md`「五、画面」。

## 0. 安装（一次）

```
python scripts/setup.py            # Windows：建 .venv，清华镜像装 numpy / faster-whisper 1.2.1 / ctranslate2 4.8.4 / nvidia-cublas-cu12 / nvidia-cudnn-cu12
python scripts/setup.py --cpu-only # Windows 没有 NVIDIA 卡
python3 scripts/setup.py           # Mac：没有 CUDA，自动不装 nvidia-*，只装 CPU 版
```

Mac 先装 Homebrew 的 ffmpeg 和 Python：`brew install ffmpeg python@3.13`，再用这个 Python 建 venv：`python3.13 scripts/setup.py`
（venv 用哪个 Python 建，之后就一直用它；Xcode 命令行工具自带的 `python3` 太旧）。这几个依赖在 Python 3.12–3.14 都有 Mac arm64 现成的包，不用编译。

结尾打印 `CUDA 设备数: 1 … -> 转写用 cuda/float16` 即 GPU 可用（Mac 上是 `cpu/int8`），再打印 ffmpeg 位置和 auto 编码器（Windows N 卡 `h264_nvenc`，Apple Silicon `h264_videotoolbox`，试编都不成就 `libx264`）。
幂等，重复跑只做校验；`--force` 重装。首次转写会从 hf-mirror 下载 large-v3（约 3GB）到 HF 默认缓存（Windows `%USERPROFILE%\.cache\huggingface`，Mac `~/.cache/huggingface`）。

### Mac 第一次跑：核对清单

在 Mac 的 `工具/aroll-prep/` 下按顺序跑一遍，每步看到括号里的结果就算过（这台 Windows 测不了 Mac，第 2、5 步打印的编码器和转写倍速发给我记进「实测」）：

1. `brew install ffmpeg python@3.13`，再 `ffmpeg -hide_banner -encoders | grep videotoolbox`（列出 `h264_videotoolbox`）
2. `python3.13 scripts/setup.py`（建 `.venv/bin/python`；不装 nvidia-*；最后打印「转写用 cpu/int8」和「auto 编码器: h264_videotoolbox」）
3. `.venv/bin/python -m unittest discover -s tests -v`（全部 OK；`test_platform` 里跨盘那条只在 Windows 跑，Mac 上显示 skipped）
4. `python3 tests/smoke.py --skip-asr`（最后一行「[smoke] 全部通过」）
5. `say -v '?' | grep zh_CN`（有中文声音；没有先按「常见问题」加一个），再 `python3 tests/smoke.py`（转写那段打印「设备 cpu/int8」和「x 实时」，剪那段打印「编码 h264_videotoolbox」，最后「全部通过」）
6. 拿一期真素材：`python3 scripts/sync.py <选题文件夹> --dry-run`（自动用 `原片/`，只出配对表不写文件）

## 1. 对齐换音轨 `sync.py`

```
python scripts/sync.py <选题文件夹 或 原片文件夹> [--out 输出目录] [--concat] [--dry-run] [--pair 相机=录音笔 ...] [--recorder 文件]
                       [--allow-jumps] [--win 60] [--drift-threshold-ms 20] [--no-loudnorm]
```

- 原片放哪（AGENTS.md）：`<选题文件夹>/原片/`。给选题文件夹就用它下面的 `原片/`，输出 `<选题文件夹>/同步/`；也可以直接给原片文件夹，输出在它旁边的 `同步/`。
  选题文件夹（有讲稿卡 / 发布清单）下面没有 `原片/` 就停下，不往顶层找（顶层的成片、粗剪 mp4 也有画面有声音，会被当成相机段）；以前几期放在 `粗剪素材/`、`未剪辑/`、`粗剪/` 的，直接给那个文件夹。
- 自动分类：有视频流的 = 相机段；只有音频流的 = 录音笔（可以多条）。
- **自动配对**：每段相机对每条录音笔各跑一遍下面的对齐（全长互相关），取得分（峰值 × 主/次峰）最高的那条；一条录音笔可以配好几段相机（录音笔一直开着、相机分段录）。
  先打印配对表：`相机 → 录音笔  偏移  钟漂  主/次峰  峰值 | 次选 录音笔 主/次峰/峰值 | 逐窗残差 | 判定`。
  **这几种会停下，不写任何文件**，列出每条候选的偏移 / 置信度，并给出要加的参数：
  - 最像的那条也拿不准：主/次峰 < 2 或峰值 < 0.05（调机位、试录、录音笔还没开的片段就是这样——这种片段移出原片文件夹）；
  - 第二像的录音笔也像（主/次峰 ≥ 2，或得分 ≥ 最佳的一半，例如两支录音笔同时录）；
  - 逐窗核对前后不一致（见下）。
  确认后手动指定：`--pair MVI_9131.MOV=0.wav`（相机写文件名，带不带扩展名都行；录音笔写原片文件夹里的文件名或路径；可写多个，没写的段照常自动配对）；
  全部相机都用同一条录音笔就 `--recorder 文件`（不配对、不因置信度停，同以前）。
- **逐窗核对**：配好后按偏移 + 钟漂在录音笔覆盖的那部分相机时间里每 5s（段长超过 10 分钟时按 段长/120）取 10s 窗，在预测位置 ±100ms 内找局部偏移，残差（局部 − 预测）3 窗中值平滑后最大最小相差 > 5ms 就算前后不一致——录音笔丢样会让残差在丢样处跳一下（AI07 的 0.wav 在相机约 101s、103s 各跳约 7ms，见常见问题）。
  报告给出最大一跳的位置（相机时间和录音笔时间），补样后重跑；确认能接受就加 `--allow-jumps` 照常输出（警告里写明）。正常素材残差在 ±1ms 内。
- 对齐算法：两边都抽成 8kHz 单声道、300–3000Hz 带通、归一化互相关（overlap-save FFT，全长搜索，录音笔先开机/后开机都行）。
  相机段开头/中间/结尾各取 60s 窗口（能量最大的位置），窗口偏移对时间做线性拟合得钟漂 ppm。
  钟漂会抹平长窗的相关峰，所以首窗先按 ±500ppm 网格预拉伸粗搜，再迭代拉伸重测，收敛到 1ppm 内（4 次没收敛就警告：几个窗的偏移连不成一条直线，多半有跳变）。
- 置信度 = 主峰 / 次峰（排除主峰 ±50ms）。**< 2 要人工看 `口型核对.mp4`**（自动配对时直接停下）；正常同源音频在 5–10 以上，对不上的录音笔 1.1–1.6。
- 输出音轨：录音笔按偏移裁到相机段长度（录音笔晚开机就前补静音、早停就后补静音并警告）；段尾累计钟漂 > 20ms 时用 `aresample=384000,asetrate=384000*(1+ppm),aresample=48000` 修正（整数采样率在 384k 上取整，误差 < 1.5ppm）；
  再响度归一到 I=-16 LUFS / TP=-1.5：第一遍 `loudnorm print_format=json` 测量，第二遍能线性增益就 `loudnorm linear=true`（目标 LRA 抬到 ≥ 源 LRA，否则 loudnorm 会悄悄退回 dynamic 模式）；
  线性增益会顶破真峰值时改用 `volume + alimiter(-2.5dBTP, latency 补偿)`，成品响度会略低于 -16，报告里写明。AAC 192k 48k。
- `--concat`：按文件名顺序拼成 `A-roll-同步-全部.mp4`。编码参数全一致 → 视频走 concat demuxer `-c copy`，音频逐段解码、按该段视频时长补齐/截断后拼接再编一次 AAC（音频跟着 copy 的话，每段开头的 AAC priming 在接缝处不会被跳过，每过一个接缝音频晚约 21ms，AI04 四段拼完第 4 段晚 94ms）；不一致（例如某段 4K 某段 1080p）→ filter_complex concat 重编码（auto 编码器，见「剪」一节），统一到第一段高度、30fps。

### 同步报告怎么看

| 列 | 含义 |
|---|---|
| 录音笔 | 这段配的是哪条录音笔；「配对」一节列出每段对所有录音笔的偏移 / 主次峰 / 峰值，以及是自动、`--pair` 还是 `--recorder`。 |
| 偏移(s) | 相机 t=0 对应录音笔的时间。正 = 录音笔先开机。多段时每段各自独立搜索（同一条录音笔配几段时，第二段通常 = 第一段偏移 + 中间间隔）。 |
| 钟漂(ppm) / 段尾累计(ms) | 录音笔相对相机的时钟快慢；累计 = ppm × 段长。相机/录音笔晶振一般 < 50ppm，10 分钟段 ≈ 30ms。 |
| 修正 | 累计 > 阈值（默认 20ms）且钟漂可信时为"是"。 |
| 置信度 / 峰值 | 主/次峰比、归一化相关峰值（同源音频 0.9+；录音笔离嘴近、相机机内麦远时 0.2–0.5 正常，看置信度）。 |
| 逐窗残差 | 逐窗核对的残差范围（3 窗中值平滑后）和可信窗数；相差 > 5ms 算前后不一致。 |
| 警告 | 置信度低、录音笔不覆盖整段（晚开机 / 早停）、钟漂不可测、钟漂迭代没收敛、`--allow-jumps` 放行的跳变等。 |

「各窗口」列出每个窗口的偏移，几个窗口偏移一致（修正后）才说明钟漂拟合可靠；最后一行是逐窗核对的残差范围和最大一跳的位置。

## 2. 转写 `transcribe.py`

```
python scripts/transcribe.py <视频或音频> [--hotwords "词1,词2"] [--model large-v3] [--device auto|cuda|cpu] [--out-dir 目录] [--no-vad]
```

- `--device auto`：看得到 CUDA 设备（Windows + N 卡）→ `cuda/float16`；否则走 CPU，用 `int8`（x86 和 Apple Silicon 的 ctranslate2 都支持，不支持才 `float32`）。Mac 没有 CUDA，一律 CPU；在 Mac 上写 `--device cuda` 会直接报错说明。打印设备、模型加载秒、音频长度、转写秒与倍速。
- 参数：`language=zh`、`beam_size=5`、`vad_filter=True`、`word_timestamps=True`、`initial_prompt="以下是普通话的句子。"`、`hotwords` 透传、`condition_on_previous_text=False`（避免长录音幻觉传染）。
- 后处理：Whisper 常把段首第一个字的时间戳拉到前面静音段开头（例如首字 15.79–16.27，第二个字 17.79 才开始）；若首字与第二字空 > 0.5s 就把首字贴回第二字前 0.3s，打印修正条数。
- 产物：`<名>.words.json`（`segments[]: start/end/text/words[{word,start,end,prob}]`，另含 model/device/耗时）、`<名>.转写.txt`（`[mm:ss.s] 文本`，每段一行）。
- 音频不走 faster-whisper 的 `decode_audio`，而是 `ffmpeg -f f32le` 管道读成 numpy（见常见问题）。

## 3. 提议剪点 `propose_cuts.py`

```
python scripts/propose_cuts.py <words.json> [--audio 媒体 | --no-audio] [--seams 01:34.8,05:05.5 | --no-seams]
                               [--pause 0.70] [--clause-pause 0.55] [--window 20] [--similarity 0.67] [--out 剪切清单.md] [--merge]
```

读音频要 numpy，脚本自己切到 venv 跑；找不到音频（或 `--no-audio`）就退回逐字空隙，表头注明「未用音频」。规则是对着 ep9–ep11、AI04–AI07 七期手定的剪切清单和用户审核时的改动校准出来的（阶段 5）：

- **音频**：默认取 words.json 里的 `media`（相对 words.json 所在文件夹；换机器后找不到就用同文件夹同名的 mp4 / mov / wav），16kHz、20ms RMS、10ms 步长，低于 −45 dBFS 算静音。停顿、剪点余量、片头片尾、章间都按能量量，逐字时间只用来判断上下文（Whisper 的字尾常拖进静音里 0.3s 上下）。
- **段落接缝**：默认读同文件夹的 `同步报告.json`，各段时长累加（拼进整条的才算）；也可以 `--seams` 直接给时间。接缝前后 2s 里没有停顿就不当章节边界（表头里写明）。

| 类型 | 规则 | 删除范围 |
|---|---|---|
| 停顿 | 前一个字带句末标点：静音 > 0.70s；逗号 / 句内：静音 > 0.55s。两段静音中间只夹一下 ≤ 0.25s、没有字的短响（咂嘴、吸气）时并成一段一起量 | 句末留 0.35s（两边各一半），逗号 / 句内留 0.25s；短响一起删 |
| 重说 / 残句 | 按标点、Whisper 段、≥ 0.45s 静音切成短句。20s 内、中间没夹超过 12 字整句的后一句，和这句的前缀相似度 ≥ 0.67（同音字、中文数字先归一）就是重说；2–3 字的残片要完整是后一句的开头；「…签名从11.5」这种尾巴上的起头、靠相同字块配上的短残片也算。几遍连说串成一块，留最后一遍；两遍之间夹着没再说一遍的正文（起头说到后半句才卡住、重来时从句首说起）时只删起头 | 从前一遍开口前那段静音起（给前面的话留 0.17s）到留下那遍开口前 0.18s |
| 闲话 / 垫字 / 提示词 | 对镜头外说的话（喂喂喂、别笑、卧槽、怎么读、往下滑、等会儿、重来……）整句删；垫字只认单独成词的 呃 / 嗯 / 啊 / 哦 / 诶 / 唉（「额度」的「额」不算）；讲稿卡上的标签被念出来（「最后的落点是,」「边界只说一次,」「栏目」）提议删、标 U7 | 同重说 |
| 片头 / 片尾 | 第一个有效字（闲话、重说删掉的不算）前留 0.20s；最后一个字说完留 0.90s | 开头到 / 结尾起 |
| 章间 | 每个段落接缝：接缝前最后一句正文说完留 0.70s，接缝后第一句正文开口前留 0.50s；中间的试音、杂音、第一遍起头一起删 | 整段 |

Whisper 在静音 / 杂音里幻觉出来的句子（请不吝点赞…、感谢观看、字幕志愿者…）先去掉，不然停顿会被它切断。各类按 片头 / 片尾 / 章间 > 重说类 > 垫字 / 气口 > 停顿 的顺序合并：低优先级的大半落在高优先级里就并进去，在那条的内容里注明「含 静音 x.xs」「一起删 …」；相接的重说合成一块。

**有音频时剪点已经按能量留好余量，`cut.py` 加 `--snap 0 --margin 0` 执行**（默认吸附会把接点挪到附近别的静音里）；没音频时用 cut.py 的默认吸附。

### 拿不准

判不准的在行里标 `拿不准（U*）：`，表后「拿不准」一节逐条列出时间、原因、默认处理，交粗剪时连着问用户；不同意就改那一行。一节里的时间是同步素材上的，cut.py 剪完在每条后面注上粗剪上的位置，问用户用那个：

| 代号 | 什么情况 | 默认 |
|---|---|---|
| U1 | 重说相似度在 0.55–0.67 的边缘；只删了起头、后面夹的话没再说一遍；只按相同字块配上的残片 | 删（像排比就改成留）；边缘相似度 + 接点没有停顿的多半是顺着说的排比，默认留 |
| U2 | 几遍之间数字 / 单位不一样（1966 / 1996、美分 / 美元） | 留最后一遍，对照讲稿卡定 |
| U3 | 20–60s 外又几乎原样说了一遍的整句（可能整段重录了，也可能是前后呼应） | 留（行写成「留」，整段重录就改成删） |
| U4 | 句内不到静音的气口 / 拖音（−30 ~ −45 dB、≥ 0.45s、没有字） | 压到 0.1s |
| U5 | 剪点 ±0.15s 内没有静音（硬切） | 照剪，听一下接缝 |
| U6 | 一个字拖了 > 0.7s（Whisper 可能把重复或停顿吞进了这个字） | 没有剪点，只提醒 |
| U7 | 孤立短片段（≤ 6 字、没说完、后面空 ≥ 1s、没配上重说）；接缝附近一起删掉的 ≥ 4 字的话；念出来的讲稿卡标签 | ≤ 5 字且空 ≥ 1.5s 的默认删，其余留 |

七期回放（源 words.json + 音频，对定稿清单）：定稿删掉的秒数召回 91–98%，误删 5–18s / 期（其中 3–8s 是章间从 2.4s 改成 1.2s、片尾从 1.5s 改成 0.9s 的规则变化），拿不准 4–19 处 / 期。

### 剪切清单怎么改

```
| # | 开始 | 结束 | 时长 | 类型 | 内容 | 处理 |
|---|---|---|---|---|---|---|
| 1 | 00:09.540 | 00:17.230 | 7.69 | 重说 | 删「…」→ 接「…」；两遍留最后一遍（前缀 9 字，相似度 1.00） | 删 |
| 2 | 00:22.780 | 00:27.070 | 4.29 | 垫字 | 「呃」；含 静音 3.7s | 删 |
| 3 | 01:16.756 | 01:19.500 | 2.74 | 残句 | 拿不准（U2）：删「从11.5」→ 接「从11万左右涨到18万。」；两遍留最后一遍（…） | 删 |
```

- `处理` 写 `删`（或 删除/剪/x）才执行；改成 `留` 就跳过。
- `开始`/`结束` 可以直接改，接受 `mm:ss.sss`、`h:mm:ss.sss` 或纯秒（`9.6`）。
- 可以手动加行（序号任意整数），`时长`/`类型`/`内容` 列只是给人看的，不参与执行。`cut.py` 只读 `.md`（不再写同名 json）。
- 头部状态行：提议写 `- 状态: 草稿`；`cut.py` 剪完改成 `- 状态: 已执行（成片 mm:ss.sss）`（老清单没有这行就插在标题下）。

### 重跑提议不会覆盖手改

- 目标清单已经存在时（里面可能有手改的处理、时间、手加的行、表头说明），重跑**不覆盖**，新提议写到 `剪切清单.new.md`，打印提示。
- `--merge`：把已有清单里没有的新提议插进原清单，**原有的每一行原样不动**（包括表头说明、手改的处理和时间、手加的行、格式写法）。
  「已有」= 新提议整段落在某一行里（不管类型和处理：删掉的、决定留的地方都不再提），或类型相同且起点差 ≤ 0.3s，或类型相同且两段重叠超过较短一段的一半。
  新行按起点插到时间位置，序号接着已有的最大号往后编（一眼能看出是新的），状态改回 `草稿（--merge 新增 N 处：#a–#b）`；没有新的就不动文件。

## 4. 剪 `cut.py`

```
python scripts/cut.py <同步后视频> <剪切清单.md> [--words words.json] [--out 成片.mp4] [--height 1080] [--fps 30] [--snap 0.3] [--margin 0.08] [--encoder auto|h264_nvenc|h264_videotoolbox|libx264]
```

- 边界吸附：对音轨算 20ms 帧 RMS(dB)，在每个边界 ±0.3s 内找最低点所在的"安静区"（比最低点高 ≤10dB 的连续帧）。删除段起点落在安静区内且离前面的话音 ≥ 80ms，终点离后面的话音 ≥ 80ms；提议值本身在安静区内就尊重提议（所以长停顿保留的 0.4s 不会被吃掉）。
- **剪点对齐到整帧**：吸附后每个边界取到最近的 1/fps（默认 1/30s）；最近的整帧会吃掉 80ms 余量时改取余量范围里最近的整帧，安静区窄到范围里没有整帧才只管最近（`--snap 0 --margin 0` 时就是四舍五入到最近帧）。打印每段的实际剪点和帧号。
- **审看行不吸附**：类型「审看」的行（`edit_cuts.py` 按用户的话、对着静音量好写进来的）只对齐到最近的整帧，删的就是写的那段。
- 相邻删除段间隔 < 0.25s 合并。一条 `filter_complex`：先把视频转成 `fps=30`，每个保留段按整帧 `trim/atrim + setpts`（每段画面帧数 = 段长 × 30，和音频一样长，接缝不错位），`concat`，再 `scale=-2:1080`，一次编码输出。29.97fps 的源也一样，成片恒为 30fps。
- 先编到同名 `.tmp` 文件，帧数等于应有的帧数才换掉旧粗剪、写剪辑映射；不等就停（加 `--encoder libx264` 重跑）。旧粗剪在播放器、剪映里开着（Windows）换不了也停下来说，关掉重跑同一条命令。
- 编码（`--encoder auto`，`sync.py --concat` 重编码时也一样）：Windows 先试 `h264_nvenc -preset p5 -rc vbr -cq 19`，Mac 先试 `h264_videotoolbox -q:v 80 -profile:v high -g 250`，都带着实际参数试编 1 秒，不成就 `libx264 -preset medium -crf 18`；AAC 192k。
  VideoToolbox 没有 crf，`-q:v`（1–100，越大越好）只有 Apple Silicon 认（Intel Mac 试编失败，自动用 libx264）；公开实测（Apple Silicon、ffmpeg 8.1、1080p 实拍 VMAF）q:v 70 ≈ x264 crf 22、q:v 80 比 crf 16 只低 0.16，所以取 80 对着 crf 18，文件比 x264 大一些。`-g 250` 和 x264 默认的关键帧间隔一样（不写 ffmpeg 给 VideoToolbox 每 12 帧一个关键帧）。
- 产物：成片、`剪辑映射.json`：`source`、`source_duration`、`output`、`output_duration`、`fps`、`output_frames`、`cutlist` / `words`（这次用的清单和转写）、`params`（`snap` / `margin` / `height`，重剪照这几个剪，剪点才不会整体挪）、`cuts[]`（`n` 清单行号、`orig` 吸附前、`start`/`end` 实际剪点）、`keeps[]`（`src_start/src_end` → `dst_start/dst_end`，全是 1/fps 的整数倍；源结尾不在整帧上就截到最后一个整帧）。
  `source` / `output` / `cutlist` / `words` 都相对 `剪辑映射.json` 所在的文件夹记、用 `/` 分隔（例如 `../同步/A-roll-同步-全部.mp4`），Windows 剪的拿到 Mac 上重剪也认；读的时候 `os.path.join(映射所在文件夹, 值)`，老映射里的绝对路径照样能用。
  剪完把剪切清单的状态行改成「已执行（成片 mm:ss.sss）」，「拿不准」一节每条后面注上它在粗剪上的位置（`粗剪 03:23.7`；那条剪掉了写 `粗剪 03:23.7 处剪掉了`；重剪换成新位置）。给了 `--words` 则按映射重定时输出 `<成片名>.words.json` 和 `<成片名>.srt`：
  词中点落在删除区间里的词去掉，跨边界的词裁掉被删一半；一段无剩余词则整段去掉。srt 以 Whisper 段为底，按标点切成 ≤20 字的小条（Whisper 中文段常 30–40 秒一条，直接做字幕没法用），相邻条不重叠。

## 5. 看粗剪改剪点 `edit_cuts.py`

```
python scripts/edit_cuts.py <粗剪旁的 剪辑映射.json> 看 01:46.5-01:49.5
python scripts/edit_cuts.py <粗剪旁的 剪辑映射.json> 删 01:48.12-01:48.52 [删 …] [留 03:26.0 …] [--list 剪切清单.md]
```

不用 venv。用户看粗剪说「几分几秒删 / 留」，时间都是**粗剪上的**，而且只是大概位置：
- `看 a-b`：只读。列出粗剪上这段的字（逐字时间，隔不到 0.15 秒的连成一句）、静音段（低于 −45 dB、0.1 秒以上）和已有的剪点。逐字时间在停顿边上会差零点几秒，删哪一段以静音为准。`看` 和 `删 / 留` 分两条命令跑
- `删 a-b`：按剪辑映射换算成同步素材的时间，在清单末尾加一行（类型「审看」，处理 = 删）。cut.py 对审看行不吸附，删的就是写的这段（取到整帧）；离已有剪点不到 0.25 秒会并成一个剪点，跨过已经剪掉的地方也没关系
- `留 t`：找 t 前后 0.6 秒内的剪点，把合成这个剪点的清单行（`cuts[].n`）都改成「留」；附近没有剪点就停，列出最近的几个
- 清单默认是剪辑映射里记的那份（cut.py 这次执行的清单）；改完状态行变「草稿（审看改过，待重剪）」

改完在 `工具/video-render` 下跑 `python scripts/recut.py <期号>`：按 `剪辑映射.json` 里记的清单、转写和吸附参数重剪，起点表、photo.json 里字的出现时间、中英字幕、时间轴、出镜代理都按新旧两份映射挪过去，不用重新转写、不用重对。它先把改前的剪辑映射、起点表、字幕、photo.json、时间轴拷到 `out/<期号>-recut-改前/`，中途出错修好重跑同一条命令（先拷回去再从头来）；cut.py 帧数不对停了，`recut.py <期号> --encoder libx264` 重跑。
AI07 实测（用户在剪映里删的两处 0.4 秒，按两版音频对齐找出来：粗剪 01:48.12、03:26.37）：用它写进清单、`--snap 0 --margin 0` 重剪，和用户审核版逐秒比偏差 −100 ~ +30 ms（75 个剪点各取整到帧的零头，重剪的比审核版短 0.1 秒）。`recut.py` 整条跑一遍（起点表、字幕、delay 先按这两处换回 A-roll粗剪 的时间轴，跑完再和用户审核版上手做的比）：起点中位差 20 ms、最大 100 ms；中英字幕 167 条字不变，起止最多差 100 ms；153 处字的出现时间最多差 3 帧；跨过新剪点的两条字幕（「总营收1158个亿」「15亿美元」）被列出来；跟脸、检查拦 0。

## 常见问题

- **CUDA 用不了 / `cublas64_12.dll not found`（Windows）**：机器装的是 CUDA 13 toolkit，ctranslate2 4.8 需要 CUDA 12 的 `cublas64_12.dll` 和 `cudnn64_9.dll`。`setup.py` 用 pip 装 `nvidia-cublas-cu12`、`nvidia-cudnn-cu12`，脚本启动时对 `.venv\Lib\site-packages\nvidia\{cublas,cudnn,cuda_nvrtc}\bin` 逐个 `os.add_dll_directory` 并前置到 `PATH`（`_common.add_cuda_dlls`，只在 Windows 做）。在 bash/PowerShell 里 export PATH 对 Windows DLL 搜索无效，必须在 Python 进程里加。
- **Mac 上转写慢**：Mac 没有 CUDA，large-v3 走 CPU int8，比 Windows 的 4060 慢得多。先看 smoke 转写那段打印的「x 实时」倍速，再估整期要转多久。
- **Mac 上 auto 编码器是 libx264**：`setup.py` 最后会打印选中的编码器。Intel Mac 不认 `-q:v`，ffmpeg 没编进 VideoToolbox（`ffmpeg -encoders | grep videotoolbox` 看不到）也会这样；用 libx264 画质一样，只是慢一些。
- **Mac 上 smoke 跳过了转写链路**：没有中文语音。系统设置 → 辅助功能 → 朗读内容 → 系统声音 → 管理声音，加一个「中文（中国大陆）」声音（例如 婷婷），`say -v '?' | grep zh_CN` 能看到就行。
- **换行**：aroll-prep 写的 md / json / txt 在两台机器上一律 LF（Windows 上也不写 CRLF），srt 一律 CRLF；读的时候两种都认，手改过的清单在哪台机器上都能接着用。
- **模型下载慢/失败**：脚本默认 `HF_ENDPOINT=https://hf-mirror.com`、`HF_HUB_DISABLE_SYMLINKS_WARNING=1`（已设环境变量则不覆盖）。
- **为什么不把文件路径直接丢给 `transcribe()`**：faster-whisper 1.2.1 的 `decode_audio` 与 av 19 不兼容（`metadata_errors` 关键字报错）。所有脚本统一 `ffmpeg -i X -vn -ac 1 -ar 16000 -f f32le -` 管道读成 numpy float32 再传。
- **pip 慢**：`setup.py` 用 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。
- **同步报告置信度低 / 配对停下了**：相机机内麦离得远、混响大、或两边根本不是同一场录音（调机位、试录）。看停下时列的候选：确实不是口播的片段移出原片文件夹；确认是哪条录音笔就 `--pair 相机=录音笔` 重跑，再看 `口型核对.mp4`。
- **逐窗偏移前后不一致（录音笔丢样）**：录音笔偶尔丢几毫秒的采样（AI05 / AI06 / AI07 都遇到过），丢样之后的录音整体提前。报告给出最大一跳在相机和录音笔上的时间；AI07 的做法：在 0.wav 跳变处附近的两处句间停顿（86.996s、89.646s）各补回 340 / 358 个采样（复制前面一小段 −60dBFS 以下的底噪），补完重跑，置信度 4.22 → 9.37、钟漂 −92.9 → +6.2ppm。能接受（几毫秒、口型看不出来）就 `--allow-jumps`。
- **成片响度低于 -16 LUFS**：报告里响度一栏写了 `volume + alimiter` 的就是源音频峰值/响度比太大（音效、拍桌子），线性增益顶破真峰值被限制器压了；正常口播会走 `loudnorm linear` 精确落到 -16。

## 文件

```
scripts/_common.py      venv 自动切换（Windows `.venv\Scripts\python.exe` / Mac `.venv/bin/python`）、CUDA DLL 注入（只 Windows）、转写设备、ffprobe/ffmpeg 封装、read_audio(numpy)、编码器自动选择（nvenc / videotoolbox / libx264）、时间格式、原子写文件（LF）、json 里的相对路径、剪切清单表格行 / 状态行
scripts/setup.py        建 .venv + 装依赖（Windows 带 CUDA 运行库，Mac 只装 CPU 版）+ 校验 import / 转写设备 / auto 编码器
scripts/sync.py         配对 / 对齐 / 钟漂 / 逐窗核对 / 换音轨 / 响度 / 口型核对 / 报告 / 拼接
scripts/transcribe.py   faster-whisper 转写
scripts/propose_cuts.py 剪点提议（音频能量 + 逐字转写，按七期定稿校准的规则）→ 剪切清单.md，拿不准的单列（已存在写 .new.md；--merge 并进去）
scripts/cut.py          按清单剪（剪点对齐整帧）+ 字幕重定时 + 清单状态改已执行
scripts/edit_cuts.py    按粗剪上的时间看一段（字、静音、剪点）、改剪切清单（删 a-b / 留 t），给 video-render 的 recut.py 重剪
tests/smoke.py          冒烟测试：ffmpeg 现造素材跑完整链路（含两段相机 + 两条录音笔；转写链路的口播 Windows 用 SAPI、Mac 用 say 合成）后清理（python tests/smoke.py [--keep] [--skip-asr]）
tests/test_*.py         小测试：剪点规则（停顿 / 短响桥接 / 气口 / 片头片尾章间 / 重说串链 / 排比不删 / 闲话 / 幻觉句 / U1–U7 / 无音频退回）、剪切清单不被覆盖 / --merge、剪点对齐整帧、审看行不吸附、「看」的静音和连字、多录音笔配对与丢样核对、两个平台的分支（venv / 设备 / 编码器 / setup 包 / 原片文件夹 / 路径与换行）
                        （Windows .venv\Scripts\python.exe、Mac .venv/bin/python：-m unittest discover -s tests -v）
```

## 实测

### 2026-11-28 两平台改造之后（Windows 上测；Mac 照上面的核对清单跑一次再补）

- `python scripts/setup.py`：依赖已齐跳过安装；`CUDA 设备数: 1 | CPU 支持 float32/int16/int8/int8_float32 -> 转写用 cuda/float16`；auto 编码器 `h264_nvenc`。
- 这台的 ffmpeg 没有 VideoToolbox：按 Mac 的顺序试，`h264_videotoolbox` 试编失败，退到 `libx264`（Mac 上编码器不可用时就这样退）。
- 小测试 30 条（含 15 条两个平台的分支）约 13 秒全过；`python tests/smoke.py` 全部通过，1 分 49 秒（sync1 改成给选题文件夹，打印 `原片: sync1/原片/`；转写链路 SSML 改由同一份台词生成，SAPI 合成 69.0s，成片 57.100s = 1713 帧）。
- Mac 这边的依赖不用编译：`pip install --dry-run --only-binary=:all: --platform macosx_14_0_arm64` 对 Python 3.12 / 3.13 / 3.14 都解出全套现成的包（faster-whisper 1.2.1、ctranslate2 4.8.4、onnxruntime 1.32.0、av 19.0.2、numpy 2.5.5 …）。

### 2026-11-28：自造素材 + AI07 原片（ffmpeg 8.0.1，RTX 4060 Laptop）

`python tests/smoke.py` 全部通过，总耗时 2 分 44 秒（`--skip-asr` 75 秒）。对齐用的素材全用 ffmpeg 现造，不依赖 video-render 的产物：
「口播」= `anoisesrc` 粉噪按约 4Hz 音节开关 + 句间停顿；相机 = 纯色 640×360 + 23ms 回声 + 白噪；录音笔 = EQ(200Hz −6dB, 4kHz +3dB) + 粉噪 −30dB。

- 对齐（无钟漂，录音笔先开 2.345s）：偏移 **+2.345s**，主/次峰 74.8，逐窗残差 0.0ms（35/35 窗）。
- 对齐（录音笔再经 `aresample=480000,asetrate=480144,aresample=48000`，精确 ×1.0003；不用 `atempo`，它的 WSOLA 让漂移非线性）：钟漂 **−299.9ppm**（期望 −300），段尾 **−54.0ms**，修正=是，逐窗核对不误报。
- 两段相机 + 两条录音笔 + 一段对不上的试录：先停下（退出码 1，没写文件，提示 `--pair camC.mp4=r0.wav`）；
  加上这条 `--pair` 后 camA→r0.wav **+5.000s**、camB→r1.wav **−5.000s**（警告录音笔晚开 5s、早停 10s），次选都只有 1.1 主/次峰；camC 照指定输出，表里标「置信度低」。
- 转写 → 提议 → 剪（SAPI `Microsoft Huihui Desktop` 69s，同下面 2026-10-31 的素材）：large-v3 cuda 转写 13.1s；提议 2 处（重说、垫字）；
  实际剪点 9.700–17.400、22.933–27.067（第 291–522、688–812 帧），成片 **56.900s = 1707 帧**，清单状态改成「已执行（成片 00:56.900）」；srt 19 条单调。

小测试 `.venv\Scripts\python.exe -m unittest discover -s tests -v`：15 条约 12 秒全过（剪切清单不被覆盖 / `--merge` 保留手改、剪点对齐整帧且 30 与 29.97fps 源的成片每帧都对得上、多录音笔配对 / 拿不准就停 / 丢样 7ms×2 报警）。

**AI07 原片**（`粗剪素材/` 4 段 MOV + 0–3.wav，录音笔每段都停过；当时是手工把 4 条 wav 隔 30s 拼成一条再同步的）：自动配对 45–48s（16 对全长互相关），配对和手工一致：

| 相机 | 配到 | 偏移（在这条 wav 里） | 换到手工拼接时间轴* | 同步报告（手工） | 钟漂(ppm) | 主/次峰 | 逐窗残差 | 判定 |
|---|---|---|---|---|---|---|---|---|
| MVI_9131 | 0.wav | −14.254 | −14.254 | −14.258 | −92.9（手工补样后 +6.2） | 4.22（补样后 9.37） | −8.2 ~ +6.0ms | ✗ 相机 01:39–01:44（0.wav 01:25–01:30）跳 −13.5ms，停下 |
| MVI_9132 | 1.wav | +2.157 | +170.251 | +170.251 | +11.2 | 6.43 | −0.1 ~ +0.0ms | ✓ |
| MVI_9133 | 2.wav | +2.211 | +380.225 | +380.225 | +11.5 | 7.09 | −0.0 ~ +1.0ms | ✓ |
| MVI_9134 | 3.wav | −5.782 | +588.363 | +588.363 | +11.4 | 6.09 | −0.2 ~ −0.1ms | ✓ |

\* 每条 wav 在手工拼接文件里的起点 = 前面各条时长 + 30s 间隔（0.wav 手工补了 698 个采样）；9132–9134 和手工结果差 < 0.01ms。没配上的录音笔主/次峰 1.1–1.6、峰值 ≤ 0.04。
MVI_9131 报的跳变区间正好包住手工补样的两处（0.wav 86.996s、89.646s）；在分析用的 8kHz 信号里照样补回两段后重算：偏移 −14.2582、主/次峰 9.28、逐窗残差 −0.1 ~ +0.2ms，不再报警。

### 2026-10-31：转写链路（faster-whisper 1.2.1 / ctranslate2 4.8.4）

**转写 → 提议 → 剪**：SAPI `Microsoft Huihui Desktop` 合成 67s 普通话（一句读两遍、中间 3s 静音、一处句首"呃"），配纯色 1080p30 画面；录音笔 = 同一 wav 延迟 1234ms。
- sync：偏移 +1.234s，置信度 8.1。
- transcribe：`cuda/float16` large-v3，加载 3.4s，69s 音频转写 5.8s（11.9x 实时），3 段，修正段首字时间戳 1 处。文本全对（含热词"海底捞""需求价格弹性"），"呃,"被识别成独立词。
- propose_cuts：2 处，合计 12.1s —— `重说`（两句一起，相似度 1.00，9.54→17.39）、`垫字`「呃」（22.78→27.07，内含 3.7s `停顿` 并入）。`残句` 这次素材里没有。
- cut（当时剪点还没对齐整帧）：吸附后 9.70–17.39、22.92–27.07，共删 11.84s；成片 69.37s → 57.53s。srt 19 条，起止单调、不重叠、末条 54.3s < 成片时长 ✓。
- 把第 2 行改成 `留`、第 1 行开始改成纯秒 `9.6` 后重跑：只执行 1 行，成片 61.58s ✓。

`tests/_tmp/` 跑完已清空。
