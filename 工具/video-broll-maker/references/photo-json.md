# photo.json 字段说明

一期一份 `工具/video-render/src/<期号>/photo.json`，由 `src/photo/engine.tsx` 渲染。`new_episode.py` 建空壳；`scenes_from_checklist.py` 按发布清单写骨架（文件已存在时只更新 `style` 和 `folder`，加 `--force` 才整份重写），之后手调；渲之前 `check_ep.py` 查一遍（`render.py` 自动跑）。样例：`src/ai07/photo.json`（《AI经济学》：right 母版、tab / notch / solid 卡、出镜层、custom 模版片子）。下文括号里的默认值都是代码里的。

## 顶层

```json
{
  "ep": "ai07",                                    // 期号 = src/ 下的目录名；卡内小图从 public/<ep>/cards/ 取
  "folder": "AI时事07-一家公司为什么离不开一个人",    // 选题文件夹名（进行中/ 或 已完成/ 下），脚本按它找讲稿卡、发布清单、图片素材
  "roughcut": "粗剪审核通过.mp4",                   // 用户审核通过的粗剪，相对选题文件夹：人声和出镜代理从它来（deliver.py / recut.py 读，引擎不读）
  "badge": "",                                     // 栏目卡上滚到的期号（"12"）；AI经济学写 ""
  "series": "AI经济学",                             // 栏目名，栏目卡第一行用；不写是「100 个经济学原理」
  "photos": "ai07/photos",                         // 底图目录（public/ 下）：S01 → public/ai07/photos/S01.jpg
  "chapterPhoto": "S08",                           // 章节卡的虚化底图
  "style": { ... },                                // 本期视觉方案，见下
  "aroll": { ... },                                // 出镜层，见「出镜层」
  "scenes": [ ... ]
}
```

`folder` 没写时脚本按命名猜（ep12 → `12-100-…`，ai07 → `AI时事07-…`），找不到 check_ep 拦。

## style

```json
"style": {"layout": "right", "enter": "cut", "tint": "#101C2E", "tintOpacity": 0.28, "letterbox": false, "grain": false,
          "theme": {"gold": "#D8B36A", "coral": "#E05A4E", "teal": "#4FB3A8", "bg": "#070B12", "dim": "#B8C2D0"}}
```

| 字段 | 值（默认） | 说明 |
|---|---|---|
| `layout` | `topleft`（默认）/ `right` / `center` / `bottom` | 文字母版：场景不写 `box` / `grad` 时用它的 main 框和压暗侧。topleft：x 90 / y 120 / 宽 900，压左。right：x 760 / 宽 860 右对齐（右边界 1620），压右。center：x 90 / y 300 / 宽 1740 居中，整张压暗。bottom：x 160 / 宽 1600 居中、框底贴字幕线 y 820，压下 |
| `enter` | `blur`（默认）柔切 / `cut` 硬切 / `slideL` 横推 / `zoom` 缩放 | 场景入场。除了硬切，新场景都在上一场上面淡进 8 帧（不暗场），这 8 帧里新场景的字和卡先不出。章节卡固定翻入 |
| `theme` | `{gold, coral, teal, bg, white, dim}` | 本期配色，不写的用默认：gold `#E07B45`、coral `#E85D3A`、teal `#8FBFB0`、bg `#0B0907`、white `#F4EFE6`、dim `#CFC4B6`。`bg` 同时是压暗色 |
| `tint` `tintOpacity` | `#hex` / 0–1（0.35） | 所有照片统一罩一层色（color 混合） |
| `letterbox` | true / false（false） | 2.35:1 黑边，上下各 130 px；开了以后 T 行的框（y < 170）整体下移 40 |
| `grain` | true / false（false） | 胶片颗粒 |

style 由发布清单里的 `<!-- STYLE_DNA ... -->` 生成，认上面这些键（六个配色键直接写在 STYLE_DNA 里）；也可手改。字号、字体、卡片长相、音效规则都是固定的，style 里没有开关。

## 场景

```json
{
  "id": "keyrisk", "name": "关键人风险定义",
  "photo": "S06", "move": "out", "origin": "ML",
  "box": {"card": "notch", "align": "left", "cardW": 860, "label": "定义", "sub": "KEY-PERSON RISK"},
  "boxes": {"tr": "BR", "aside": "BR"},
  "items": [
    {"type": "h", "text": "关键人风险", "at": 0, "delay": 35, "font": "song", "size": 112, "textfx": "gradient", "sfx": "impact", "vol": 0.35},
    {"type": "t", "text": "一家公司的价值", "at": 0, "delay": 93},
    {"type": "h", "text": "过度依赖某一个人", "at": 0, "delay": 127},
    {"type": "h", "text": "判断 · 关系 · 声望", "at": 0, "delay": 235, "until": 0, "untilDelay": 379, "box": "tr"},
    {"type": "h", "text": "成了公司资产的一部分", "at": 0, "delay": 309, "until": 0, "untilDelay": 379, "box": "tr"},
    {"type": "t", "text": "这块我理解得不深 · 讲错欢迎指出", "at": 0, "delay": 379, "box": "aside"}
  ]
}
```

（AI07 的 `keyrisk`：一张 notch 定义卡；右下两行在第 379 帧收掉，同一位置换成一句 aside。）

