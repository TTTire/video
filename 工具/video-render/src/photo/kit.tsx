// 照片铺底风格的公共元件：主题、字体、照片底、文字、标签、画面区域、审查网格。
// 通用引擎 engine.tsx、卡片 cards.tsx 和各期 custom.tsx 都用这一套，保证每期长得像同一个栏目。
import React, {useEffect, useState} from 'react';
import {AbsoluteFill, Img, continueRender, delayRender, interpolate, useCurrentFrame} from 'remotion';
import {Theme, useC} from '../ui';
import {clamp} from './motion';
import smileyWoff2 from '../../assets/fonts/SmileySans-Oblique.ttf.woff2';
import wenkaiWoff2 from '../../assets/fonts/LXGWWenKai-Medium.woff2';
import jinshuWoff2 from '../../assets/fonts/ChillJinshuSong-Heavy.woff2';
import alimamaWoff2 from '../../assets/fonts/AlimamaShuHeiTi-Bold.woff2';
import notoRegularWoff2 from '../../assets/fonts/NotoSansSC-Regular.woff2';
import notoBoldWoff2 from '../../assets/fonts/NotoSansSC-Bold.woff2';

// ---------- 字体（全部打包在 assets/fonts/，都是免费商用：OFL / 阿里免费商用授权） ----------
// 五款字体各管一个岗位，一期之内不要再加：
//   得意黑   场景标题 h、章节卡、栏目名（频道识别，不随期换）
//   数黑体   所有数字：big / count / nums
//   锦书宋   定义卡的大词（font: "song"），一期只出现一两次
//   文楷     对白、人说的话（quote: true）
//   思源黑   小字 t / tag / 字幕（替掉微软雅黑，跨机器一致）
export const FONTS = {
  title: '"Smiley","NotoSansSC","PingFang SC","Microsoft YaHei",sans-serif',
  num: '"Alimama","Smiley","NotoSansSC",sans-serif',
  song: '"Jinshu","Noto Serif SC","Source Han Serif SC",serif',
  kai: '"WenKai","Jinshu","NotoSansSC",serif',
  sans: '"NotoSansSC","PingFang SC","Microsoft YaHei","Hiragino Sans GB",sans-serif',
};
export type FontKey = keyof typeof FONTS;

// ---------- 主题 ----------
// 暖黑底 + 陶土橙强调 + 米白字；dim 是次要文字，teal 表示"正常/增长"，coral 表示"问题/瓶颈"
export const PHOTO_THEME: Theme = {
  bg: '#0B0907', bg2: '#1A1410', gold: '#E07B45', white: '#F4EFE6', dim: '#CFC4B6',
  coral: '#E85D3A', teal: '#8FBFB0', font: FONTS.sans,
};
// 标题字体：得意黑（频道识别，不随期换）
export const TITLE_FONT = FONTS.title;

// 加载全部字体（在合成根部调用一次）
const FACES: [string, string, FontFaceDescriptors?][] = [
  ['Smiley', smileyWoff2], ['WenKai', wenkaiWoff2], ['Jinshu', jinshuWoff2], ['Alimama', alimamaWoff2],
  ['NotoSansSC', notoRegularWoff2, {weight: '400'}], ['NotoSansSC', notoBoldWoff2, {weight: '700'}],
];
export const useFonts = () => {
  const [h] = useState(() => delayRender('load fonts'));
  useEffect(() => {
    Promise.all(FACES.map(([name, url, desc]) => new FontFace(name, `url(${url}) format('woff2')`, desc).load().then((f) => document.fonts.add(f)).catch(() => undefined)))
      .then(() => continueRender(h));
  }, [h]);
};

export type P = {steps: number[]; step: number; dur: number; chapter?: number; title?: string};
export const at = (p: P, i: number) => p.steps[Math.min(i, p.steps.length - 1)] ?? 0;
export const SHADOW = '0 4px 28px #000D, 0 1px 4px #000A';

