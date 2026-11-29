// 第 12 期的特殊画面。photo.json 里用 {"type":"custom","name":"xxx"} 引用（全屏覆盖层，盖在照片上、字的下面）。
// 本期基本一条要点一个场景（只有 08 markup、10 chase 各跨两条），场景里的先后都写成「这条要点开始后第几帧」：at(p, 0) + N。
// 现在的 N 是录前估的（make_timeline.py --cpm 200 按讲稿卡字数摊的）；录完按粗剪 words.json 的逐字时间重对，photo.json 和这里一起改。
//   doc    02 then（D04 → 翻到 D05）、15 blocked（D02）、17 loss（D01）、18 cable（D03）：文档页，组件是 src/photo/docpage.tsx 的 DocPage，
//          配置写在场景的 doc 里。18 是讲到研究时才滑入：整层（黑底网格 + 页）跟着淡入 DUR.move，不然照片会一下硬切成黑底；场景一开头就出的不加
//   hook   01 noodle：黄牛原话，文楷 + 金色引号、逐字入场（引擎的 h 写了 quote 就不走 stagger）；字、出现时间、字号写在场景的 hook 里
//   price  20 forces：飞天茅台的两个价，官方价往上、批发价往下，2026-11 并拢（示意）
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {useC} from '../ui';
import {Sfx} from '../fx';
import {FONTS, H, P, REGIONS, SHADOW, T, at} from '../photo/kit';
import {DUR, clamp, easeInOut, easeOut} from '../photo/motion';
import {CustomMap, SceneSpec} from '../photo/engine';
import {DocPage, DocSpec} from '../photo/docpage';

const NUM: React.CSSProperties = {fontFamily: FONTS.num, fontVariantNumeric: 'tabular-nums', letterSpacing: 0, lineHeight: 1};

// ---------- 文档页：场景中途才出的，整层淡入 ----------
const Doc: React.FC<P & {spec: SceneSpec}> = (p) => {
  const f = useCurrentFrame();
  const b0 = (p.spec as SceneSpec & {doc?: DocSpec}).doc?.beats[0];
  const t0 = b0 ? at(p, b0.at ?? 0) + (b0.delay ?? 0) : 0;
  if (t0 <= 0) return <DocPage {...p} />;
  return (
    <AbsoluteFill style={{opacity: interpolate(f, [t0, t0 + DUR.move], [0, 1], {...clamp, easing: easeOut})}}>
      <DocPage {...p} />
    </AbsoluteFill>
  );
};

// ---------- 01：对白逐字入场 ----------
// 和引擎 stagger 同一套：每字晚 3 帧、DUR.fade 帧渐显、上浮 0.25×字号；长相和引擎 Quote 一样（文楷、白字、金色引号、投影），放在 TL
type HookSpec = {text: string; at?: number; delay?: number; size?: number};
const Hook: React.FC<P & {spec: SceneSpec}> = (p) => {
  const C = useC();
  const f = useCurrentFrame();
  const h = (p.spec as SceneSpec & {hook?: HookSpec}).hook;
  if (!h) return null;
  const a = at(p, h.at ?? 0) + (h.delay ?? 0);
  if (f < a) return null;
  const size = h.size ?? 84;
  const lines = h.text.split(/\\n|\n/);
  let n = 0;
  const glyph = (ch: string, gold = false) => {
    const i = n++;
    const k = easeOut(Math.min(1, Math.max(0, (f - a - i * 3) / DUR.fade)));
    return <span key={i} style={{display: 'inline-block', opacity: k, transform: `translateY(${(1 - k) * 0.25 * size}px)`, color: gold ? C.gold : undefined}}>{ch}</span>;
  };
  return (
    <div style={{position: 'absolute', left: REGIONS.TL.x, top: REGIONS.TL.y, width: REGIONS.TL.w, fontFamily: FONTS.kai, fontWeight: 500, fontSize: size, lineHeight: 1.4, letterSpacing: 1, color: C.white, textShadow: SHADOW}}>
      {lines.map((ln, li) => (
        <div key={li}>
          {li === 0 && glyph('“', true)}
          {Array.from(ln).map((ch) => glyph(ch))}
          {li === lines.length - 1 && glyph('”', true)}
        </div>
      ))}
    </div>
  );
};