| 字段 | 默认 | 说明 |
|---|---|---|
| `id` | — | 场景 id（小写英文），和 scenemap.json、时间轴一致 |
| `name` | — | 中文名，拼图标签用（重跑 `scenes_from_checklist.py` 时以它为准写进 scene-names.json） |
| `type` | `photo` | `series` = 栏目卡（见下）。章节卡不用写：scenemap 里 N.0 都是 `chapter`，引擎自动生成（底图 `chapterPhoto` 虚化压暗、「第 N 章」+ 标题 + 一道金线） |
| `photo` | — | 底图 S 编号 |
| `move` | `in` | 推拉：`in` 缓推 / `out` 缓拉 / `still` 几乎不动（1.04→1.06）。幅度按场景时长：每秒 0.6%，夹在 4%–12%。连续三场同图同推拉 check_ep 提醒 |
| `zoom` | — | 直接给缩放 `[起, 止]`，盖过 `move` |
| `origin` | 画面中心 | 推拉中心：区域名（`"ML"`）或 CSS 位置（`"68% 62%"`） |
| `grad` | 跟母版；`center` 场景 `none` | 压暗哪边放字：`left` `right` `top` `bottom` `all`（整张）`none` |
| `dim` | 0 | 整张压暗 0–1 |
| `blur` | 0 | 虚化 px（做底纹用） |
| `pos` | `center` | objectPosition：照片比例不对时保留哪边 |
| `swap` | — | 场景中途换图：`{"at": 1, "delay": 0, "photo": "S02"}`，可再写 `move` `zoom` `origin` `grad` `dim` `blur` `pos`（`grad` 不写跟场景，其余不写取默认）；24 帧交叉淡入 + whoosh |
| `split` | — | 左右分屏：`{"at": [左半出的要点, 右半出的要点], "photos": ["S20A", "S20B"], "pos": ["left center", "right center"]}`；两半各从外侧推进来（24 帧 + whoosh）。字放 `"box": "L"` / `"R"`（默认 x 70 / 1030、y 100、宽 820） |
| `box` | 母版框 | main 文字框：区域名或像素框（见「画面区域」），可以带卡（见「卡片」） |
| `boxes` | — | 命名文字框 `{"名字": 区域名或像素框}`，元素写 `"box": "名字"` 放进去 |
| `center` | false | 居中：main 框默认换成 x 90 / y 110 / 宽 1740 居中，压暗默认 `none`。同时写了 `box` 时，区域名整个替换，像素框只改写了的项 |
| `card` `cardLabel` `cardColor` `cardSub` `cardW` | — | 场景级卡片，只套 main 组（见「卡片」）；`cardW` 对这一场所有带卡的组都生效 |
| `arollSide` `arollPos` `arollSize` | — | 这一场出镜小圆放哪边 / 圆心 / 大小（见「出镜层」） |
| `enterSfx` | `pop` | 场景开头的音效；`null` 不响 |
| `ambience` | — | 整场铺环境声：写音效库里的词（`src/sfx-manifest.json` 里 ambience 的 variant，现有 商场、街道夜晚），`true` = 随机一条；音量 0.2，首尾淡 0.8 秒。库里没有的词 check_ep 拦 |
| `doc` | — | 文档页（见下） |
| `items` | `[]` | 元素，按出现顺序写；空着就是一段呼吸段 |

### 栏目卡（`type: "series"`）

《100 个经济学原理》开场用；AI经济学不放，开场用普通场景。字段：`num`（滚到的序号，默认 `badge`）、`title` 大标题、`tagline` 一句话（认文本标记）、`label`（换掉第一行「像素呼吸 · 栏目名」）、`box`（区域名或像素框，默认 x 90 / y 120 / 宽 900，不跟母版）。场景 id 写 `series`：出镜层默认在 `chapter`、`series` 两个场景隐藏。

节奏：场景不到 3 条要点 → 第一行先出，1.5 秒后序号从 01 滚到本期、同时出标题，再过 1.5 秒出 tagline；3 条及以上 → `at` 1 那条要点出序号和标题，`at` 2 出 tagline。声音：开头 flip（场景自己的 `enterSfx` 照响），序号 tick + ding，tagline cash。场景里别的元素照常渲染。

### 文档页（`doc`）

论文、报告、规定、新闻原文页：场景写 `doc` + 一条 `{"type": "custom", "name": "doc"}`，本期 `custom.tsx` 注册 `DocPage`。分场景表叠字列写了 `[document#N]` 的场景，骨架里已经有 `doc.pages` 和这条 custom。字段、版式、例子见 `document-highlight.md`。

## 画面区域（锚点）

```
TL  TC  TR     TW（整行宽、居中）
ML  MC  MR     MW
BL  BC  BR     BW
```

| 列 | 框 |
|---|---|
| L | x 90，宽 900，左对齐 |
| C | x 510，宽 900，居中 |
| R | x 760，宽 860，右对齐（右边界 1620） |
| W | x 90，宽 1740，居中 |

行：T 框顶 y 120，M 框顶 y 400，B 框底 y 810（字幕线 820 之上）。区域中心（`origin` 用）：x 是 L 540 / C 960 / R 1190 / W 960，y 是 T 280 / M 540 / B 760。

- `box`、`boxes`、`origin`、`swap.origin` 都能写区域名，大小写不限；写错的名字不报错，回落到默认框。
- 像素框 `{"x", "y", "w", "right", "bottom", "align"}` 只写要改的项，其余从默认框补：main 框从母版框（`center` 时从居中框）补，命名框从 x 90 / y 120 / 宽 900 补。写了 `bottom`（框底离画面底的距离）就按底边放，不看 `y`。
- 拼图叠着这套网格和两条红虚线（字幕区 y > 820、抖音图标列 x > 1620），按区域名提意见（「keyrisk 的 aside 从 BR 挪到 TR」）。字组越线 check_ep 拦；`custom` 图表它量不到，关键部分自己守在线内（`kit.tsx` 的 `SAFE_RIGHT_X` / `SUBTITLE_Y`）。依据见 `douyin-safe-zone.md`。
- 出图清单「文字放哪侧」写区域名，`scenes_from_checklist.py` 按场景底图的区域填 `box` 和同侧的 `grad`：TL / ML / BL → `left`，TR / MR / BR → `right`，TC / TW → `top`，MC / MW → `all`，BC / BW → `bottom`。没写区域的图两样都不填，走母版。

## 卡片

