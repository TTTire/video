# 像素呼吸画面工程（Remotion）

B-roll 动画轨 + 出镜层：写实照片铺底 + 得意黑大字 + 代码图表，按讲稿卡的要点对口播（录前按字数估，录后按要点起点表）。每期一份 `src/<ep>/photo.json`，由 `src/photo/engine.tsx` 渲染；样例 `src/ai07/`。完整流程（从原片到成片）见 `工具/video-broll-maker/SKILL.md`，字段见它的 `references/photo-json.md`。

两个栏目：《100 个经济学原理》期号 `ep12`（有栏目卡）、《AI经济学》期号 `ai08`（没有），脚本按前缀自动分。

```bash
# 在本目录下跑；Windows 把 python3 换成 python
python3 scripts/new_episode.py <ep>                                                     # 建期、注册合成
python3 scripts/scenes_from_checklist.py "<发布清单.md>" "<讲稿卡.md>" <ep> [--force]   # 校验起始要点 → scenemap / scene-names / photo.json 骨架
python3 scripts/make_timeline.py "<讲稿卡.md>" <ep>                                     # 录前：按要点字数估时
python3 scripts/placeholder_photos.py <ep>                                              # 图没到先出占位图
python3 scripts/import_photos.py <图片素材> <ep> --need <发布清单.md>                    # 底图入库（裁 16:9、报缺图和占位图）；卡内小图 import_cards.py、文档页 import_docs.py 同样用法
python3 scripts/starts_from_words.py "<讲稿卡.md>" "<粗剪.words.json>" <ep>              # 录后：按逐字转写自动对出起点表（列出要手对的；已有不覆盖，--force 才覆盖）
python3 scripts/make_timeline.py "<讲稿卡.md>" <ep> --starts src/<ep>/starts.json --srt "<粗剪.srt>"   # 录后：按起点表（写之前查起点表，有错就停）
python3 scripts/aroll_face.py <ep>                                                      # 出镜层跟脸 → src/<ep>/aroll-face.json（渲出镜层时缺了会自动跑）
python3 scripts/aroll_cues.py <ep>                                                      # 出镜表
python3 scripts/check_ep.py <ep>                                                        # 渲之前查：拦 / 提醒（render.py 渲之前自动跑，有拦就停）
python3 scripts/word_delays.py <ep>                                                     # photo.json 里挂了词（word / nth）的字：按粗剪逐字时间把 delay 写成词开口前 3 帧
python3 scripts/render.py <ep> sheet | arollsheet | phonesheet | check 40 | arollcheck 40 | still <帧号>   # 拼图 / 手机拼图（0.5625 倍） / 40 秒小样 / 单帧
python3 scripts/recut.py <ep> [--encoder libx264]                                       # 用户改了剪点（先用 aroll-prep 的 edit_cuts.py 看、改剪切清单）：重剪，起点表 / 字的出现时间 / 字幕 / 时间轴 / 出镜代理跟着挪；中途出错重跑同一条
python3 scripts/deliver.py <ep> [--dest 目录] [--fresh] [--changes]                     # 交付：全片 → 坏帧、帧数 → 混音 → 1080p 成片 → 字幕校验 → 4K 字幕版 → 放进选题文件夹（旧成片挪到 out/<ep>-上一版/）；--changes 只列上次交付以后改过的渲染输入和提交
python3 scripts/mix.py <粗剪.mp4> out/<ep>-full.mp4 out/<ep>-mix.wav --report out/<ep>-mix.md   # 单独混音（deliver.py 里就是这一步）
python3 scripts/deliver.py <ep> --bgm <配乐> | --no-bgm [--bgm-db -2]                 # 混 BGM：不写 --bgm 就用选题文件夹 BGM/ 里唯一的音频（没有照旧不混），有人声处自动压低、停顿和换章处抬起；mix.py 也认 --bgm / --bgm-db（数值见 audio-mix.md「BGM」）
python3 scripts/import_sfx.py                                                           # 音效库入库
python3 scripts/flicker_scan.py <成片.mp4> [--strict]                                   # 查局部闪动（一行字跳 1–2 px 又跳回、某一块闪一下）：列时间、帧号、像素框；只提醒，--strict 有疑似退出 1
python3 scripts/lab.py cards                                                            # 卡片 + 数值动效验证台 → out/stylelab/cards-sheet.jpg
python3 -m pytest tests/                                                                # 回归：检查脚本、P0 修复、重剪换算、混音、起点表自动对齐
```

全片走 `scripts/render_seq.py`：并行出图片序列 → 查花屏（可疑帧重渲比对）→ 编码 → 合音频。中途崩了重跑同一条命令接着渲；留下的帧或全片比渲染输入（photo.json、时间轴、custom.tsx、脸轨、模版参数、代码、字体、Remotion 版本、入库的图和音效）旧，自动作废重渲，`--fresh` 强制从头。浏览器必须是 Remotion 自带的 chrome-headless-shell（`remotion.config.ts` 默认）：本机 Chrome 会随机出花屏帧（整帧缩成 3×3 平铺、叠字丢失）。`python3 scripts/glitch_check.py <成片.mp4>` 可单独查花屏。

## 字体

五款打包在 `assets/fonts/`（woff2，裁成常用字集，免费商用）：得意黑（标题、栏目名）、阿里妈妈数黑体（所有数字）、寒蝉锦书宋 Heavy（定义卡大词 `font: "song"`）、霞鹜文楷 Medium（对白 `quote: true`）、思源黑体（小字、字幕）。`src/photo/kit.tsx` 的 `FONTS` / `useFonts` 统一加载。

## 画面区域

`box` / `origin` 可以写区域名（`TL TC TR / ML MC MR / BL BC BR`，整行 `TW MW BW`），拼图上叠着同一套网格和 y = 820 字幕线。见 `references/photo-json.md`。

## 音效

- 原文件放 `工具/音效库/`，文件名里带类型词即可（whoosh、pop、impact、swipe、tick、ding、riser、flip、cash、error、typing、notify、boom、shutter、ambience…）；同类多个版本，渲染时按帧号随机挑。
- 新增或替换后跑 `python3 scripts/import_sfx.py`：裁首尾静音、按类型限时长；短促的按采样峰值对齐到 −3 dBFS，铺底和连续音（ambience、riser、tick、typing）按响度；写进 `public/sfx/` 和 `src/sfx-manifest.json`。
- 字出现不响，只有变化响；音量和混音规则见 `工具/video-broll-maker/references/audio-mix.md`。

## 时间轴

`timeline.json` 由 `make_timeline.py` 生成，不手改。录前按要点字数估（`source: estimate`，`subs` 是要点开头，只给拼图预览用）；录后按要点起点表 `src/<ep>/starts.json`（`source: starts`，`subs` 取 `--srt` 的字幕条）。时间以粗剪为准（`工具/aroll-prep` 出的粗剪 mp4 + srt + words.json）。