// ---------- 20：飞天茅台的两个价，2021-01 → 2026-11（示意） ----------
// 只有四个真点（发布清单事实核对 1、2、4）：官方价 2021-01 1499、2026-11 1639；批发价 2021-01 原箱 3000+（1 月 12 日首次破 3000）、2026-11-17 散瓶 1660。
// 两个批发价点口径不同，点上标「原箱」「散瓶」；点和点之间的连线是示意，线上标「示意」。竖轴按价格线性画、不画刻度。
// 画在 S14 左上留给图的暗区（L 列 x 100–880、y 118–376），下面 ML（y 400）放「两头一起往中间走」，BL 放「另外几股力」那张卡。官方价往上 teal、批发价往下 coral。
type Pt = [number, number];
const PX0 = 150, PX1 = 690;                                  // 2021-01 / 2026-11
const py = (v: number) => 180 + ((3000 - v) * 110) / 1501;   // 3000 → 180、1499 → 290；1660 / 1639 → 278 / 280，并成一个点
const AXIS = 334;
const OFFICIAL: [Pt, Pt] = [[PX0, py(1499)], [PX1, py(1639)]];
const WHOLESALE: [Pt, Pt] = [[PX0, py(3000)], [PX1, py(1660)]];
const lerp = (l: [Pt, Pt], k: number): Pt => [l[0][0] + (l[1][0] - l[0][0]) * k, l[0][1] + (l[1][1] - l[0][1]) * k];
// 对口播（3.1 开始后第几帧）：「茅台价差缩成这样」(+16) 出图和 2021 年的两个点；「官方价自己从 1499 调到了 1639」(+152…216) 画官方价；
// 「白酒需求这两年在走弱，又赶上淡季，双 11 也放了一大批货」(+256…455) 慢慢画批发价，到 1660 并拢
const T_IN = 16, OFF_A = 152, OFF_B = 212, WHO_A = 256, WHO_B = 420;

const Seg: React.FC<{a: Pt; b: Pt; color: string}> = ({a, b, color}) => (
  <>
    <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke={color} strokeWidth={16} strokeOpacity={0.16} strokeLinecap="round" />
    <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke={color} strokeWidth={6} strokeLinecap="round" />
  </>
);
const Dot: React.FC<{p: Pt; color: string}> = ({p, color}) => <circle cx={p[0]} cy={p[1]} r={9} fill={color} stroke="#FFFFFF" strokeWidth={3} />;
const Lbl: React.FC<{x: number; y: number; o: number; children: React.ReactNode}> = ({x, y, o, children}) => (
  <div style={{position: 'absolute', left: x, top: y, opacity: o, display: 'flex', alignItems: 'baseline', gap: 10, whiteSpace: 'nowrap'}}>{children}</div>
);

const Price: React.FC<P> = (p) => {
  const C = useC();
  const f = useCurrentFrame();
  const s0 = at(p, 0);
  if (f < s0 + T_IN) return null;
  const fade = (t: number) => interpolate(f, [s0 + t, s0 + t + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  const ko = interpolate(f, [s0 + OFF_A, s0 + OFF_B], [0, 1], {...clamp, easing: easeInOut});
  const kw = interpolate(f, [s0 + WHO_A, s0 + WHO_B], [0, 1], {...clamp, easing: easeInOut});
  const offEnd = lerp(OFFICIAL, ko), whoEnd = lerp(WHOLESALE, kw);
  const note = <T size={22} style={{letterSpacing: 4, opacity: 0.75}}>示意</T>;
  return (
    <AbsoluteFill style={{opacity: fade(T_IN)}}>
      <Sfx at={s0 + WHO_B} name="ding" vol={0.25} />
      <svg width={1920} height={1080} style={{position: 'absolute', left: 0, top: 0}}>
        <line x1={PX0 - 30} y1={AXIS} x2={PX1 + 10} y2={AXIS} stroke={`${C.white}55`} strokeWidth={2} />
        {ko > 0 && <Seg a={OFFICIAL[0]} b={offEnd} color={C.teal} />}
        {kw > 0 && <Seg a={WHOLESALE[0]} b={whoEnd} color={C.coral} />}
        <Dot p={OFFICIAL[0]} color={C.teal} />
        <Dot p={WHOLESALE[0]} color={C.coral} />
        {ko > 0 && <Dot p={offEnd} color={C.teal} />}
        {kw > 0 && <Dot p={whoEnd} color={C.coral} />}
      </svg>
      <Lbl x={PX0 + 22} y={118} o={1}><T size={26} color={C.coral}>批发价</T><H size={44} style={NUM}>3000+</H><T size={24}>原箱</T></Lbl>
      <Lbl x={PX0 + 22} y={232} o={1}><T size={26} color={C.teal}>官方价</T><H size={44} style={NUM}>1499</H></Lbl>
      <Lbl x={410} y={188} o={fade(WHO_A + 40)}>{note}</Lbl>
      <Lbl x={410} y={293} o={fade(OFF_A + 30)}>{note}</Lbl>
      <Lbl x={PX1 + 22} y={226} o={fade(WHO_B)}><H size={44} style={NUM}>1660</H><T size={24}>散瓶</T></Lbl>
      <Lbl x={PX1 + 22} y={290} o={fade(OFF_B)}><H size={44} style={NUM}>1639</H></Lbl>
      <Lbl x={PX0 - 48} y={342} o={1}><T size={24}>2021-01</T></Lbl>
      <Lbl x={PX1 - 48} y={342} o={1}><T size={24}>2026-11</T></Lbl>
    </AbsoluteFill>
  );
};

export const CUSTOMEP12: CustomMap = {doc: Doc, hook: Hook, price: Price};