一组字装进一张「电影玻璃」卡：磨砂玻璃透出底图、圆角 30、1px 亮边、长投影。不进卡的字还是白字 + 投影压在底图上。

写在框上：`"box": {"card": "tab", "label": "11 月 17 日 · Q3 财报"}`（命名框同理）。框上的卡字段：`card` 种类、`label` 签、`sub` 签旁的小字（notch / paper）、`tabColor` 签色（tab）、`cardW` 卡宽（默认 900）。写在场景上：`card` `cardLabel` `cardColor` `cardSub` 只套 main 组，`cardW` 对这一场所有带卡的组都生效。

| card | 长相 | 用在 | 签 |
|---|---|---|---|
| `notch` | 深色玻璃，左侧一道渐隐的金光 | 前提、定义、边界 | `label` 金色小字（「定义」「前提」），`sub` 英文小字跟在后面 |
| `tab` | 深色玻璃，顶上一枚胶囊签 | 一条数据 | `label` 必写（不写是空胶囊）。签色：不写 = 中性（黑底白字：时间、地域、来源这类），`gold` = 判断，`teal` / `coral` 只给正负对比（当分类色 check_ep 提醒） |
| `solid` | 金色玻璃，黑字 | 结论、揭晓；一期 ≤ 2 次（check_ep 提醒） | `label` 可选，深棕小字 |
| `paper` | 米白玻璃，黑字 | 原文、书、新闻标题、账单；一期 ≤ 1 次。能截到干净原文的用文档页 | `label` 红色小字，`sub` 灰色小字 |
| photo 卡 | 玻璃薄边框住方图，下面中文大词 + 英文金色小字 | 一个实体（公司 / 国家 / 人 / 商品）：`photocard`、`photorow`、`graph` 的图节点 | — |

- 卡宽默认 900（对齐 L 列）。right 母版的框是 x 760、宽 860：卡里的字要左对齐就写 `"align": "left", "cardW": 860`（AI07 这样写），不然卡右边过 1620。
- solid / paper 里 h / t / big 的默认色和 `**…**` 自动换成黑字 / 深棕、去掉投影；这两种卡里别写 `"color": "gold"`（金上金）。notch / tab 里和照片上一样白字 + 投影。
- 出现：卡跟组里最早的那条字一起从侧面滑进来（140 px，轻回弹；居中框从下，框 x > 960 或用 `right` 定位的从右，其余从左），同一刻的字跟卡一起显；组里每条字都写了 `until` 时，卡跟最后一条一起淡出，否则留到场景结束。
- 长相对比：`python scripts/lab.py cards`。

## 元素公共字段

| 字段 | 默认 | 含义 |
|---|---|---|
| `type` | — | 元素类型，见下表 |
| `at` | 0 | 场景内第几条要点开始时出现（0 起，= 时间轴里这一场 `steps` 的下标） |
| `delay` | 0 | 那条要点开始后再过几帧（30 帧 = 1 秒）；同一条要点里的先后用它排。挂了 `word` 的字由脚本写，别手改 |
| `word` | — | 字踩在哪个词上：写口播里的词（`"word": "抽签"`），`python scripts/word_delays.py <期号>` 在这条要点的逐字时间里找到它、把 `delay` 写成「词开口前 3 帧」（砸入 7 帧、盖章 6 帧：落定那帧 = 开口）。词在这条要点里出现不止一次时加 `nth`（第几次，1 起）。词找不到、`delay` 没重算 check_ep 拦；`recut.py` 重剪后按新转写重新对。只管 `delay`：`until` / `strikeAt` 照旧手填 |
| `nth` | 1 | 和 `word` 一起用：这条要点里第几次出现的那个词 |
| `until` | 不收 | 第几条要点开始时收掉：提前 8 帧淡出，下一条字到点时位置已经空了。两组字叠在一起、字被挤进字幕区都会被 check_ep 拦，靠它收 |
| `untilDelay` | 0 | 和 `until` 一起用：那条要点开始后再过几帧收（最晚到下一条要点开头） |
| `box` | `main` | 放进哪个命名框 |
| `size` `color` | 按类型 | 字号（见下表）、颜色（见「颜色」） |
| `font` | 按类型 | 换字体：`song` 锦书宋 / `kai` 文楷 / `num` 数黑体 / `sans` 思源黑 / `title` 得意黑。h / t / tag / big 认（带 `quote`、`stagger` 时不认） |
| `quote` | false | 对白：文楷，h / t 加金色引号、tag 加引号，原文自带的引号自动去掉。分场景表叠字写成「“……”」或「人名：……」，骨架自动标上 |
| `sfx` | 按类型 | 出现时的音效名，`null` 不响；哪些元素认见「音效」 |
| `vol` | 0.3（impact 0.45） | 音量 0–1 |
| `dir` | 按框 | 只有 `photocard` 认：从哪边滑入 `left` / `right` / `up` / `down` |

## 元素类型

