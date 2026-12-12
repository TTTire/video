// 卡片：电影玻璃（用户 2026-11-28 从四个方向里选定）。
// 磨砂玻璃透出底图 + 大圆角 + 1px 亮边 + 长投影；四种语义只换颜色和签：
//   notch 定义 / 前提   深玻璃 + 左侧一道金光（渐隐）
//   tab   一条数据       深玻璃 + 顶部胶囊分类签（中性 dim 黑底白字 / 判断 gold / 正负 teal·coral）
//   solid 结论 / 揭晓    金玻璃（实心、黑字），一期最多 2 次
//   paper 原文 / 引用    米白玻璃（黑字、宋体大词），一期最多 1 次
//   photo 实体           深玻璃薄边框住图，下面中文大词 + 英文小字
// 入场：从侧面滑入 + 轻回弹（卡片是"物"，所以有重量感：damping 高一点，不乱弹）。
import React from 'react';
import {Img, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {useC} from '../ui';
import {CardCtx, CardKind, FONTS, H, INK, INK_EM, T} from './kit';
import {DUR, clamp, easeInOut, easeOut} from './motion';

// 入场：从侧面滑入 + 轻回弹。只给卡片用，卡里第一批字跟着卡一起显，不再各自叠一层渐显
export const CardEnter: React.FC<{at: number; dir?: 'left' | 'right' | 'up' | 'down'; dist?: number; children: React.ReactNode}> = ({at, dir = 'up', dist = 160, children}) => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  const p = spring({frame: f - at, fps, config: {damping: 16, stiffness: 120, mass: 1.1}});
  const o = interpolate(f, [at, at + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  const d = (1 - p) * dist;
  const t = dir === 'left' ? `translateX(${-d}px)` : dir === 'right' ? `translateX(${d}px)` : dir === 'up' ? `translateY(${d}px)` : `translateY(${-d}px)`;
  return <div style={{opacity: o, transform: `${t} scale(${0.96 + 0.04 * p})`}}>{children}</div>;
};

// 玻璃壳：backdrop-filter 把底图磨成毛玻璃，上浅下深的渐变给它一点厚度，1px 亮边和顶部内高光是"玻璃"的全部
const GLASS_BG = 'linear-gradient(160deg, rgba(255,255,255,0.16) 0%, rgba(255,255,255,0.05) 38%, rgba(8,12,20,0.42) 100%)';
export const GlassShell: React.FC<{bg?: string; edge?: string; w?: number; radius?: number; pad?: string; style?: React.CSSProperties; children: React.ReactNode}> =
  ({bg = GLASS_BG, edge = 'rgba(255,255,255,0.18)', w, radius = 30, pad = '36px 60px 46px', style, children}) => (
    <div style={{
      position: 'relative', width: w, boxSizing: 'border-box', borderRadius: radius, padding: pad, background: bg,
      backdropFilter: 'blur(30px) saturate(140%)', WebkitBackdropFilter: 'blur(30px) saturate(140%)',
      border: `1px solid ${edge}`, boxShadow: '0 40px 90px -30px rgba(0,0,0,0.8), inset 0 1px 0 rgba(255,255,255,0.35)', ...style,
    }}>{children}</div>
  );

// ---------- 四种语义卡 ----------
// 分类签字号：手机竖着看横屏时画面缩到 0.5625 倍，34 → 19 px，正好够 check_ep.py 的 PHONE_MIN；签旁的英文小字（sub）跟着放到 26。
// 签的行高收到 1.2：思源黑默认行高 1.45，签只有一行，多出来的空白只会把卡撑高。字和正文之间的空隙按字身量，和原来一样。
// 签高、签和正文的间距改了，同步 check_ep.py 的 CARD（签多占的高）。
const LABEL = 34, LABEL_SUB = 26, LABEL_LH = 1.2;
export const GNotch: React.FC<{label?: string; sub?: string; w?: number; children: React.ReactNode}> = ({label, sub, w = 900, children}) => {
  const C = useC();
  return (
    <GlassShell w={w} pad="42px 60px 48px 84px">
      <div style={{position: 'absolute', left: 36, top: 46, bottom: 50, width: 4, borderRadius: 2, background: `linear-gradient(180deg, ${C.gold}, ${C.gold}00)`, boxShadow: `0 0 18px ${C.gold}`}} />
      {label && (
        <div style={{marginBottom: 26, display: 'flex', alignItems: 'baseline', gap: 18, lineHeight: LABEL_LH}}>
          <span style={{fontFamily: C.font, fontWeight: 800, fontSize: LABEL, color: C.gold, letterSpacing: 6}}>{label}</span>
          {sub && <span style={{fontFamily: C.font, fontWeight: 700, fontSize: LABEL_SUB, color: `${C.dim}99`, letterSpacing: 4}}>{sub}</span>}
        </div>
      )}
      {children}
    </GlassShell>
  );
};
// tab：顶上一枚胶囊签。签色只有两种——中性信息（时间 / 地域 / 来源）不写颜色，判断 / 结论 gold；teal / coral 只留给正负对比
// 胶囊上边距比下边距少 2 px：签的行高收紧以后字身在行框里偏上一点，这样字在胶囊里上下居中
export const GTab: React.FC<{label: string; color?: string; w?: number; children: React.ReactNode}> = ({label, color, w = 900, children}) => {
  const C = useC();
  const tone = color ? (color in C ? C[color as keyof typeof C] : color) : undefined;
  return (
    <GlassShell w={w}>
      <span style={{display: 'inline-block', padding: '7px 26px 9px', borderRadius: 999, fontFamily: C.font, fontWeight: 800, fontSize: LABEL, lineHeight: LABEL_LH, letterSpacing: 4,
        background: tone ? `${tone}26` : 'rgba(0,0,0,0.45)', border: `1px solid ${tone ? `${tone}88` : 'rgba(255,255,255,0.3)'}`, color: tone ?? C.white}}>{label}</span>
      <div style={{height: 24}} />
      {children}
    </GlassShell>
  );
};
export const GSolid: React.FC<{label?: string; w?: number; children: React.ReactNode}> = ({label, w = 900, children}) => {
  const C = useC();
  return (
    <GlassShell w={w} pad="46px 60px 52px" edge="rgba(255,240,200,0.6)" bg={`linear-gradient(140deg, ${C.gold}F5 0%, ${C.gold}EB 55%, ${C.gold}E0 100%)`}>
      {label && <div style={{fontFamily: C.font, fontWeight: 900, fontSize: LABEL, lineHeight: LABEL_LH, letterSpacing: 6, color: INK_EM, opacity: 0.8, marginBottom: 15}}>{label}</div>}
      {children}
    </GlassShell>
  );
};
export const GPaper: React.FC<{label?: string; sub?: string; w?: number; children: React.ReactNode}> = ({label, sub, w = 900, children}) => {
  const C = useC();
  return (
    <GlassShell w={w} pad="40px 60px 48px" edge="rgba(255,255,255,0.7)" bg="linear-gradient(160deg, rgba(250,246,238,0.92), rgba(236,230,218,0.86))">
      {label && (
        <div style={{marginBottom: 22, display: 'flex', alignItems: 'baseline', gap: 18, lineHeight: LABEL_LH}}>
          <span style={{fontFamily: C.font, fontWeight: 800, fontSize: LABEL, color: C.coral, letterSpacing: 6}}>{label}</span>
          {sub && <span style={{fontFamily: C.font, fontWeight: 700, fontSize: LABEL_SUB, color: '#7A6E62', letterSpacing: 4}}>{sub}</span>}
        </div>
      )}
      {children}
    </GlassShell>
  );
};

// ---------- photo 卡：一个实体一张（公司 / 国家 / 人 / 商品）----------
// 玻璃薄边框住图，下面中文大词 + 英文小字
export const TPhoto: React.FC<{src: string; title?: React.ReactNode; sub?: string; w?: number; imgH?: number; dimTitle?: boolean; children?: React.ReactNode}> = ({src, title, sub, w = 420, imgH, dimTitle, children}) => {
  const C = useC();
  const ih = imgH ?? Math.round(w * 0.72);
  return (
    <GlassShell w={w} radius={26} pad="12px 12px 6px">
      <Img src={src} style={{width: '100%', height: ih, objectFit: 'cover', display: 'block', borderRadius: 18}} />
      {(title || sub) && (
        <div style={{padding: '12px 8px 8px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2}}>
          {title && <H size={44} color={dimTitle ? C.dim : C.white} align="center" style={{letterSpacing: 4, lineHeight: 1.1, textShadow: 'none'}}>{title}</H>}
          {sub && <T size={16} color={C.gold} style={{letterSpacing: 4, textShadow: 'none'}}>{sub}</T>}
        </div>
      )}
      {children}
    </GlassShell>
  );
};

// 卡壳分发：box / item 写了 card 时用它把内容包起来，并让里面的 H / T 自动切到卡内字色
export const CardShell: React.FC<{kind?: CardKind; label?: string; sub?: string; color?: string; w?: number; children: React.ReactNode}> = ({kind, label, sub, color, w, children}) => {
  if (!kind) return <>{children}</>;
  const inner = <CardCtx.Provider value={{kind}}>{children}</CardCtx.Provider>;
  if (kind === 'solid') return <GSolid label={label} w={w}>{inner}</GSolid>;
  if (kind === 'paper') return <GPaper label={label} sub={sub} w={w}>{inner}</GPaper>;
  if (kind === 'notch') return <GNotch label={label} sub={sub} w={w}>{inner}</GNotch>;
  return <GTab label={label ?? ''} color={color} w={w}>{inner}</GTab>;
};

// ---------- graph：卡片之间拉发光连线，表示关系 ----------
// nodes 的位置用相对于容器的像素；edges 在两端节点都出现后，从 a 向 b 生长（stroke-dashoffset）
// at 是第几条要点，delay 是那条开始后再过几帧（同一条要点里先后出）
export type GraphNode = {id: string; x: number; y: number; w?: number; h?: number; at: number; delay?: number; node: React.ReactNode};
export type GraphEdge = {from: string; to: string; at?: number; delay?: number; label?: string; color?: string};
export const Graph: React.FC<{w: number; h: number; nodes: GraphNode[]; edges: GraphEdge[]; stepAt: (i: number) => number; step: number}> = ({w, h, nodes, edges, stepAt, step}) => {
  const C = useC();
  const f = useCurrentFrame();
  const pos: Record<string, {cx: number; cy: number}> = {};
  // 连线锚在卡片中心：photo 卡高 ≈ 图高 + 字区，纯字 notch 卡 ≈ 150；也可以每个节点自己给 h
  nodes.forEach((n) => { pos[n.id] = {cx: n.x + (n.w ?? 360) / 2, cy: n.y + (n.h ?? 150) / 2}; });
  return (
    <div style={{position: 'relative', width: w, height: h}}>
      <svg width={w} height={h} style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}}>
        <defs>
          <filter id="gglow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="4" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
        </defs>
        {edges.map((e, i) => {
          const a = nodes.find((n) => n.id === e.from)!, b = nodes.find((n) => n.id === e.to)!;
          const start = (e.at !== undefined ? stepAt(e.at) + (e.delay ?? 0) : Math.max(stepAt(a.at) + (a.delay ?? 0), stepAt(b.at) + (b.delay ?? 0))) + 10;
          if (step < (e.at ?? Math.max(a.at, b.at))) return null;
          const k = interpolate(f, [start, start + DUR.move], [0, 1], {...clamp, easing: easeInOut});
          const p1 = pos[e.from], p2 = pos[e.to];
          const dx = p2.cx - p1.cx, dy = p2.cy - p1.cy;
          const len = Math.hypot(dx, dy);
          const mx = (p1.cx + p2.cx) / 2, my = (p1.cy + p2.cy) / 2 - Math.min(80, len * 0.15);
          const col = e.color ? (e.color in C ? C[e.color as keyof typeof C] : e.color) : C.gold;
          const d = `M ${p1.cx} ${p1.cy} Q ${mx} ${my} ${p2.cx} ${p2.cy}`;
          return (
            <g key={i} filter="url(#gglow)">
              <path d={d} fill="none" stroke={col} strokeWidth="3" strokeLinecap="round" strokeDasharray={len * 1.1} strokeDashoffset={len * 1.1 * (1 - k)} opacity={0.9} />
              {k >= 1 && <circle cx={p2.cx} cy={p2.cy} r="6" fill={col} />}
              {e.label && k >= 0.6 && <text x={mx} y={my - 10} textAnchor="middle" fill={C.dim} fontFamily={FONTS.sans} fontSize="24" fontWeight="700" opacity={interpolate(k, [0.6, 1], [0, 1], clamp)}>{e.label}</text>}
            </g>
          );
        })}
      </svg>
      {nodes.map((n) => step >= n.at ? (
        <div key={n.id} style={{position: 'absolute', left: n.x, top: n.y, width: n.w}}>
          <CardEnter at={stepAt(n.at) + (n.delay ?? 0)} dir={n.x < w / 2 ? 'left' : 'right'} dist={120}>{n.node}</CardEnter>
        </div>
      ) : null)}
    </div>
  );
};

export {INK, INK_EM};
