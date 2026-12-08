// 通用照片场景引擎：每期只写一份 photo.json（场景 → 照片、推拉、每句出什么字、字放哪），这里负责渲染。
// 特殊图表（柱状图、表格）写在 src/epN/custom.tsx，在 photo.json 里用 {"type":"custom","name":"..."} 引用。
// 字段说明见 工具/video-broll-maker/references/photo-json.md
import React, {useEffect, useState} from 'react';
import {AbsoluteFill, Img, continueRender, delayRender, interpolate, prefetch, staticFile, useCurrentFrame} from 'remotion';
import {Theme, useC} from '../ui';
import {CountUp, Enter, EnterHoldCtx, FadeIn, Rect, Sfx, SfxName, Stamp, STAMP_LAND, StrikeLine, TextEnter, TextEnterKind, TransitionKind, TransitionSpec} from '../fx';
import {at, Box, BoxSpec, CardKind, useInk, Em, FONTS, FontKey, Grad, H, P, Photo, PHOTO_THEME, Quote, REGIONS, SHADOW, T, Tag, TITLE_FONT, regionBox, regionOrigin, SAFE_RIGHT_X} from './kit';
import {DUR, clamp, easeIn, easeInOut, easeOut} from './motion';
import {CardEnter, CardShell, Graph, GraphEdge, GraphNode, TPhoto} from './cards';
import {Fill, Flap, Odometer, Rank, RankRow, Slam, StackUnits} from './numfx';
import {DOC_WIN} from './docpage';
import type {ArollSize, ArollSpec} from './aroll';
export type {BoxSpec, CardKind} from './kit';

// ---------- 类型 ----------
type Dir = 'left' | 'right' | 'up' | 'down';
// font：单个元素换字体（title 得意黑 / song 锦书宋 / kai 文楷 / num 数黑体 / sans 思源黑）；quote：对白，走文楷 + 金色引号
// at / until / swap.at / strikeAt / orderAt 都是场景内第几条要点。同一条要点里的先后：delay = at 那条开始后再过几帧出，untilDelay = until 那条开始后再过几帧收
// 试验（默认关）：behind 这条字压在底图主体后面（场景的底图要有 public/<ep>/masks/<图>.png，见 scripts/subject_masks.py）；enter 单独指定这条字的入场（见 fx.tsx TextEnter）
type Base = {at?: number; delay?: number; until?: number; untilDelay?: number; dir?: Dir; box?: string; sfx?: SfxName | null; vol?: number; font?: FontKey; quote?: boolean; size?: number; label?: string; stagger?: number; textfx?: 'outline' | 'gradient' | 'reveal'; behind?: boolean; enter?: TextEnterKind};
export type Item = Base & (
  | {type: 'h'; text: string; size?: number; color?: string; strikeAt?: number; strikeDelay?: number; em?: [number, number]}
  | {type: 't'; text: string; size?: number; color?: string}
  | {type: 'tag'; text: string; size?: number; color?: string; dark?: boolean}
  | {type: 'stamp'; text: string; size?: number; color?: string; rotate?: number}
  | {type: 'big'; text: string; size?: number; color?: string}
  | {type: 'count'; from?: number; to: number; prefix?: string; suffix?: string; size?: number; color?: string; dur?: number; label?: string; before?: string; decimals?: number}
  | {type: 'nums'; items: {label?: string; value: string; color?: string}[]; size?: number; arrow?: string}
  | {type: 'stack'; items: {big: string; small?: string; color?: string}[]; w?: number}
  | {type: 'stagger'; text: string; em?: [number, number]}
  | {type: 'compare'; left: string; right: string; mid?: string; size?: number}
  | {type: 'sfx'; name: SfxName; variant?: string; dur?: number; endAt?: number; fade?: number}
  | {type: 'custom'; name: string}
  // ---- 2026-10-29 新增：实物卡 + 数值动效 ----
  // photo 卡：一个实体一张。img 是 public/<ep>/cards/<img>.jpg（C01…）；title 中文大词；sub 英文小字；w 卡宽（默认 420）
  | {type: 'photocard'; img: string; title?: string; sub?: string; w?: number; imgH?: number}
  // 一排 photo 卡（2–4 张并排），each 里每张可以自己写 at（相对本元素的 at 偏移几条要点）和 delay（那条开始后几帧）；不写就跟本元素一起出（本元素的 delay），每张错开 3 帧
  | {type: 'photorow'; cards: {img: string; title?: string; sub?: string; at?: number; delay?: number}[]; w?: number; gap?: number}
  // 里程表：from/to 字符串（"¥16" → "¥23"、"2011" → "2024"）
  | {type: 'odometer'; from: string; to: string; size?: number; color?: string; dur?: number; label?: string}
  // 翻牌：旧值翻走新值翻来
  | {type: 'flap'; from: string; to: string; size?: number; color?: string; toColor?: string; label?: string}
  // 砸入的大数：本期核心数字，一期 1–2 次
  | {type: 'slam'; text: string; size?: number; color?: string; label?: string}
  // 排名：rows 固定；orders[i] 是第 i 次换序后的 id 顺序；每到 orderAt[i] 那一句换一次
  | {type: 'rank'; rows: RankRow[]; orders: string[][]; orderAt?: number[]; w?: number; rowH?: number; size?: number; hi?: string}
  // 实物堆叠：n 个 unit（emoji 或字符），cols 列
  | {type: 'units'; n: number; unit: string; cols?: number; size?: number; max?: number; label?: string; color?: string}
  // 液面：pct 0–100；from 起始液面（默认 0；写 100、pct 写 0 就是从满掉到空）；showPct false 时不显示百分数（来源只给了“刚过一半”这种口径、没有精确数时用，label 写口径）
  | {type: 'fill'; pct: number; from?: number; w?: number; h?: number; color?: string; label?: string; horizontal?: boolean; showPct?: boolean}
  // 关系图：nodes 每个是一张卡（photocard 或纯字），edges 连线；坐标相对 box 左上角。节点 at / delay 同 photorow 的卡：不写就跟本元素一起出
  | {type: 'graph'; w?: number; h?: number; nodes: {id: string; x: number; y: number; w?: number; at?: number; delay?: number; img?: string; title?: string; sub?: string; text?: string}[]; edges: {from: string; to: string; at?: number; delay?: number; label?: string; color?: string}[]}
);
// origin 可以写区域名（"MR"）或百分比（"68% 62%"）
export type PhotoLayer = {photo: string; zoom?: [number, number]; move?: 'in' | 'out' | 'still'; origin?: string; grad?: Grad; dim?: number; blur?: number; pos?: string};
export type SceneSpec = PhotoLayer & {
  id: string; name?: string;
  type?: 'photo' | 'chapter' | 'series';
  swap?: PhotoLayer & {at: number; delay?: number};
  split?: {at: [number, number]; photos: [string, string]; pos?: [string, string]};
  // box 可以写区域名（"TL" "MR" "BW"…）或像素框；写了 card 就整组套一张卡
  box?: BoxSpec | string; boxes?: Record<string, BoxSpec | string>;
  // 场景级卡片：这一场所有默认 box 的元素都装进同一张卡（box 名要同）
  card?: CardKind; cardLabel?: string; cardColor?: string; cardW?: number; cardSub?: string;
  // 出镜小圆在这个场景放哪边（这场的字在左就写 "right"）；不写按 style.layout 反向
  arollSide?: 'left' | 'right';
  arollPos?: [number, number];   // 小圆圆心，两边都有字时用
  arollSize?: ArollSize;          // 小圆放大：m 1.3 倍 / l 1.6 倍（外沿贴角往画面里长，这场的字和照片主体要让得开）
  center?: boolean; ambience?: boolean | string; enterSfx?: SfxName | null;
  items?: Item[];
  // type: 'series'
  num?: number; title?: string; tagline?: string; label?: string;
  // 试验（默认关）：一镜到底转场，写在被进入的这一场上：zoomThrough 镜头推进上一场里的一块 / shrinkInto 上一场缩进这一场的一块 / flip 整个画面翻面。
  // transitionBox 是那一块：区域名（"MR"，按 16:9 取框）或像素框 {x, y, w, h}；zoomThrough 在上一场的坐标里（不写：上一场是文档页就推进页窗口，否则推进画面中央 60%），
  // shrinkInto 在这一场的坐标里（不写：这一场的 main 文字框）。字段说明见 photo-json.md「试验效果」
  transition?: TransitionKind; transitionBox?: string | Rect;
};
// 每期的视觉方案：在不动栏目固定件（章节卡结构、音效语言、字幕位）的前提下换"长相"
export type Style = {
  layout?: 'topleft' | 'bottom' | 'right' | 'center';   // 默认文字母版：左上大字 / 底部字幕带式居中 / 右侧右对齐 / 居中
  theme?: Partial<Theme>;                               // 覆盖配色：gold（强调）、teal（正面）、coral（负面）、bg（压暗色）、white、dim
  tint?: string; tintOpacity?: number;                  // 给所有照片统一罩一层色（mixBlendMode color），比如冷蓝 #1B2A44
  letterbox?: boolean;                                  // 上下黑边（2.35:1 电影感）
  enter?: Enter;                                        // 场景入场：blur 柔切（默认）| cut 硬切 | slideL 横推 | zoom 缩放
  grain?: boolean;                                      // 胶片颗粒
  // ---- 试验（2026-12，默认关；STYLE_DNA lens= / lensLight= / textEnter=）----
  lens?: number;                                        // 镜头层强度：0 / 不写 = 关，1 = 默认强度（四角暗角、一侧打来的光、亮处光晕、边缘色散、细颗粒），只罩在照片上
  lensLight?: 'left' | 'right' | 'top' | 'bottom';     // 光从哪边打来；不写 = 这一场压暗（放字）那一侧的对面
  textEnter?: 'fade' | 'role';                          // 字的入场：fade 渐显（默认）| role 按角色挑（砸入 / 墨迹扫出 / 上浮 / 弹出 / 硬换，见 fx.tsx TextEnter）
};
export type EpisodeSpec = {
  ep: string; photos: string; chapterPhoto: string;
  folder?: string;   // 选题文件夹名（进行中/ 或 已完成/ 下），脚本按它找讲稿卡、发布清单、图片素材；scenes_from_checklist.py 写
  roughcut?: string;   // 用户审核通过的粗剪（相对选题文件夹）：人声、出镜代理都从它来；deliver.py / recut.py 读，引擎不用
  badge: string;   // 《100 个经济学原理》的期号（栏目卡上滚出来的数），AI经济学为空
  series?: string; style?: Style; scenes: SceneSpec[];
  aroll?: ArollSpec;   // 出镜层，见 aroll.tsx
};
export type CustomMap = Record<string, React.FC<P & {spec: SceneSpec}>>;