| type | 字段（默认） | 用途 |
|---|---|---|
| `h` | `text` `size`(88) `color`(white) `strikeAt` `strikeDelay` `stagger` `em` `textfx` | 得意黑大字。`strikeAt: n` 第 n 条要点时一道红线划掉（带 swipe），`strikeDelay` 那条开始后再过几帧划；`stagger: 3` 逐字上浮（每字错 3 帧；这时文本标记不解析，用 `em: [起, 止)` 给第几到第几个字上强调色，一期 ≤ 2 次）；`textfx`：`outline` 空心、`gradient` 渐变（一期 1 次）、`reveal` 从左擦出；`quote` 时字号默认 52 |
| `t` | `text` `size`(44) `color`(dim) | 小字说明、英文副题；`quote` 时字号默认 48 |
| `tag` | `text` `size`(42) `color`(gold) `dark` | 标签块：`color` 是底色、字是深色；`dark: true` 深底白字 |
| `stamp` | `text` `size`(60) `color`(coral) `rotate`(-5) | 印章：从 3 倍越落越快砸下，第 6 帧落定 |
| `big` | `text` `size`(180) `color`(gold) | 大数字 / 大词；纯数字自动走数黑体 |
| `count` | `to` `from`(0) `prefix` `suffix` `decimals` `dur`(40) `size`(150) `color`(gold) `before` `label` | 数字滚动，出现后 6 帧开滚。`before: "85"` 先显示 85 →，再滚；`label` 前面的小字；`decimals` 不写时整数 0 位、否则 1 位 |
| `nums` | `items: [{label, value, color}]` `arrow`(→) `size`(120) | 一排数（30 → 20 → 5）每 14 帧出一个，后一个字号小 8；`value` 默认白 |
| `stack` | `items: [{big, small, color}]` `w`(820) | 叠卡因果链：每 12 帧出一张、错开叠放，最后一张金底；`big` 默认 teal，`small` 超宽走省略号 |
| `compare` | `left` `right` `mid`(vs) `size`(72) | 左右两组字对比 |
| `photocard` | `img` `title` `sub` `w`(420) `imgH`(宽 × 0.72) | 一个实体一张 photo 卡：`img` 是 C 编号，`title` 中文大词，`sub` 英文小字 |
| `photorow` | `cards: [{img, title, sub, at, delay}]` `w`(380) `gap`(28) | 2–4 张 photo 卡并排。卡的 `at` 是相对本元素 `at` 的要点偏移，`delay` 是那条开始后几帧；都不写就跟本元素一起出、每张错 3 帧；左半从左、右半从右滑入 |
| `odometer` | `from` `to`（字符串）`size`(126) `color`(gold) `dur`(24) `label` | 里程表：每位数字各自滚，右位先动、左边每位晚 3 帧，非数字字符不动（`"¥16" → "¥23"`、`"2011" → "2024"`） |
| `flap` | `from` `to` `size`(88) `color`(dim) `toColor`(gold) `label` | 翻牌（16 帧）：一个判断被另一个替换（「涨得离谱」→「只涨了 6%」），和 `strikeAt` 同义、另一种长相 |
| `slam` | `text` `size`(180) `color`(gold) `label` | 大数从 2.8 倍越落越快砸到 1 倍，第 7 帧撞上、震 6 帧。本期核心数字，一期 ≤ 2 次（check_ep 提醒） |
| `rank` | `rows: [{id, label, value, color}]` `orders: [[id…], …]` `orderAt` `hi` `w`(框宽) `rowH`(92) `size`(44) | 排名：`orders[0]` 是初始顺序，到 `orderAt[i]` 那条要点换成 `orders[i]`（不写 = 从本元素 `at` 起每条要点换一次）；24 帧换位，往下的右移、往上的左移；`hi` 高亮那一行 |
| `units` | `n` `unit`(`person` / `bill` / 任意字符) `cols`(10) `size`(48) `max`(50) `label` `color`(gold) | 实物堆叠：约 40 帧落完，从下往上填；超过 `max` 的写 `+N`；一个单位代表多少写进 `label` |
| `fill` | `pct` `from`(0) `w`(160) `h`(320) `color`(gold) `label` `horizontal` `showPct`(true) | 液面 40 帧从 `from` 升 / 降到 `pct`%，数跟着滚。从满到空写 `from: 100, pct: 0`；来源只有口径（「刚过一半」）时 `showPct: false`、口径写进 `label`，`pct` 只管液面高度 |
| `graph` | `nodes: [{id, x, y, w, at, delay, img, title, sub, text}]` `edges: [{from, to, at, delay, label, color}]` `w`(框宽) `h`(600) | 关系图：节点是 photo 卡（有 `img`）或 notch 字卡（`text`），坐标相对框左上，宽默认 360；节点的 `at` / `delay` 同 photorow 的卡。连线默认在两端都出现 10 帧后从 from 长到 to（24 帧，带光晕，默认金色），写了 `at` 就按 `at` + `delay`；`label` 写在线中间 |
| `stagger` | `text` `em` `size`(88) `stagger`(3) | 等于 `h` 加 `stagger`，但没有 color / textfx / 划线；新写用 h |
| `sfx` | `name` `variant` `dur` `endAt` `fade` `vol`(0.35) | 单独一个音效（见「音效」） |
| `custom` | `name` | 本期 `custom.tsx` 里注册的组件：铺满画面，压在照片上、字下面；组件拿到 `steps` / `step` / `dur` 和场景配置 |

- 一行字超过框宽（卡里是卡宽减内边距）会自动折行：h / tag / big 这类 check_ep 拦，t 提醒。拆句或砍字，别缩字号。字号也别往小了写：抖音里竖着拿手机看横屏，画面只有 0.5625 倍，字号不到 34（手机上 19 px）check_ep 提醒；图表里 22–30 的标注在手机上就是看不清的，`render.py <期号> phonesheet` 出一张手机拼图自己看。
- 画面字不是字幕：有成片或粗剪的中文字幕时，check_ep 把每条纯字和出字前后 4 秒的字幕比，整句是字幕子串的、一场里几条都是口播原句的纯文字清单都提醒；带数字、概念名（`font: song`、讲稿卡标题和事实核对里的原理名）、对比（`compare` / `split` / `strikeAt` / 只差一两个字的一对）、结论（金色、solid、slam、stamp、`**`）、开场钩子、对白、下期预告那一场放过。
- 同屏文字 ≤ 2、每条 ≤ 8 字（数字不算）、整期每分钟 ≤ 4 条（check_ep 提醒）。同屏的数法：除 `sfx` 外每个元素算 1；`stack`、`graph`、`custom` 图表是图，整张算 1，图里的每个词（stack 的 big / small、graph 节点上的字、实体卡标题）也 ≤ 8 字；文档页整张算 1，短译另算 1；实体卡 `photocard` / `photorow` 是图，不算；卡片本身不算。
- 数值动效（`odometer` `flap` `slam`）一场只用一种（check_ep 提醒）。
- 画面 8 秒没变化 check_ep 拦（录前只提醒）。算变化的：换场景、出字、收字、换图、分屏、划线、排名换位、graph 节点（和写了 `at` 的连线）、文档页每一拍、出镜切换；`custom` 片子和出镜全屏 / 半屏整段算在动。