// ---------- 照片底：匀速推拉（头尾都被剪掉，匀速才不会每个镜头里加减速）+ 文字侧压暗 ----------
export type Grad = 'left' | 'right' | 'top' | 'bottom' | 'none' | 'all';
// 试验（默认关）：lens 镜头层里落在照片上的两样——亮处光晕 bloom（半分辨率的副本调高对比再模糊，screen 叠回去，只有亮部发光）、
// 画面边缘的色散 ca（边缘遮罩里先用 multiply 抹掉红 / 蓝通道，再 plus-lighter 加回放大 / 缩小过一点的红 / 蓝副本；中间遮罩透明，主体不碰）。
// mask：主体遮罩（public/<ep>/masks/<图>.png 的 base64，engine 预取），罩在整层上、按推拉同步缩放（mask-position 的百分比正好是 transform-origin 的语义）
const EDGE_MASK = 'radial-gradient(ellipse 62% 62% at 50% 50%, transparent 60%, #000 100%)';
export const Photo: React.FC<{
  src: string; dur: number; zoom?: [number, number]; origin?: string; grad?: Grad; dim?: number; blur?: number; opacity?: number; pos?: string; tint?: string; tintOpacity?: number;
  lens?: {bloom: number; ca: number}; mask?: string;
}> = ({src, dur, zoom = [1.02, 1.1], origin = '50% 50%', grad = 'none', dim = 0, blur = 0, opacity = 1, pos = 'center', tint, tintOpacity = 0.35, lens, mask}) => {
  const C = useC();
  const f = useCurrentFrame();
  const z = interpolate(f, [0, dur], zoom, clamp);
  const B = C.bg; // 压暗色跟主题走
  const g: Record<Grad, string> = {
    none: 'none',
    left: `linear-gradient(90deg, ${B}E6 0%, ${B}B3 38%, ${B}00 62%)`,
    right: `linear-gradient(270deg, ${B}E6 0%, ${B}B3 38%, ${B}00 62%)`,
    top: `linear-gradient(180deg, ${B}E0 0%, ${B}99 32%, ${B}00 58%)`,
    bottom: `linear-gradient(0deg, ${B}E0 0%, ${B}99 32%, ${B}00 58%)`,
    all: `${B}B8`,
  };
  const img: React.CSSProperties = {width: '100%', height: '100%', objectFit: 'cover', objectPosition: pos, transform: `scale(${z})`, transformOrigin: origin, filter: blur ? `blur(${blur}px)` : undefined};
  const masked: React.CSSProperties = mask
    ? {WebkitMaskImage: `url(${mask})`, maskImage: `url(${mask})`, WebkitMaskSize: `${z * 100}% ${z * 100}%`, maskSize: `${z * 100}% ${z * 100}%`, WebkitMaskPosition: origin, maskPosition: origin, WebkitMaskRepeat: 'no-repeat', maskRepeat: 'no-repeat'}
    : {};
  const bloom = lens ? Math.min(1, 0.42 * lens.bloom) : 0;
  const ca = lens ? lens.ca : 0;
  // 一个通道的副本：图 × 纯色（isolate 里 multiply）= 只剩这个通道，放大 / 缩小 s 倍后 plus-lighter 加回边缘
  const channel = (color: string, s: number) => (
    <AbsoluteFill style={{isolation: 'isolate', mixBlendMode: 'plus-lighter', WebkitMaskImage: EDGE_MASK, maskImage: EDGE_MASK, transform: `scale(${s.toFixed(5)})`, transformOrigin: '50% 50%'}}>
      <Img src={src} style={img} />
      <AbsoluteFill style={{background: color, mixBlendMode: 'multiply'}} />
    </AbsoluteFill>
  );
  return (
    <AbsoluteFill style={{overflow: 'hidden', opacity, ...masked, ...(lens ? {isolation: 'isolate'} : {})}}>
      <Img src={src} style={img} />
      {bloom > 0 && (
        <AbsoluteFill style={{transform: `scale(${z})`, transformOrigin: origin, mixBlendMode: 'screen', opacity: bloom}}>
          <Img src={src} style={{width: '50%', height: '50%', objectFit: 'cover', objectPosition: pos, transform: 'scale(2)', transformOrigin: '0 0', filter: 'brightness(1.2) contrast(2.6) blur(12px)'}} />
        </AbsoluteFill>
      )}
      {ca > 0 && (
        <>
          <AbsoluteFill style={{background: '#00FFFF', mixBlendMode: 'multiply', WebkitMaskImage: EDGE_MASK, maskImage: EDGE_MASK}} />
          {channel('#FF0000', 1 + ca / 960)}
          <AbsoluteFill style={{background: '#FFFF00', mixBlendMode: 'multiply', WebkitMaskImage: EDGE_MASK, maskImage: EDGE_MASK}} />
          {channel('#0000FF', 1 - ca / 960)}
        </>
      )}
      {tint && <AbsoluteFill style={{background: tint, opacity: tintOpacity, mixBlendMode: 'color'}} />}
      {dim > 0 && <AbsoluteFill style={{background: B, opacity: dim}} />}
      {grad !== 'none' && <AbsoluteFill style={{background: g[grad]}} />}
      <AbsoluteFill style={{background: 'radial-gradient(ellipse at 50% 50%, transparent 60%, #00000099 100%)'}} />
    </AbsoluteFill>
  );
};