// ---------- 文本标记：**金** [[青]] ((红)) ~~划掉~~ \n 换行 ----------
export const rich = (s: string, C: Theme = PHOTO_THEME): React.ReactNode => {
  const parts = s.split(/(\*\*.+?\*\*|\[\[.+?\]\]|\(\(.+?\)\)|~~.+?~~|\\n|\n)/g);
  return parts.map((x, i) => {
    if (x === '\\n' || x === '\n') return <br key={i} />;
    if (/^\*\*.+\*\*$/.test(x)) return <Em key={i}>{x.slice(2, -2)}</Em>;
    if (/^\[\[.+\]\]$/.test(x)) return <Em key={i} color={C.teal}>{x.slice(2, -2)}</Em>;
    if (/^\(\(.+\)\)$/.test(x)) return <Em key={i} color={C.coral}>{x.slice(2, -2)}</Em>;
    if (/^~~.+~~$/.test(x)) return <span key={i} style={{textDecoration: 'line-through', textDecorationColor: C.coral}}>{x.slice(2, -2)}</span>;
    return x;
  });
};
const col = (c: string | undefined, dflt: string, C: Theme = PHOTO_THEME) => {
  if (!c) return dflt;
  return c in C ? C[c as keyof Theme] : c;
};
// 照片推拉：按恒定速度定幅度（每秒 0.6%，夹在 4%–12%），长场景短场景推得一样快；still 只留一点漂
const KB_SPEED = 0.006;
const kbAmp = (durFrames: number, min: number, max: number) => Math.min(max, Math.max(min, KB_SPEED * durFrames / 30));
const zoomOf = (l: PhotoLayer, durFrames: number): [number, number] => {
  if (l.zoom) return l.zoom;
  if (l.move === 'still') return [1.04, 1.06];
  const amp = kbAmp(durFrames, 0.04, 0.12);
  return l.move === 'out' ? [1 + amp, 1] : [1, 1 + amp];
};
// 字号档位：h 88 / t 44 / big 180 / 对白 48（字号刻度图验证过）
const SCALE = {h: 88, t: 44, big: 180, quote: 48};
// 卡内小图目录（public/<期号>/cards），photocard / photorow / graph 的 img 从这里取
const CardsCtx = React.createContext('');
const DEFAULT_BOX: BoxSpec = {x: 90, y: 120, w: 900};
const CENTER_BOX: BoxSpec = {x: 90, y: 110, w: 1740, align: 'center'};
// 文字母版：每期在 style.layout 里选一个，场景里不写 box / grad 时按它来
const LAYOUTS: Record<NonNullable<Style['layout']>, {box: BoxSpec; grad: Grad}> = {
  topleft: {box: DEFAULT_BOX, grad: 'left'},
  bottom: {box: {x: 160, w: 1600, bottom: 260, align: 'center'}, grad: 'bottom'},   // 底边 y 820：烧进去的中英字幕在下面
  right: {box: {x: SAFE_RIGHT_X - 860, y: 120, w: 860, align: 'right'}, grad: 'right'},
  center: {box: {x: 90, y: 300, w: 1740, align: 'center'}, grad: 'all'},
};
const GRAIN_SVG = "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='300' height='300'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/></filter><rect width='300' height='300' filter='url(%23n)'/></svg>\")";
const Grain: React.FC<{opacity?: number}> = ({opacity = 0.12}) => <AbsoluteFill style={{opacity, mixBlendMode: 'overlay', backgroundImage: GRAIN_SVG, backgroundSize: '300px 300px'}} />;
// 镜头层（试验，默认关）里罩在照片之上、图表和字之下的两样：四角暗角 + 一侧打来的光（screen）。k = style.lens 强度；亮处光晕和边缘色散在 kit.tsx Photo 里
const LIGHT_AT: Record<NonNullable<Style['lensLight']>, string> = {left: '0% 38%', right: '100% 38%', top: '50% 0%', bottom: '50% 100%'};
const LensOverlay: React.FC<{k: number; light: NonNullable<Style['lensLight']>}> = ({k, light}) => (
  <>
    <AbsoluteFill style={{background: `radial-gradient(ellipse 78% 78% at 50% 50%, transparent 54%, rgba(0,0,0,${Math.min(0.9, 0.5 * k).toFixed(3)}) 100%)`}} />
    <AbsoluteFill style={{background: `radial-gradient(ellipse 58% 85% at ${LIGHT_AT[light]}, rgba(255,226,186,${Math.min(1, 0.3 * k).toFixed(3)}) 0%, rgba(255,226,186,${Math.min(1, 0.1 * k).toFixed(3)}) 34%, rgba(255,226,186,0) 64%)`, mixBlendMode: 'screen'}} />
  </>
);
// 光打来的方向：压暗（放字）那一侧的对面；整张压暗或不压暗就从上面来
const lightOf = (st: Style, grad: Grad): NonNullable<Style['lensLight']> => st.lensLight ?? ({left: 'right', right: 'left', top: 'bottom', bottom: 'top'} as Partial<Record<Grad, NonNullable<Style['lensLight']>>>)[grad] ?? 'top';
// 主体遮罩：CSS mask-image 的图 Remotion 不会等它加载，先 prefetch 成 base64 再用；拿不到（没生成这张图的遮罩）就不画主体层
const useMaskUrl = (src: string | null): string | null => {
  const [url, setUrl] = useState<string | null>(null);
  const [h] = useState(() => (src ? delayRender(`subject mask ${src}`) : null));
  useEffect(() => {
    if (!src || h === null) return;
    const {waitUntilDone, free} = prefetch(src, {method: 'base64'});
    waitUntilDone().then((u) => { setUrl(u); continueRender(h); }).catch(() => continueRender(h));
    return free;
  }, [src, h]);
  return url;
};
// 按角色挑入场（style.textEnter = "role"）：核心大词砸入、左右对照的大字墨迹扫出、小标题和说明字上浮、名牌弹出、踩着节拍换的字硬换；
// 自带动作的元素（stagger / reveal / 数值动效 / 卡）不管。元素上写了 enter 以它为准
const roleEnter = (it: Item, replacing: boolean): TextEnterKind => {
  if (it.enter) return it.enter;
  if (replacing) return 'cut';
  switch (it.type) {
    case 'big': return 'slam';
    case 'h': return it.textfx === 'reveal' ? 'fade' : it.textfx === 'gradient' || it.font === 'song' || (it.size ?? SCALE.h) >= 112 ? 'slam' : it.box === 'L' || it.box === 'R' ? 'wipe' : 'rise';
    case 'compare': return 'wipe';
    case 't': case 'count': return 'rise';
    case 'tag': return 'pop';
    default: return 'fade';
  }
};
// 出现时自带音效的元素；字（h / t / tag）和 photo 卡出现不响，只有「变化」响。元素上显式写了 sfx 照响
const DEFAULT_SFX: Partial<Record<Item['type'], SfxName>> = {stamp: 'stamp', big: 'ding', count: 'ding', compare: 'swipe', nums: 'drop'};
const DEFAULT_DIR = (b: BoxSpec): Dir => (b.align === 'center' ? 'up' : b.align === 'right' || b.right !== undefined || (b.x ?? 0) > 960 ? 'right' : 'left');   // 从字所在那一侧进来