## 文本标记

| 写法 | 效果 |
|---|---|
| `**十几个人**` | 金色强调（solid / paper 卡里是深棕） |
| `[[值 30 杯]]` | teal（好的那边） |
| `((只值 5 杯))` | coral（坏的那边） |
| `~~还差几个人？~~` | 一道红线划掉，字色不变 |
| `\n` | 换行 |

认标记的：h / t / tag / big / slam 的 `text`，compare 的 `left` `right`，flap 的 `from` `to`，photo 卡的 `title`，graph 字卡的 `text`，栏目卡的 `tagline`。不认：stamp、带 `stagger` 的 h、各元素的 `label` 和数值。

## 颜色

`color`、`toColor`、`tabColor`、`cardColor`，`nums` / `stack` / `rank` 每项的 `color`，`graph` 连线的 `color`，都可以写本期 theme 的名字（`white` `dim` `gold` `teal` `coral` `bg`）或 `#hex`。

- `gold` 是本期强调色：一场只给一处金色大字（字号 ≥ 88、写了 `"color": "gold"` 或带 `**…**` / 渐变字的 h / big，以及金色的 slam / count / odometer；两处以上 check_ep 提醒）。
- `teal` 正面 / 增长、`coral` 负面 / 问题：只用在正负对比，不当装饰色、分类色。

## 字体

五款字体各管一个岗位，一期之内不要再加（都在 `assets/fonts/`，免费商用）：

| 岗位 | 字体 | 怎么用 |
|---|---|---|
| 大字 `h`、章节卡和栏目卡的标题、烧进 4K 版的字幕 | 得意黑 | 默认，不随期换 |
| 数字：`big`（纯数字）、`count`、`nums`、`odometer`、`slam`、`stack` 的大数、排名序号和数值、液面百分数、栏目卡序号 | 阿里妈妈数黑体 | 自动 |
| 定义卡大词 | 寒蝉锦书宋 Heavy | `"font": "song"`，一期一两次 |
| 对白、栏目卡上的「像素呼吸」 | 霞鹜文楷 Medium | `"quote": true` |
| 小字 `t` / `tag`、卡片签、图表标注、核对版字幕 | 思源黑体 | 自动 |

## 音效

只有「变化」响，字和卡出现不响：

| 什么时候 | 响什么 |
|---|---|
| 场景开头 | `enterSfx`（默认 pop）；章节卡 flip；栏目卡 flip，序号 tick + ding，tagline cash |
| 换图 `swap`、分屏 `split`、出镜层切换、文档页滑入 | whoosh |
| `strikeAt` 划线 | swipe |
| 元素出现（默认；`sfx` 可以换，`null` 关掉） | `stamp` stamp（落定那一帧）、`big` / `count` ding、`compare` swipe、`nums` 每个数一声 drop |
| 元素自带（改不了） | `odometer` tick、`flap` flip、`slam` impact（撞上那一帧）、`units` drop、`fill` riser；文档页翻页 flip |
| 不响 | `h` `t` `tag` `photocard`：写了 `sfx` 才响；`photorow` `stack` `rank` `graph` `custom` 和带 `stagger` 的 h 不认 `sfx`，要声音另写一条 `sfx` 元素 |

- 声音落在场景前 2 帧内的元素不响（换场景已经有声音）；非硬切场景的字要等 8 帧交叠走完才出，那时照响。
- 出镜层切换落在场景开头 ±3 帧、那一场自己有开头音效时不响；小圆之间换位置、换大小不响。
- `sfx` 元素：`name` 音效名；`variant` 同类里挑哪条（按入库文件名里的词，如环境声的「商场」）；`dur` 最多放几秒；`endAt` 让声音在场景内第几帧放完（场景起点 = 0，riser 用它对准揭晓那一帧）；`fade` 首尾淡入淡出秒数；`vol` 默认 0.35。
- 音效名见 `src/sfx.tsx` 的 `SfxName`，文件来自 `工具/音效库`（`import_sfx.py` → `src/sfx-manifest.json`）；库里还没有的 stamp / drop / page / click / bell / crowd / machine 借相近的（stamp、drop → impact，page → flip，click → tick，bell → ding，crowd、machine → 环境声）。

## 出镜层 `aroll`

用户的出镜视频叠在 B-roll 上，独立一层、按要点 id 切换，不碰场景排版。写在顶层：

```json
"aroll": {
  "src": "ai07/aroll.mp4",
  "idle": "bubble",
  "bubbleView": 0.66, "bubbleFaceAt": 0.34,
  "hideOn": ["chapter", "series", "title"],
  "cues": [
    {"at": ["0.1", "0.2"], "mode": "full", "max": 2.3},
    {"at": ["1.2", "1.3"], "mode": "half"},
    {"at": ["3.8", "end"], "mode": "half"}
  ]
}
```

（AI07 的写法，cues 只摘了三条。）