// ---------- 卡片 ----------
// 卡片是 box 的一层壳：box 里写了 card，字自动套上这张卡（壳在 cards.tsx），不用每个场景自己摆像素。
// 卡宽一律 900，对齐 L 列：几张卡的左右边缘都齐。
export type CardKind = 'solid' | 'paper' | 'notch' | 'tab';
export const CardCtx = React.createContext<{kind?: CardKind}>({});

export const INK = '#1A0E06';          // 浅底卡上的主字色
export const INK_EM = '#7A2C0C';       // 浅底卡上的强调色（比金底深，压得住）
// 卡内卡外两套字色，元素默认色都从这里取，别再硬写 C.white
export const useInk = () => {
  const C = useC();
  const kind = React.useContext(CardCtx).kind;
  const light = kind === 'solid' || kind === 'paper';
  return {light, main: light ? INK : C.white, sub: light ? INK_EM : C.dim, em: light ? INK_EM : C.gold, shadow: light ? 'none' : SHADOW};
};

// ---------- 文字元件 ----------
// 卡里卡外两套字色：CardCtx 有值就是浅底卡（黑字、无投影），没值就是照片上（白字 + 投影）。
export const H: React.FC<{children: React.ReactNode; size?: number; color?: string; style?: React.CSSProperties; align?: 'left' | 'center' | 'right'}> = ({children, size = 92, color, style, align = 'left'}) => {
  const C = useC();
  const inCard = React.useContext(CardCtx).kind;
  const light = inCard === 'solid' || inCard === 'paper';
  return <div style={{fontFamily: TITLE_FONT, fontWeight: 800, fontSize: size, color: color ?? (light ? INK : C.white), lineHeight: 1.18, textAlign: align, textShadow: light ? 'none' : SHADOW, letterSpacing: 1, ...style}}>{children}</div>;
};
export const T: React.FC<{children: React.ReactNode; size?: number; color?: string; style?: React.CSSProperties; weight?: number}> = ({children, size = 40, color, style, weight = 700}) => {
  const C = useC();
  const inCard = React.useContext(CardCtx).kind;
  const light = inCard === 'solid' || inCard === 'paper';
  return <div style={{fontFamily: C.font, fontWeight: weight, fontSize: size, color: color ?? (light ? INK_EM : C.dim), lineHeight: 1.4, textShadow: light ? 'none' : SHADOW, ...style}}>{children}</div>;
};
export const Tag: React.FC<{children: React.ReactNode; color?: string; size?: number; dark?: boolean; style?: React.CSSProperties}> = ({children, color, size = 38, dark, style}) => {
  const C = useC();
  return <div style={{display: 'inline-block', fontFamily: C.font, fontWeight: 800, fontSize: size, color: dark ? C.white : C.bg, background: dark ? `${C.bg}CC` : (color ?? C.gold), border: dark ? `2px solid ${C.white}44` : 'none', borderRadius: 14, padding: '10px 28px', boxShadow: '0 10px 30px #0008', ...style}}>{children}</div>;
};
export const Box: React.FC<{x?: number; y?: number; w?: number; right?: number; children: React.ReactNode; style?: React.CSSProperties}> = ({x, y, w, right, children, style}) => (
  <div style={{position: 'absolute', left: x, right, top: y, width: w, display: 'flex', flexDirection: 'column', gap: 22, alignItems: 'flex-start', ...style}}>{children}</div>
);
// 得意黑金句里的强调字
export const Em: React.FC<{children: React.ReactNode; color?: string}> = ({children, color}) => { const C = useC(); const light = React.useContext(CardCtx).kind; const inLight = light === 'solid' || light === 'paper'; return <span style={{color: color ?? (inLight ? INK_EM : C.gold)}}>{children}</span>; };
// 对白：文楷 + 金色引号。h / t / tag 加 quote: true 就走这个
export const Quote: React.FC<{children: React.ReactNode; size?: number; color?: string; align?: 'left' | 'center' | 'right'; style?: React.CSSProperties}> = ({children, size = 52, color, align = 'left', style}) => {
  const C = useC();
  return (
    <div style={{fontFamily: FONTS.kai, fontWeight: 500, fontSize: size, color: color ?? C.white, lineHeight: 1.4, textAlign: align, textShadow: SHADOW, letterSpacing: 1, ...style}}>
      <span style={{color: C.gold}}>“</span>{children}<span style={{color: C.gold}}>”</span>
    </div>
  );
};