// 叠卡的一行：自己算渐显（每行晚 12 帧），不套 FadeIn —— wrapper 会重置 absolute 定位的基准。
const StackRow: React.FC<{row: {big: string; small?: string; color?: string}; i: number; w: number; atFrame: number; color: string | undefined; last: boolean}> = ({row, i, w, atFrame, color, last}) => {
  const C = useC();
  const f = useCurrentFrame();
  const p = interpolate(f, [atFrame + i * 12, atFrame + i * 12 + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  return (
    <div style={{
      position: 'absolute', left: i * 44, top: i * 122, width: w, boxSizing: 'border-box', borderRadius: 18, padding: '22px 40px',
      background: last ? C.gold : `${C.bg}EE`, color: last ? '#1A0E06' : C.white, overflow: 'hidden',
      opacity: p,
      boxShadow: '0 22px 56px #000000AA', border: last ? 'none' : `1px solid ${C.white}18`, display: 'flex', alignItems: 'baseline', gap: 26,
    }}>
      <span style={{fontFamily: FONTS.num, fontWeight: 900, fontSize: 64, lineHeight: 1, color: last ? '#1A0E06' : (color ?? C.teal), fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap'}}>{row.big}</span>
      {row.small && <span style={{fontFamily: FONTS.sans, fontWeight: 800, fontSize: 36, flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}}>{row.small}</span>}
    </div>
  );
};
const NumCell: React.FC<{at: number; label?: string; value: string; size: number; color: string}> = ({at: a, label, value, size, color}) => {
  const f = useCurrentFrame();
  const sp = interpolate(f, [a, a + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  return (
    <div style={{opacity: sp, display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
      {label && <T size={30}>{label}</T>}
      <H size={size} color={color} style={{lineHeight: 1, fontFamily: FONTS.num, fontVariantNumeric: 'tabular-nums', letterSpacing: 0}}>{value}</H>
    </div>
  );
};

// until 那一刻（过了 until 那条要点，或者在那条里过了 untilDelay 帧）；没写 until 就一直留到场景结束
const endOf = (it: Item, p: P) => {
  if (it.until === undefined) return Infinity;
  const end = at(p, it.until) + (it.untilDelay ?? 0);
  return it.until + 1 < p.steps.length ? Math.min(end, p.steps[it.until + 1]) : end;
};
// 卡片里的字：卡出现那一刻的第一批字跟着卡一起显，卡最后一条字收走时卡一起淡出——各自不再叠一层渐显 / 淡出
const CardLifeCtx = React.createContext<{enterAt: number; exitAt: number | null} | null>(null);

// ---------- 单个元素 ----------
// enter / lead：试验的按角色入场（makeScene 算好传进来）；不传就是原来的渐显
const ItemView: React.FC<{it: Item; p: P; box: BoxSpec; custom: CustomMap; spec: SceneSpec; enter?: TextEnterKind; lead?: number}> = ({it, p, box, custom, spec, enter, lead = 0}) => {
  const C = useC();
  const ink = useInk();   // 卡内黑字 / 卡外白字
  const f = useCurrentFrame();
  const cards = React.useContext(CardsCtx);
  const hold = React.useContext(EnterHoldCtx);   // 柔切 / 缩放 / 横推进来的场景：交叠那几帧字先不出
  const card = React.useContext(CardLifeCtx);
  const step = it.at ?? 0;
  const end = endOf(it, p);
  if (p.step < step || f >= end) return null;
  const a0 = at(p, step) + (it.delay ?? 0);
  const a = hold ? Math.max(hold, a0) : a0;
  const dir = it.dir ?? DEFAULT_DIR(box);
  const align = box.align ?? 'left';
  const sfxName = it.sfx === null ? null : it.sfx ?? DEFAULT_SFX[it.type] ?? null;
  // 声音对动作落定的那一帧：盖章在落下来的那一下响
  const sndAt = it.type === 'stamp' ? a + STAMP_LAND : a;
  // 排在场景开头的元素不响（换场景已经有声音）：按排定的时刻判断，转场交叠把它推后几帧也不响
  const snd = sfxName && (it.type === 'stamp' ? a0 + STAMP_LAND : a0) > 2 ? <Sfx at={sndAt} name={sfxName} vol={it.vol ?? (sfxName === 'impact' ? 0.45 : 0.3)} /> : null;
  // 卡里跟卡一起出的第一批字不再各自入场；元素自己写了 enter 的照它来
  const fade = (node: React.ReactNode) => (card && a <= card.enterAt && !it.enter ? <>{snd}{node}</>
    : enter && enter !== 'fade' ? <>{snd}<TextEnter kind={enter} at={a} lead={lead} dist={Math.min(24, 0.25 * (it.size ?? SCALE[it.type as keyof typeof SCALE] ?? SCALE.h))}>{node}</TextEnter></>
    : <>{snd}<FadeIn at={a}>{node}</FadeIn></>);
  // 元素级换字体：font: "song" / "kai" / "num" / "sans" / "title"
  const ff = it.font ? {fontFamily: FONTS[it.font]} : {};
  // 对白：稿子里已经带了引号就先去掉，Quote 自己加金色引号
  const unq = (t: string) => t.replace(/^[“"「『']+|[”"」』']+$/g, '');
  const NUM = {fontFamily: FONTS.num, fontVariantNumeric: 'tabular-nums' as const, letterSpacing: 0};

  const body = ((): React.ReactNode => { switch (it.type) {
    case 'h': {
      if (it.quote) return fade(<Quote size={it.size ?? 52} color={col(it.color, ink.main, C)} align={align}>{rich(unq(it.text), C)}</Quote>);
      const sz = it.size ?? SCALE.h;
      // 三个字效：outline 空心（金句搭配一行实心字用）、gradient 渐变（一期只给一处，留给定义词）、reveal 从左擦出（揭晓）
      const fxStyle: React.CSSProperties = it.textfx === 'outline'
        ? {color: 'transparent', WebkitTextStroke: `4px ${col(it.color, C.gold, C)}`, textShadow: 'none'}
        : it.textfx === 'gradient'
          ? {backgroundImage: `linear-gradient(96deg, ${col(it.color, C.gold, C)} 0%, #FFD9A0 45%, ${C.coral} 100%)`, WebkitBackgroundClip: 'text', backgroundClip: 'text', color: 'transparent', textShadow: 'none'}
          : {};
      const revealK = it.textfx === 'reveal' ? interpolate(f, [a, a + DUR.wipe], [0, 1], {...clamp, easing: easeOut}) : 1;
      const revealStyle: React.CSSProperties = it.textfx === 'reveal' ? {clipPath: `inset(-20px ${(1 - revealK) * 100}% -20px -20px)`} : {};
      // stagger 逐字：每个字错开 3 帧上浮，上浮幅度 0.25*size（0.5 太跳）
      if (it.stagger) {
        return (
          <div style={{...fxStyle, ...revealStyle}}>
            <div style={{fontFamily: TITLE_FONT, fontWeight: 800, fontSize: sz, lineHeight: 1.16, letterSpacing: 2, textAlign: align, color: col(it.color, ink.main, C), textShadow: it.textfx ? 'none' : ink.shadow}}>
              {it.text.split('').map((ch, i) => {
                const k = easeOut(Math.min(1, Math.max(0, (f - a - i * (it.stagger ?? 3)) / DUR.fade)));
                const hot = it.em && i >= it.em[0] && i < it.em[1];
                return <span key={i} style={{display: 'inline-block', opacity: it.textfx === 'gradient' ? 1 : k, transform: `translateY(${(1 - k) * 0.25 * sz}px)`, color: hot ? ink.em : undefined}}>{ch}</span>;
              })}
            </div>
          </div>
        );
      }
      return fade(
      <div style={{position: 'relative', display: 'inline-block', ...revealStyle}}>
        <H size={sz} color={col(it.color, ink.main, C)} align={align} style={{...ff, ...fxStyle}}>{rich(it.text, C)}</H>
        {it.strikeAt !== undefined && p.step >= it.strikeAt && <><Sfx at={at(p, it.strikeAt) + (it.strikeDelay ?? 0)} name="swipe" vol={0.45} /><StrikeLine at={at(p, it.strikeAt) + (it.strikeDelay ?? 0)} /></>}
      </div>);
    }
    case 't':
      if (it.quote) return fade(<Quote size={it.size ?? SCALE.quote} color={col(it.color, ink.sub, C)} align={align}>{rich(unq(it.text), C)}</Quote>);
      return fade(<T size={it.size ?? SCALE.t} color={col(it.color, ink.sub, C)} style={{textAlign: align, letterSpacing: 3, ...ff}}>{rich(it.text, C)}</T>);
    case 'tag': return fade(<Tag size={it.size ?? 42} dark={it.dark} color={col(it.color, C.gold, C)} style={it.quote ? {fontFamily: FONTS.kai, fontWeight: 500} : ff}>{it.quote ? <>“{rich(unq(it.text), C)}”</> : rich(it.text, C)}</Tag>);
    case 'stamp': return <>{snd}<Stamp at={a} size={it.size ?? 60} rotate={it.rotate ?? -5} color={col(it.color, C.coral, C)}>{it.text}</Stamp></>;
    // 大字：纯数字走数黑体，汉字走得意黑；定义卡大词用 font: "song"
    case 'big': {
      const numeric = !it.font && /^[\d\s.,%+\-≈×÷→¥$€亿万千百倍]+$/.test(it.text.replace(/\*\*|\[\[|\]\]|\(\(|\)\)|~~/g, ''));
      return fade(<H size={it.size ?? SCALE.big} color={col(it.color, ink.em, C)} align={align} style={{lineHeight: 1, ...(numeric ? NUM : ff)}}>{rich(it.text, C)}</H>);
    }
    case 'count': {
      const dur = it.dur ?? DUR.slow;
      return fade(
        <div style={{display: 'flex', alignItems: 'baseline', gap: 28, justifyContent: align === 'center' ? 'center' : undefined}}>
          {it.label && <T size={40}>{it.label}</T>}
          {it.before && <><H size={(it.size ?? 150) * 0.7} color={ink.sub} style={{lineHeight: 1, ...NUM}}>{it.before}</H><H size={(it.size ?? 150) * 0.5} color={ink.sub}>→</H></>}
          <H size={it.size ?? 150} color={col(it.color, ink.em, C)} style={{lineHeight: 1, ...NUM}}>{it.prefix}<CountUp from={it.from ?? 0} to={it.to} at={a + 6} dur={dur} decimals={it.decimals ?? (Number.isInteger(it.to) ? 0 : 1)} />{it.suffix}</H>
        </div>);
    }
    case 'nums': return (
      <div style={{display: 'flex', gap: 40, alignItems: 'flex-end', justifyContent: align === 'center' ? 'center' : undefined, opacity: f >= a ? 1 : 0}}>
        {it.items.map((n, i) => (
          <React.Fragment key={i}>
            {sfxName && <Sfx at={a + i * 14} name={sfxName} vol={0.25} />}
            <NumCell at={a + i * 14} label={n.label} value={n.value} size={(it.size ?? 120) - i * 8} color={col(n.color, C.white, C)} />
            {i < it.items.length - 1 && <H size={60} color={C.dim} style={{paddingBottom: 14}}>{it.arrow ?? '→'}</H>}
          </React.Fragment>
        ))}
      </div>);
    case 'stack': {
      const w = it.w ?? 820;
      return (
        <div style={{position: 'relative', width: w + (it.items.length - 1) * 44, height: it.items.length * 122}}>
          {it.items.map((row, i) => (
            <StackRow key={i} row={row} i={i} w={w} atFrame={a} color={col(row.color, C.teal, C)} last={i === it.items.length - 1} />
          ))}
        </div>
      );
    }
    case 'compare': return fade(
      <div style={{display: 'flex', gap: 80, alignItems: 'center', justifyContent: 'center'}}>
        <H size={it.size ?? 72} align="center">{rich(it.left, C)}</H>
        <H size={(it.size ?? 72) * 1.5} color={C.dim}>{it.mid ?? 'vs'}</H>
        <H size={it.size ?? 72} align="center">{rich(it.right, C)}</H>
      </div>);
    case 'stagger': {
      const sz = it.size ?? SCALE.h;
      return (
        <div style={{fontFamily: TITLE_FONT, fontWeight: 800, fontSize: sz, lineHeight: 1.16, letterSpacing: 2, textAlign: align}}>
          {it.text.split('').map((ch, i) => {
            const k = easeOut(Math.min(1, Math.max(0, (f - a - i * (it.stagger ?? 3)) / DUR.fade)));
            const hot = it.em && i >= it.em[0] && i < it.em[1];
            return <span key={i} style={{display: 'inline-block', opacity: k, transform: `translateY(${(1 - k) * 0.25 * sz}px)`, color: hot ? ink.em : ink.main}}>{ch}</span>;
          })}
        </div>
      );
    }
    case 'sfx': return <Sfx at={a} name={it.name} variant={it.variant} vol={it.vol} dur={it.dur} endAt={it.endAt} fade={it.fade} />;
    // ---- 实物卡 + 数值动效 ----
    case 'photocard': {
      return <>{snd}<CardEnter at={a} dir={dir} dist={140}><TPhoto src={staticFile(`${cards}/${it.img}.jpg`)} title={it.title ? rich(it.title, C) : undefined} sub={it.sub} w={it.w} imgH={it.imgH} /></CardEnter></>;
    }
    case 'photorow': {
      const w = it.w ?? 380;
      return (
        <div style={{display: 'flex', gap: it.gap ?? 28, alignItems: 'flex-start', justifyContent: align === 'center' ? 'center' : align === 'right' ? 'flex-end' : undefined}}>
          {it.cards.map((c, i) => {
            const st = step + (c.at ?? 0);
            if (p.step < st) return <div key={i} style={{width: w}} />;
            const aa = at(p, st) + (c.delay ?? (c.at ? 0 : (it.delay ?? 0) + i * 3));
            return <CardEnter key={i} at={aa} dir={i < it.cards.length / 2 ? 'left' : 'right'} dist={120}><TPhoto src={staticFile(`${cards}/${c.img}.jpg`)} title={c.title ? rich(c.title, C) : undefined} sub={c.sub} w={w} /></CardEnter>;
          })}
        </div>
      );
    }
    case 'odometer': return (
      <div style={{display: 'flex', alignItems: 'baseline', gap: 24, justifyContent: align === 'center' ? 'center' : undefined, opacity: f >= a ? 1 : 0}}>
        {it.label && <T size={36}>{it.label}</T>}
        <Odometer from={it.from} to={it.to} at={a + 4} dur={it.dur} size={it.size ?? SCALE.big * 0.7} color={col(it.color, ink.em, C)} />
      </div>);
    case 'flap': return (
      <div style={{display: 'flex', alignItems: 'center', gap: 24, justifyContent: align === 'center' ? 'center' : undefined, opacity: f >= a ? 1 : 0}}>
        {it.label && <T size={36}>{it.label}</T>}
        <Flap from={rich(it.from, C)} to={rich(it.to, C)} fromText={it.from} toText={it.to} at={a + 4} size={it.size ?? 88} color={col(it.color, ink.sub, C)} toColor={col(it.toColor, ink.em, C)} />
      </div>);
    case 'slam': return (
      <div style={{display: 'flex', flexDirection: 'column', alignItems: align === 'center' ? 'center' : align === 'right' ? 'flex-end' : 'flex-start', gap: 8}}>
        {it.label && f >= a + 10 && <T size={36}>{it.label}</T>}
        <Slam at={a} size={it.size ?? SCALE.big} color={col(it.color, ink.em, C)}>{rich(it.text, C)}</Slam>
      </div>);
    case 'rank': {
      // 第几次换序：orderAt 给了就按句号查，没给就 每句换一次
      const orderAt = it.orderAt ?? it.orders.map((_, i) => step + i);
      let idx = 0; orderAt.forEach((s, i) => { if (p.step >= s) idx = i; });
      return <div style={{opacity: f >= a ? 1 : 0}}><Rank rows={it.rows} orders={it.orders.slice(0, idx + 1)} stepAt={(i) => at(p, orderAt[i] ?? step)} step={idx} w={it.w ?? (box.w ?? 860)} rowH={it.rowH} size={it.size} hi={it.hi} /></div>;
    }
    case 'units': return <StackUnits n={it.n} at={a} unit={it.unit} cols={it.cols} size={it.size} max={it.max} label={it.label} color={col(it.color, ink.em, C)} />;
    case 'fill': return <div style={{opacity: f >= a ? 1 : 0}}><Fill pct={it.pct} from={it.from} at={a} w={it.w} h={it.h} color={col(it.color, ink.em, C)} label={it.label} horizontal={it.horizontal} showPct={it.showPct} /></div>;
    case 'graph': {
      const nodes: GraphNode[] = it.nodes.map((n) => ({
        id: n.id, x: n.x, y: n.y, w: n.w ?? 360, h: n.img ? Math.round((n.w ?? 360) * 0.72) + 130 : 150, at: step + (n.at ?? 0), delay: n.delay ?? (n.at ? undefined : it.delay),
        node: n.img
          ? <TPhoto src={staticFile(`${cards}/${n.img}.jpg`)} title={n.title ? rich(n.title, C) : undefined} sub={n.sub} w={n.w ?? 360} />
          : <CardShell kind="notch" w={n.w ?? 360}><H size={44}>{rich(n.text ?? n.title ?? '', C)}</H>{n.sub && <T size={22}>{n.sub}</T>}</CardShell>,
      }));
      const edges: GraphEdge[] = it.edges.map((e) => ({...e, at: e.at !== undefined ? step + e.at : undefined}));
      return <Graph w={it.w ?? (box.w ?? 1200)} h={it.h ?? 600} nodes={nodes} edges={edges} stepAt={(i) => at(p, i)} step={p.step} />;
    }
    case 'custom': {
      const Comp = custom[it.name];
      if (!Comp) return <div style={{position: 'absolute', left: 100, top: 500, color: 'red', fontSize: 40}}>custom "{it.name}" 不存在</div>;
      return <Comp {...p} spec={spec} />;
    }
  } return null; })();
  // 收字：until 那一刻之前 DUR.exit 帧淡出（越淡越快），下一条字到点时位置已经空了；跟卡一起收的交给卡
  if (end === Infinity || (card && card.exitAt !== null && end >= card.exitAt)) return <>{body}</>;
  return <div style={{opacity: interpolate(f, [end - DUR.exit, end], [1, 0], {...clamp, easing: easeIn})}}>{body}</div>;
};

// 不进文字框、直接铺满画面的元素
const OVERLAY: Partial<Record<Item['type'], true>> = {sfx: true, custom: true};

// ---------- 场景 ----------
// 区域名或像素框 → 转场用的 16:9 框（区域只有宽，按 16:9 取高；B 行按底边算；写了 h 的像素框原样用）
const rectOf = (b: BoxSpec | string | undefined, dflt: BoxSpec | Rect): Rect => {
  const r = b ?? dflt;
  if (typeof r === 'object' && 'h' in r) return r as Rect;
  const box: BoxSpec = typeof r === 'string' ? regionBox(r, DEFAULT_BOX) : r;
  const w = box.w ?? 900, h = Math.round(w * 9 / 16);
  return {x: box.x ?? 90, y: box.y ?? (box.bottom !== undefined ? 1080 - box.bottom - h : 120), w, h};
};
const makeScene = (spec: SceneSpec, ep: EpisodeSpec, custom: CustomMap): React.FC<P> => {
  const src = (code: string) => staticFile(`${ep.photos}/${code}.jpg`);
  const st = ep.style ?? {};
  const L = LAYOUTS[st.layout ?? 'topleft'];
  const lensK = st.lens ?? 0;
  const lens = lensK > 0 ? {bloom: lensK, ca: 3 * lensK} : undefined;
  const roleMode = st.textEnter === 'role';
  // 字压在主体后面：这一场有 behind 的字才去拿底图的遮罩
  const maskSrc = (spec.items ?? []).some((it) => it.behind) ? staticFile(`${ep.ep}/masks/${spec.photo}.png`) : null;
  const look = (
    <>
      {(st.grain || lensK > 0) && <Grain opacity={st.grain ? 0.12 : Math.min(0.3, 0.1 * lensK)} />}
      {st.letterbox && <><div style={{position: 'absolute', left: 0, right: 0, top: 0, height: 130, background: '#000'}} /><div style={{position: 'absolute', left: 0, right: 0, bottom: 0, height: 130, background: '#000'}} /></>}
    </>
  );
  // 开了 2.35:1 黑边时顶上 130px 是黑的：T 行（y=120）整体下移 40，不然第一行字的头被黑边吃掉
  const lb = (b: BoxSpec): BoxSpec => (st.letterbox && b.y !== undefined && b.y < 170 ? {...b, y: b.y + 40} : b);
  const SceneViewInner: React.FC<P> = (p) => {
    const C = useC();
    const f = useCurrentFrame();
    const hold = React.useContext(EnterHoldCtx);
    const mask = useMaskUrl(maskSrc);
    const items = spec.items ?? [];

    if (spec.type === 'chapter') {
      return (
        <AbsoluteFill>
          <Sfx at={0} name="flip" vol={0.4} />
          <Photo src={src(spec.photo || ep.chapterPhoto)} dur={p.dur} zoom={[1.05, 1.05 + kbAmp(p.dur, 0.02, 0.05)]} blur={14} dim={0.55} tint={st.tint} tintOpacity={st.tintOpacity} />
          <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center', gap: 30}}>
            <FadeIn at={0}><Tag size={40}>第 {p.chapter} 章</Tag></FadeIn>
            <FadeIn at={6}><H size={110} align="center">{p.title}</H></FadeIn>
            <div style={{width: interpolate(f, [10, 10 + DUR.move], [0, 420], {...clamp, easing: easeOut}), height: 6, background: C.gold, borderRadius: 3}} />
          </AbsoluteFill>
          {look}
        </AbsoluteFill>
      );
    }

    const enterSfx = spec.enterSfx !== undefined ? spec.enterSfx : spec.type === 'series' ? null : 'pop';   // 栏目卡自己有 flip，不再叠一声 pop
    const swapAt = spec.swap ? at(p, spec.swap.at) + (spec.swap.delay ?? 0) : 0;
    const swap = spec.swap ? interpolate(f, [swapAt, swapAt + DUR.move], [0, 1], {...clamp, easing: easeInOut}) : 0;
    const boxes: Record<string, BoxSpec> = {main: lb(regionBox(spec.box, spec.center ? CENTER_BOX : L.box))};
    Object.entries(spec.boxes ?? {}).forEach(([k, v]) => { boxes[k] = lb(regionBox(v, DEFAULT_BOX)); });
    const grad: Grad = spec.grad ?? (spec.center ? 'none' : L.grad);
    let splitL = 0, splitR = 0;
    if (spec.split) {
      const [sl, sr] = spec.split.at;
      splitL = p.step >= sl ? interpolate(f, [at(p, sl), at(p, sl) + DUR.move], [0, 1], {...clamp, easing: easeOut}) : 0;
      splitR = p.step >= sr ? interpolate(f, [at(p, sr), at(p, sr) + DUR.move], [0, 1], {...clamp, easing: easeOut}) : 0;
      boxes.L = boxes.L ?? lb({x: 70, y: 100, w: 820});
      boxes.R = boxes.R ?? lb({x: 1030, y: 100, w: 820});
    }
    const boxOpacity = (k: string) => (k === 'L' ? splitL : k === 'R' ? splitR : 1);

    const grouped: Record<string, Item[]> = {};
    const behindGroups: Record<string, Item[]> = {};
    const overlays: Item[] = [];
    items.forEach((it) => {
      const k = it.box ?? 'main';
      // 压在主体后面的字另成一组画在主体层下面（有遮罩才行；卡里的字不拆）
      const cardKind = (boxes[k] ?? boxes.main).card ?? (k === 'main' ? spec.card : undefined);
      const target = OVERLAY[it.type] ? null : it.behind && mask && !cardKind ? behindGroups : grouped;
      if (!target) overlays.push(it);
      else (target[k] = target[k] ?? []).push(it);
    });
    // 按角色挑入场（试验）：元素写了 enter 或开了 textEnter=role 才算。按出现先后排一遍：
    //   同一组（同一个 box）里同一刻出发的第 i 条晚 3 帧出发、一起停稳；别的字正好在这一刻收掉 = 踩着节拍换，硬换；
    //   相邻两组不用同一种：换到另一组时和上一组一样就换一种（上浮 ⇄ 墨迹扫出，砸入 / 弹出 → 上浮），元素自己写的 enter 不动
    const ALT: Partial<Record<TextEnterKind, TextEnterKind>> = {rise: 'wipe', wipe: 'rise', slam: 'rise', pop: 'rise'};
    const plan = new Map<Item, [TextEnterKind | undefined, number]>();
    if (roleMode || items.some((it) => it.enter)) {
      const seq = items.filter((it) => !OVERLAY[it.type]).map((it) => ({it, a0: at(p, it.at ?? 0) + (it.delay ?? 0), g: it.box ?? 'main'})).sort((x, y) => x.a0 - y.a0);
      const starts: Record<string, number> = {};
      let last: {g: string; kind: TextEnterKind} | null = null;
      seq.forEach(({it, a0, g}) => {
        const key = `${g}|${a0}`;
        const lead = (starts[key] = (starts[key] ?? -1) + 1) * 3;
        if (!roleMode && !it.enter) { plan.set(it, [undefined, 0]); return; }
        const replacing = items.some((o) => o !== it && !OVERLAY[o.type] && Math.abs(endOf(o, p) - a0) <= 1);
        let kind = roleEnter(it, replacing);
        if (!it.enter && last && last.g !== g && last.kind === kind && ALT[kind]) kind = ALT[kind]!;
        plan.set(it, [kind, lead]);
        last = {g, kind};
      });
    }
    const enterOf = (it: Item): [TextEnterKind | undefined, number] => plan.get(it) ?? [undefined, 0];

    const Half: React.FC<{code: string; side: 'left' | 'right'; k: number; pos: string; start: number}> = ({code, side, k, pos, start}) => (
      <div style={{position: 'absolute', top: 0, bottom: 0, [side]: 0, width: 960, overflow: 'hidden', transform: `translateX(${(side === 'left' ? -1 : 1) * (1 - k) * 960}px)`, borderRight: side === 'left' ? `3px solid ${C.bg}` : undefined}}>
        <Img src={src(code)} style={{width: '100%', height: '100%', objectFit: 'cover', objectPosition: pos, transform: `scale(${1.02 + 0.08 * Math.max(0, f - start) / 700})`}} />
        <div style={{position: 'absolute', inset: 0, background: 'linear-gradient(180deg, #0B0907D9 0%, #0B090766 35%, #0B090700 60%)'}} />
      </div>
    );
    // 一组字（一个 box）：卡壳跟着组里第一条字一起出现；keyTag 区分压在主体后面的那一份
    const renderGroup = (k: string, list: Item[], keyTag: string) => {
      const b = boxes[k] ?? boxes.main;
      const center = b.align === 'center';
      // 卡片：box 自己写了 card，或者场景级写了 card（只套第一组）
      const kind: CardKind | undefined = b.card ?? (k === 'main' ? spec.card : undefined);
      const label = b.label ?? (k === 'main' ? spec.cardLabel : undefined);
      const tabColor = b.tabColor ?? (k === 'main' ? spec.cardColor : undefined);
      const cardW = kind ? (b.cardW ?? spec.cardW) : undefined;
      // 卡壳跟着组里第一条字一起出现；转场交叠那几帧先不出
      const firstStep = Math.min(...list.map((it) => it.at ?? 0));
      const first0 = at(p, firstStep) + Math.min(...list.filter((it) => (it.at ?? 0) === firstStep).map((it) => it.delay ?? 0));
      const firstAt = hold ? Math.max(hold, first0) : first0;
      if (kind && p.step < firstStep) return null;
      // 组里每条字都写了 until：卡跟着最后一条一起淡出，收完就不留空卡
      const ends = list.map((it) => endOf(it, p));
      const exitAt = kind && ends.every((e) => e !== Infinity) ? Math.max(...ends) : null;
      if (exitAt !== null && f >= exitAt) return null;
      const out = exitAt === null ? 1 : interpolate(f, [exitAt - DUR.exit, exitAt], [1, 0], {...clamp, easing: easeIn});
      const views = list.map((it, i) => { const [enter, lead] = enterOf(it); return <ItemView key={i} it={it} p={p} box={b} custom={custom} spec={spec} enter={enter} lead={lead} />; });
      return (
        <Box key={keyTag + k} x={b.x} y={b.bottom === undefined ? b.y : undefined} w={b.w} right={b.right}
          style={{bottom: b.bottom, alignItems: center ? 'center' : b.align === 'right' ? 'flex-end' : 'flex-start', opacity: boxOpacity(k) * out}}>
          {kind
            ? <CardLifeCtx.Provider value={{enterAt: firstAt, exitAt}}><CardEnter at={firstAt} dir={DEFAULT_DIR(b)} dist={140}><CardShell kind={kind} label={label} sub={b.sub ?? (k === 'main' ? spec.cardSub : undefined)} color={tabColor} w={cardW}>{views}</CardShell></CardEnter></CardLifeCtx.Provider>
            : views}
        </Box>
      );
    };

    return (
      <AbsoluteFill>
        {enterSfx && <Sfx at={0} name={enterSfx} vol={0.3} />}
        {spec.ambience && <Sfx at={0} name="ambience" variant={typeof spec.ambience === 'string' ? spec.ambience : undefined} dur={p.dur / 30} fade={0.8} vol={0.2} />}
        <Photo src={src(spec.photo)} dur={p.dur} zoom={zoomOf(spec, p.dur)} origin={regionOrigin(spec.origin)} grad={grad} dim={spec.dim} blur={spec.blur} pos={spec.pos} opacity={1 - swap} tint={st.tint} tintOpacity={st.tintOpacity} lens={lens} />
        {spec.swap && p.step >= spec.swap.at && (
          <>
            <Sfx at={swapAt} name="whoosh" vol={0.3} />
            <Photo src={src(spec.swap.photo)} dur={p.dur} zoom={zoomOf(spec.swap, p.dur)} origin={regionOrigin(spec.swap.origin)} grad={spec.swap.grad ?? grad} dim={spec.swap.dim} blur={spec.swap.blur} pos={spec.swap.pos} opacity={swap} tint={st.tint} tintOpacity={st.tintOpacity} lens={lens} />
          </>
        )}
        {spec.split && p.step >= spec.split.at[0] && <><Sfx at={at(p, spec.split.at[0])} name="whoosh" vol={0.35} /><Half code={spec.split.photos[0]} side="left" k={splitL} pos={spec.split.pos?.[0] ?? 'left center'} start={at(p, spec.split.at[0])} /></>}
        {spec.split && p.step >= spec.split.at[1] && <><Sfx at={at(p, spec.split.at[1])} name="whoosh" vol={0.35} /><Half code={spec.split.photos[1]} side="right" k={splitR} pos={spec.split.pos?.[1] ?? 'right center'} start={at(p, spec.split.at[1])} /></>}
        {lensK > 0 && <LensOverlay k={lensK} light={lightOf(st, grad)} />}
        {overlays.map((it, i) => <ItemView key={'o' + i} it={it} p={p} box={boxes.main} custom={custom} spec={spec} />)}
        {spec.type === 'series' && <SeriesCard p={p} spec={spec} ep={ep} box={lb(regionBox(spec.box, DEFAULT_BOX))} />}
        {Object.entries(behindGroups).map(([k, list]) => renderGroup(k, list, 'b'))}
        {mask && Object.keys(behindGroups).length > 0 && (
          // 主体层：和底图同一张图、同样的推拉和压暗，只留遮罩里的主体，盖在 behind 的字上面
          <Photo src={src(spec.photo)} dur={p.dur} zoom={zoomOf(spec, p.dur)} origin={regionOrigin(spec.origin)} grad={grad} dim={spec.dim} blur={spec.blur} pos={spec.pos} opacity={1 - swap} tint={st.tint} tintOpacity={st.tintOpacity} lens={lens} mask={mask} />
        )}
        {Object.entries(grouped).map(([k, list]) => renderGroup(k, list, ''))}
        {look}
      </AbsoluteFill>
    );
  };
  const cardsDir = `${ep.ep}/cards`;
  const SceneView: React.FC<P> = (p) => (
    <CardsCtx.Provider value={cardsDir}>
      <SceneViewInner {...p} />
    </CardsCtx.Provider>
  );
  return SceneView;
};

// 栏目卡：栏目名 → 序号滚到本期 + 标题 → 一句话
const SeriesCard: React.FC<{p: P; spec: SceneSpec; ep: EpisodeSpec; box?: BoxSpec}> = ({p, spec, ep, box}) => {
  const C = useC();
  const f = useCurrentFrame();
  const n = spec.num ?? (parseInt(ep.badge, 10) || 1);
  // 栏目卡一般只占「栏目句」一条要点：序号 1.5 秒后滚出来，tagline 再晚 1.5 秒；占 3 条及以上要点时，序号跟第 2 条、tagline 跟第 3 条
  const byTime = p.steps.length < 3;
  const s1 = byTime ? 45 : at(p, 1), s2 = byTime ? s1 + 45 : at(p, 2);
  const on1 = byTime ? f >= s1 : p.step >= 1, on2 = byTime ? f >= s2 : p.step >= 2;
  const num = Math.min(n, Math.max(1, Math.floor(interpolate(f, [s1, s1 + 18], [1, n + 0.99], clamp))));
  const b = box ?? regionBox(spec.box, DEFAULT_BOX);
  return (
    <>
      <Sfx at={0} name="flip" vol={0.4} />
      {on1 && <><Sfx at={s1} name="tick" dur={0.65} vol={0.4} /><Sfx at={s1 + 20} name="ding" vol={0.3} /></>}
      {on2 && spec.tagline && <Sfx at={s2} name="cash" vol={0.3} />}
      <Box x={b.x} y={b.y} w={b.w} style={{alignItems: b.align === 'right' ? 'flex-end' : b.align === 'center' ? 'center' : 'flex-start'}}>
        <FadeIn at={0}>
          {spec.label
            ? <T size={40} style={{letterSpacing: 6}}>{spec.label}</T>
            : <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
                <span style={{fontFamily: FONTS.kai, fontSize: 46, color: C.white, letterSpacing: 3, textShadow: SHADOW}}>像素呼吸</span>
                <span style={{fontFamily: FONTS.title, fontSize: 40, color: C.dim, letterSpacing: 4, textShadow: SHADOW}}>· {ep.series ?? '100 个经济学原理'}</span>
              </div>}
        </FadeIn>
        {on1 && (
          <FadeIn at={s1}>
            <div style={{display: 'flex', alignItems: 'baseline', gap: 28}}>
              <H size={230} color={C.gold} style={{lineHeight: 1, fontFamily: FONTS.num, letterSpacing: 0}}>{String(num).padStart(2, '0')}</H>
              <H size={110}>{spec.title}</H>
            </div>
          </FadeIn>
        )}
        {on2 && spec.tagline && <FadeIn at={s2}><H size={56} color={C.dim}>{rich(spec.tagline, C)}</H></FadeIn>}
      </Box>
    </>
  );
};

// ---------- 装配：photo.json → Episode 需要的 scenes / theme / enter / transitions ----------
export const buildPhotoEpisode = (ep: EpisodeSpec, custom: CustomMap = {}) => {
  const scenes: Record<string, React.FC<P>> = {};
  ep.scenes.forEach((s) => { scenes[s.id] = makeScene(s, ep, custom); });
  if (!scenes.chapter) scenes.chapter = makeScene({id: 'chapter', type: 'chapter', photo: ep.chapterPhoto}, ep, custom);
  const st = ep.style ?? {};
  const enter = Object.fromEntries(Object.keys(scenes).map((k) => [k, k === 'chapter' ? 'flip' : st.enter ?? 'blur'])) as Record<string, Enter>;
  const theme: Theme = {...PHOTO_THEME, ...(st.theme ?? {})};
  // 试验：写了 transition 的场景 → 一镜到底转场的框。zoomThrough 的框在上一场（按 photo.json 的顺序；中间隔着章节卡时自己写 transitionBox）：
  // 上一场是文档页就推进页窗口，否则推进画面中央 60%；shrinkInto 的框在这一场：不写就是它的 main 文字框
  const L = LAYOUTS[st.layout ?? 'topleft'];
  const transitions: Record<string, TransitionSpec> = {};
  ep.scenes.forEach((s, i) => {
    if (!s.transition) return;
    const prev = ep.scenes[i - 1] as (SceneSpec & {doc?: unknown}) | undefined;
    const dflt: BoxSpec | Rect = s.transition === 'shrinkInto' ? regionBox(s.box, s.center ? CENTER_BOX : L.box) : prev?.doc ? DOC_WIN : {x: 384, y: 216, w: 1152, h: 648};
    transitions[s.id] = {kind: s.transition, rect: rectOf(s.transitionBox, dflt)};
  });
  return {scenes, theme, enter, transitions};
};

export {TITLE_FONT, SHADOW};