| 字段 | 默认 | 说明 |
|---|---|---|
| `src` | — | public/ 下的出镜代理：从 `roughcut` 转的 1080p、30 fps、静音视频，和时间轴同一条时间线、从 0 秒对齐（代理和粗剪帧数对不上 deliver.py 会停）。人声由 deliver.py 从粗剪混进成片 |
| `idle` | `bubble` | cue 之外的状态：`bubble` 小圆 / `hide` 不出现 |
| `cues` | — | `[{"at": [起, 止), "mode": …, "max": 秒}]`：`at` 是要点 id（`"0.1"` 从第 0 帧算，止写 `"end"` 到片尾），`max` 最多几秒（只想在一条长要点开头露一下时写）。id 时间轴里没有 check_ep 拦 |
| `hideOn` | `["chapter", "series"]` | 这些 id 的场景整段隐藏（章节卡、栏目卡），不用写 cue |
| `layout` | `style.layout` | 只用来定小圆默认放哪边 |
| `bubble` | `{"d": 260}` | 小圆直径；写 `x` `y` 会把两边的默认圆心都换掉 |
| `face` | `[0.5, 0.42]` | 没有脸轨时脸在 A-roll 画面里的位置（比例：x 脸的水平中心，y 两眼连线） |
| `bubbleView` | 0.62 | 小圆直径装下 A-roll 画面高度的多少：0.62 ≈ 头到胸口；头顶贴近画面上沿的机位调大（AI07 0.66），不然头发被圆切掉 |
| `bubbleFaceAt` | 0.32 | 两眼放在圆里从上往下的位置；`bubbleView` 调大时跟着到 0.34 左右 |
| `halfView` | 1 | 半屏卡只显示 A-roll 画面上面这一截；原片底部烧了字幕时写 0.8 |
| `ring` | true | `false` 去掉小圆的暖白细边和投影 |

跟脸：`python scripts/aroll_face.py <期号>` 逐帧找脸 → `src/<期号>/aroll-face.json`，并重写 `src/photo/faces.ts`；有脸轨时小圆和半屏卡逐帧按它把人对到中间（跳剪那一帧取景跟着硬切），`face` 不用。`render.py` / `render_seq.py` 渲出镜层合成前自动补跑（没有脸轨或代理换过）。

| mode | 长相 | 用在 |
|---|---|---|
| `full` | 全屏 | 开场第一条要点（观众先见人）、第一人称判断（「我猜」「我自己的感受」）、结尾 |
| `half` | 左侧 640×720 圆角卡（x 60–700、y 90–810，金色细边）。只配 right 母版：别的母版字从 x 90 起，会被盖（check_ep 拦） | 讲自己经历、带情绪的段落，又不想丢掉 B-roll 的字 |
| `bubble` | 直径 260 小圆，3px 暖白细边 + 软投影，默认取半身 | 数据、历史、图表段：B-roll 是主角，人在角落 |
| `hide` | 不出现 | 章节卡、栏目卡（`hideOn`） |

小圆放哪：

- 默认：`layout` 是 right（字在右）→ 左下，圆心 (220, 650)；其他 → 右上，圆心 (1770, 290)，整个圆在 x 1640–1900，落在不放字的抖音图标列里，不碰任何母版的字。
- 场景写 `"arollSide": "left"` / `"right"` 换边；`"arollPos": [x, y]` 直接给圆心。
- 右下不能放：抖音右侧图标列和「全屏观看」按钮压在那里，圆心 x > 1500 且 y > 600 check_ep 拦（依据见 `douyin-safe-zone.md`）。小圆压到字也拦。
- 放大：场景写 `"arollSize": "m"`（1.3 倍 = 338）或 `"l"`（1.6 倍 = 416）。外沿贴住默认小圆的外角往画面里长，不出画、不进字幕区：右上 m 占 x 1562–1900 / y 160–498，l 占 x 1484–1900 / y 160–576；左下 m 占 x 90–428 / y 442–780，l 占 x 90–506 / y 364–780。多出来的部分进了字列和照片那一侧：topleft 母版只用 L 列（x ≤ 990）的场景放得下，有 TR / MR / TW 字的别放大；right 母版的左下圆放大会碰 L 列和 BL 的字。写了 `arollPos` 就以它为圆心原地放大。

切换（24 帧，慢进慢出）：bubble ⇄ full 是圆形 iris，圆从小圆位置长大到盖满屏 / 缩回，边上一圈白光跟着扩；进 half 是卡从左 wipe 开、前沿一道亮线，小圆缩进卡里脸的位置；出 half 是圆从卡里的脸长出来；小圆之间换位置、换大小平滑滑过去。每次切换 whoosh（不响的情况见「音效」）。

- 节奏：每段 bubble 别超过 40–60 秒，中间切回 full 露 6–10 秒，不然像配音 PPT。
- 查表：`python scripts/aroll_cues.py <期号>` 打印每段的模式、要点、时间、开头那条字幕。
- 合成：有 `aroll` 时多出 `<合成名>Full`（交付用）/ `FullCheck`（带字幕）/ `FullSheet`（拼图），合成名由期号推（ai07 → Ai07）；`render.py <期号> aroll | arollcheck [秒数] | arollsheet | arollclip <起帧> <止帧>`。

## 卡内小图（C 编号）

`photocard` / `photorow` / `graph` 的 `img` 写 C 编号，图从 `public/<ep>/cards/<编号>.jpg` 取，和场景底图分开：

- 出图清单最后一段「卡内小图」列编号 `C01`、`C02`…；方形（或 4:3），主体居中，纯色或虚化背景，不要文字。
- 入库：`python scripts/import_cards.py <图片文件夹> <期号> --need <发布清单.md>`：1:1 中心裁切、长边 900（`--ratio 1.33` 裁 4:3），`--need` 列出还缺哪几张。
- 国旗、品牌 logo 不用真图（版权），用字卡（graph 节点写 `text`、不写 `img`）。

## 套路