// ---------- 画面区域（锚点）：photo.json 里 box / origin 可以直接写区域名，不用算像素 ----------
// 3 列 × 3 行，底部 y > 820 是字幕区不放字。W = 整行宽、居中。
//   TL  TC  TR     TW
//   ML  MC  MR     MW
//   BL  BC  BR     BW
export type BoxSpec = {x?: number; y?: number; w?: number; right?: number; bottom?: number; align?: 'left' | 'center' | 'right';
  // 卡片：这一组字装进哪种卡，标签和签色
  card?: CardKind; label?: string; tabColor?: string; cardW?: number;
  // sub：notch 卡标签旁的英文小字（实物卡皮肤用）
  sub?: string;};
// 抖音右侧图标列（头像 / 点赞 / 评论 / 分享）会盖住横屏视频右边约 15% 的宽度：右边 300px 不放字、不放图表的关键部分。
// 右对齐的 R 列和 layout=right 母版都以 SAFE_RIGHT_X 为右边界；自定义图表里也用它。
export const SAFE_RIGHT = 300;
export const SAFE_RIGHT_X = 1920 - SAFE_RIGHT;   // 1620
const COLS: Record<string, Pick<BoxSpec, 'x' | 'w' | 'align'>> = {L: {x: 90, w: 900}, C: {x: 510, w: 900, align: 'center'}, R: {x: SAFE_RIGHT_X - 860, w: 860, align: 'right'}, W: {x: 90, w: 1740, align: 'center'}};
const ROWS: Record<string, Pick<BoxSpec, 'y' | 'bottom'>> = {T: {y: 120}, M: {y: 400}, B: {bottom: 270}};
export const REGIONS: Record<string, BoxSpec> = {};
Object.keys(ROWS).forEach((r) => Object.keys(COLS).forEach((c) => { REGIONS[r + c] = {...COLS[c], ...ROWS[r]}; }));
// 区域中心点（给 origin 和审查网格用）
export const REGION_CENTER: Record<string, [number, number]> = {};
Object.keys(ROWS).forEach((r, i) => Object.keys(COLS).forEach((c) => { const col = COLS[c]; REGION_CENTER[r + c] = [(col.x ?? 0) + (col.w ?? 0) / 2, [280, 540, 760][i]]; }));
export const SUBTITLE_Y = 820;
export const regionBox = (b: BoxSpec | string | undefined, dflt: BoxSpec): BoxSpec => {
  if (!b) return dflt;
  if (typeof b === 'string') return REGIONS[b.toUpperCase()] ?? dflt;
  return {...dflt, ...b};
};
export const regionOrigin = (s: string | undefined): string => {
  if (!s) return '50% 50%';
  const c = REGION_CENTER[s.toUpperCase()];
  return c ? `${Math.round(c[0] / 19.2)}% ${Math.round(c[1] / 10.8)}%` : s;
};

// 审查用网格：拼图里叠在每格上，标出区域名和字幕禁区
export const GridOverlay: React.FC = () => (
  <AbsoluteFill style={{pointerEvents: 'none'}}>
    {[90, 1830].map((x) => <div key={'v' + x} style={{position: 'absolute', left: x, top: 0, bottom: 0, width: 1, background: '#8FBFB055'}} />)}
    {[670, 1250].map((x) => <div key={'v' + x} style={{position: 'absolute', left: x, top: 0, bottom: 0, width: 1, background: '#8FBFB033'}} />)}
    {[120, 400, 680].map((y) => <div key={'h' + y} style={{position: 'absolute', top: y, left: 0, right: 0, height: 1, background: '#8FBFB033'}} />)}
    <div style={{position: 'absolute', top: SUBTITLE_Y, left: 0, right: 0, height: 2, background: '#E85D3A99', borderTop: '2px dashed #E85D3A'}} />
    <div style={{position: 'absolute', top: SUBTITLE_Y + 6, right: 30, fontFamily: FONTS.sans, fontSize: 22, color: '#E85D3A', fontWeight: 700}}>字幕区 y&gt;{SUBTITLE_Y}</div>
    <div style={{position: 'absolute', left: SAFE_RIGHT_X, top: 0, bottom: 0, width: SAFE_RIGHT, background: '#E85D3A14', borderLeft: '2px dashed #E85D3A'}} />
    <div style={{position: 'absolute', left: SAFE_RIGHT_X + 8, top: 40, fontFamily: FONTS.sans, fontSize: 22, color: '#E85D3A', fontWeight: 700}}>抖音图标区 x&gt;{SAFE_RIGHT_X}</div>
    {Object.entries(REGION_CENTER).filter(([k]) => !k.endsWith('W')).map(([k, [x, y]]) => (
      <div key={k} style={{position: 'absolute', left: x - 30, top: y - 18, width: 60, textAlign: 'center', fontFamily: FONTS.num, fontSize: 30, color: '#8FBFB0', opacity: 0.55, textShadow: '0 0 6px #000'}}>{k}</div>
    ))}
  </AbsoluteFill>
);