- **开场**：第一条要点出镜全屏（cue `full` + `max` 几秒），接一张 tab 卡：签写时间、地点，卡里一个数 + 一句反转（AI07 `open`）。底图有现场感时铺 `ambience`。
- **否定旧判断**：`h`（dim）写旧判断，`strikeAt` 下一条要点划掉（同一条要点里划：`strikeAt` 写当前这条 + `strikeDelay`），接 `h` 大字揭晓、`"sfx": "impact"`；或者用 `flap`。
- **定义 / 前提**：notch 卡，`label` 写「定义」或「前提」、`sub` 写英文；大词 `h` 加 `"font": "song"`，要更重再加 `"textfx": "gradient"`（一期一次）（AI07 `keyrisk`）。
- **一条数据**：tab 卡，签写时间 / 地域 / 来源类别（中性不写颜色），卡里两三行（AI07 `earnings`）。
- **结论**：solid 卡（一期 ≤ 2，AI07 `moat`）；不进卡就 `"center": true` 居中，`t` 一行 + `h` 大字。
- **同一块地方换内容**：前面的字写 `until` + `untilDelay`，收到新字出现那一帧（AI07 `board`、`keyrisk`）。
- **呼吸段**：场景 `items` 留空（AI07 `doubt`），或前面的字全收掉，留 3–5 秒给出镜和底图。
- **数字一路变化**：`nums` 一排，或 `custom` 柱状图。
- **价格 / 年份变了**：`odometer`；**旧判断被新判断替掉**：`flap`；**本期那一个数**：`slam`（AI07 `price`）。
- **一个实体登场**：`photocard`；两三个并列比较：`photorow`。
- **几个群体谁先走 / 谁更敏感**：`rank`，`hi` 指向本期主角那行。
- **人数 / 钱数**：`units`（`person` / `bill`），一个单位代表多少写进 `label`。
- **占比**：`fill`。
- **三件事 / 因果 / 关系**：`graph`，中心一张字卡，周围 photo 卡，边上写一句关系。
- **分屏对比**：`split` + `"box": "L"` / `"R"`，各放 tag + 两条字。
- **结果揭晓**：`count` 带 `before`（85 → 120+），再写一条 `sfx` riser，`endAt` 卡在数字出现那一帧。
- **下期预告**：开场图 `"blur": 6, "dim": 0.5, "center": true`，`tag` 写「下期」+ 两句。

## 时间轴（timeline.json）

`make_timeline.py` 生成，不手改。

- `scenes[]`：`{scene, from, dur, steps}`，`from` / `dur` 是帧；`steps[i]` = 场景内第 i 条要点开始的帧（相对 `from`）。章节卡场景带 `chapter` `title`，只有 N.0 一个 step，至少显示 2.2 秒（盖住新一章第一条要点的开头）。
- `points`：`{要点 id: 开始帧}`（全片帧号），出镜 cue 按它换算。
- `total`：最后一句说完再加 2 秒。
- `source`：`estimate` 录前按讲稿卡字数估（默认每分钟 200 字）；`starts` 录后按 `src/<期号>/starts.json` 要点起点表（`starts_from_words.py` 出建议稿）。
- `subs`：只给拼图和核对版预览：estimate 时是「要点 id + 要点开头」，starts 加 `--srt` 时是字幕条。
- 元素的 `at` 就是 `steps` 的下标，同一条要点里的先后用 `delay`；`custom` 组件里用 `at(p, i)` 取第 i 条要点的帧、`p.step` 取当前到第几条。
- 录的时候跳过的要点和下一条同一帧（`steps` 里两个值一样），挂在它上面的字会和下一条的字一起出：删掉或改挂。跳过的要点是某个场景的起始要点时，那个场景时长 0，不出现。
- `at` / `until` / `strikeAt` / `swap.at` / `split.at` 超出这一场的要点数 check_ep 拦（讲稿卡增删过要点就挪下标）。

## 试验效果（2026-12，默认关）

四样新画面，先拿 12 期出了样张给用户挑（`工具/video-render/out/_samples/README.md`）；都不写就和以前一模一样，用户挑中哪样再在正式的期里写。样张用的是渲染时的覆盖参数（`stills.mjs --props <json>`、`render.py … --props=<json>`，格式见 `src/photo/register.tsx` 的 `FxOverride`），不改期的 photo.json。

### 镜头层 `style.lens`

全片罩一层「摄像机」：四角暗角、一侧打来的光、亮处光晕、只在画面边缘的轻微色散、细胶片颗粒。

```json
"style": {"lens": 1, "lensLight": "right"}
```

| 字段 | 值 | 说明 |
|---|---|---|
| `lens` | 不写 / 0 = 关；1 = 默认强度；0.5–2 调强弱 | STYLE_DNA `lens=1`。暗角、侧光、光晕、色散、颗粒的量都乘这个数 |
| `lensLight` | `left` / `right` / `top` / `bottom` | 光从哪边打来；不写 = 这一场压暗（放字）那一侧的对面，整张压暗或不压暗就从上面来。STYLE_DNA `lensLight=right` |

- **罩在哪一层**：只罩在照片上（底图、换图、章节卡的虚化底），在图表、文档页、字、卡、出镜小圆之下。字和图表是后期加的字，不是镜头拍出来的：暗角压到字上对比度掉、色散和光晕压到字上会糊（文章里踩过的坑）；文档页要读原文；出镜小圆本身就是相机拍的。颗粒例外，和原来的 `grain` 一样罩在字上（开了 `grain` 用它的 0.12，没开按 `lens` 给 0.1）。
- 做法：暗角、侧光是照片上两层渐变（侧光 screen）；光晕是照片的半分辨率副本拉高对比再模糊、screen 叠回去，只有亮部发光；色散只在画面边缘的椭圆遮罩里，先抹掉红 / 蓝通道再加回放大 / 缩小过约 3 px 的红 / 蓝副本，中间的主体不碰。分屏 `split` 的两半只有暗角和侧光。
- 代价：光晕 + 色散要多画三份照片，每帧约 +60%（12 期 90 帧的片段，并发 2：关 ≈ 200 ms/帧，开 ≈ 330 ms/帧；光晕约 +20%、色散约 +25%，暗角侧光颗粒几乎不花；全片约 15 分钟 → 24 分钟）。

### 字压在主体后面：元素 `behind`

把底图的主体（人、物）抠出来，这条字放在主体后面、背景前面，主体挡住字的一小部分。

1. 抠像：`python scripts/subject_masks.py <期号> S03 S08 --preview` → `public/<期号>/masks/S03.png`（RGBA，alpha = 主体；`out/_masks/` 里是染色预览，核一眼抠得对不对）。模型 BiRefNet 通用轻量版（rembg 导出的 ONNX，MIT，224 MB），放 `E:\models\pixel-breath\`（纯英文路径；环境变量 `PB_MODELS` 改），用系统 Python 的 onnxruntime 在 CPU 上跑，一张 6 秒。遮罩和 `public/` 一样不进 git，换机器、换图重跑。
2. 元素写 `"behind": true`：

```json
{"type": "slam", "text": "只差 21 块", "box": "gap", "at": 0, "delay": 308, "behind": true}
```

- 叠放：照片 → 这条字 → 主体抠图（和照片同一张图、同样的推拉、origin、压暗，只留遮罩里的部分）→ 其余元素。只抠底图 `photo`，换图 `swap` 以后主体层跟底图一起淡掉；`custom` 图表画在主体层下面。
- 卡里的字不拆（check_ep 提醒）；没有遮罩 check_ep 拦，引擎拿不到遮罩就不画主体层（字照常在最上面）。
- 主体最多挡字的 18%（参考「人后大字」：头最多挡 18%），超了 `check_ep.py` 提醒，完全没碰到也提醒（白写）。比例 = 字的估算框里落在遮罩内的像素占比，按出现、中途、收走三个时刻的推拉取最大；`python scripts/behind_check.py <期号>` 直接打印每条的比例。逻辑在 `scripts/behind_check.py`。

### 字按角色入场：`style.textEnter` / 元素 `enter`

现在字一律渐显（10 帧）。`"textEnter": "role"`（STYLE_DNA `textEnter=role`）以后按元素的角色挑：

| 入场 | 给谁 | 怎么动 | 帧 |
|---|---|---|---|
| `slam` 砸入 | 核心大词：`big`、字号 ≥ 112 的 `h`、渐变字、`font: song` | 从 2.8 倍越落越快砸到 1 倍、模糊同时清掉；和 `slam` 元素同一条曲线（`numfx.tsx` 的 `slamMotion`），抖动轻一点、不响 | `DUR.slam` 7 |
| `wipe` 墨迹扫出 | 左右对照的大字：`compare`、分屏 `L` / `R` 框里的字 | 从左往右扫出，前缘 25% 渐变当虚化 | `DUR.wipe` 14 |
| `rise` 上浮 | 小标题、说明字：88 档的 `h`、`t`、`count` | 往上浮 0.25 倍字号（≤ 24 px）、清掉模糊、同时淡入 | `DUR.rise` 12 |
| `pop` 弹出 | 小物件、名牌：`tag` | 从 0.7 倍弹到 1 倍，过冲约 1.5%（`easeOutPop`），别的入场都不回弹 | `DUR.pop` 12 |
| `cut` 硬换 | 踩着节拍换的字：别的字正好在这一刻收掉（`until` 到点）的那条 | 直接出现 | 0 |

- 元素上写 `"enter": "rise"`（五种名字或 `fade`）单独覆盖；不开 `textEnter` 也生效。
- 自带动作的不管：`stagger`、`textfx: reveal`、`stamp`、数值动效、卡壳，以及跟卡一起出的第一批字。
- 相邻两组不用同一种：换到另一组（另一个 box）时和上一组一样就换一种（上浮 ⇄ 墨迹扫出，砸入 / 弹出 → 上浮）；元素自己写的 `enter` 不动。
- 同一组里同一刻出发的几条：第 i 条晚 3 帧出发，一起停稳。移动的行程都很小（上浮 ≤ 24 px，扫出不动位置）。
- 停稳以后不留 transform / filter / 遮罩，那一帧起和渐显版一个像素都不差。

### 一镜到底转场：场景 `transition`

写在被进入的这一场上，盖过本期的 `style.enter`：

```json
{"id": "now", "transition": "zoomThrough", "transitionBox": {"x": 90, "y": 60, "w": 1530, "h": 760}, ...}
```

| 值 | 怎么动 | `transitionBox`（那一块） | 帧 |
|---|---|---|---|
| `zoomThrough` | 镜头推进上一场画面里的一块（屏幕、文档页、一个框），它铺满后变成这一场：两层同一台镜头推，这一场在框里淡出来 | 在上一场的坐标里。不写：上一场是文档页就是页窗口（x 90 / y 60 / 1530×760），否则画面中央 60%（384,216 1152×648） | `DUR.through` 18 |
| `shrinkInto` | 上一场缩进这一场里的一块（卡、框、屏幕）：镜头从框里拉回整幅，上一场缩着淡掉 | 在这一场的坐标里。不写：这一场的 main 文字框按 16:9 取 | `DUR.through` 18 |
| `flip` | 整个画面像牌一样翻过来，背面是这一场；翻到侧面那一帧底下垫着压暗的上一场，不空 | — | `DUR.turn` 26 |

- `transitionBox` 写区域名（`"MR"`，按 16:9 取高；B 行按底边算）或像素框 `{x, y, w, h}`。框不是 16:9 时按盖满算倍数。
- 不改任何场景的起止帧：转场只占这一场开头的那几帧，上一场在这个窗口里被画在这一场的 Sequence 里（帧号接着它自己的 dur 往后数）；改剪点以后照样对得上。这几帧里这一场的字和卡先不出（和交叠淡化一样的 hold）；`check_ep.py` 的字出现时间还按 8 帧算，差 10 帧左右。
- 都用 easeInOut；默认（不写）还是 8 帧交叠淡化。上一场正好在结尾那几帧响的音效，翻面时会和垫着的那份一起响两遍（极少见）。
- zoomThrough 默认框按 photo.json 里的上一场找，中间隔着章节卡的自己写 `transitionBox`；进章节卡（`chapter`）别写转场。
