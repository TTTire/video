// 第 13 期的特殊画面。photo.json 里用 {"type":"custom","name":"xxx"} 引用（全屏覆盖层，盖在照片上、字的下面）。
// 录前版：场景里的先后都写成「这条要点开始后第几帧」，按讲稿卡字数估的时间轴排；录完照粗剪逐字时间改 photo.json。
//   doc   04 column（D01 → D02）、12 engel（D03 → D04）、16 abc（D05）：文档页，组件是 src/photo/docpage.tsx 的 DocPage，配置写在场景的 doc 里；
//         第一拍不在场景开头的，整层（黑底网格 + 页）跟着淡入 DUR.move，不然照片会一下硬切成黑底
//   bars  02 share、15 bars、17 eatout、18 squeeze：100% 堆叠条，吃喝那一段金色、其余米灰；配置写在场景的 bars 里。
//         15 先按金额画长短（rows 写了 total、写了 normAt），2013 短、2025 长，标倍数；到 normAt 两条一起拉满成 100%，换成占比
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {useC} from '../ui';
import {Sfx} from '../fx';
import {FONTS, H, P, T, at} from '../photo/kit';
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

// ---------- 100% 堆叠条 ----------
// rows：每行一年。pct 吃喝那一段占这一行的百分比（照来源写一位小数）；total 只在「先按金额画长短」时写（同一单位，最长那行画满）。
// partNote / restNote：按金额画的阶段，两段上方各标一句（倍数），到 normAt 换成占比。color：这一行占比数字的颜色（默认 gold）。
// at / delay：第一行出现；gap：行与行错开几帧。x / y / w：整张图的框（默认右列 x 760、y 300、宽 860，右边界 1620）。
type BarRow = {label: string; pct: number; total?: number; partNote?: string; restNote?: string; color?: string};
type BarsSpec = {
  rows: BarRow[]; seg: string; rest: string;
  at?: number; delay?: number; gap?: number;
  noteAt?: [number, number]; normAt?: [number, number];
  x?: number; y?: number; w?: number;
};
const LBL = 112, BAR_H = 54, PITCH = 132, HEAD = 58;

const Key: React.FC<{color: string; text: string}> = ({color, text}) => (
  <div style={{display: 'flex', alignItems: 'center', gap: 12}}>
    <div style={{width: 26, height: 26, borderRadius: 7, background: color, boxShadow: '0 4px 14px #0008'}} />
    <T size={28}>{text}</T>
  </div>
);

const Bars: React.FC<P & {spec: SceneSpec}> = (p) => {
  const C = useC();
  const f = useCurrentFrame();
  const b = (p.spec as SceneSpec & {bars?: BarsSpec}).bars;
  if (!b) return null;
  const t0 = at(p, b.at ?? 0) + (b.delay ?? 0);
  if (f < t0) return null;
  const X = b.x ?? 760, Y = b.y ?? 300, W = b.w ?? 860, BW = W - LBL;
  const abs = !!b.normAt && b.rows.every((r) => r.total);
  const maxT = Math.max(...b.rows.map((r) => r.total ?? 1));
  const tn = abs && b.normAt ? at(p, b.normAt[0]) + b.normAt[1] : -1;
  const kN = abs ? interpolate(f, [tn, tn + DUR.move * 1.5], [0, 1], {...clamp, easing: easeInOut}) : 1;
  const tNote = b.noteAt ? at(p, b.noteAt[0]) + b.noteAt[1] : null;
  const kNote = tNote === null ? 0 : (1 - kN) * interpolate(f, [tNote, tNote + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  const kHead = interpolate(f, [t0, t0 + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  return (
    <AbsoluteFill>
      {abs && <Sfx at={tn} name="whoosh" vol={0.25} />}
      <div style={{position: 'absolute', left: X + LBL, top: Y, display: 'flex', gap: 36, opacity: kHead}}>
        <Key color={C.gold} text={b.seg} />
        <Key color={`${C.white}55`} text={b.rest} />
      </div>
      {b.rows.map((r, i) => {
        const ti = t0 + i * (b.gap ?? 12);
        const kIn = interpolate(f, [ti, ti + DUR.move], [0, 1], {...clamp, easing: easeOut});
        const lenAbs = abs ? (r.total as number) / maxT : 1;
        const len = (lenAbs + (1 - lenAbs) * kN) * kIn;          // 整条的长度（占满 = 1）
        const seg = (r.pct / 100) * len;                         // 吃喝那一段：占这一行的比例不变
        const top = Y + HEAD + i * PITCH;
        const kPct = (abs ? kN : 1) * interpolate(f, [ti + 12, ti + 12 + DUR.fade], [0, 1], {...clamp, easing: easeOut});
        return (
          <React.Fragment key={i}>
            <div style={{position: 'absolute', left: X, top: top + 44, width: LBL - 18, display: 'flex', justifyContent: 'flex-end', opacity: kIn}}>
              <H size={42} style={NUM}>{r.label}</H>
            </div>
            <div style={{position: 'absolute', left: X + LBL, top: top + 40, width: BW * len, height: BAR_H, borderRadius: 12, overflow: 'hidden', background: `${C.white}30`, border: `2px solid ${C.white}44`, boxShadow: '0 16px 40px #000A'}}>
              <div style={{position: 'absolute', left: 0, top: 0, bottom: 0, width: `${r.pct}%`, background: `linear-gradient(180deg, ${C.gold}, ${C.gold}C8)`}} />
            </div>
            <div style={{position: 'absolute', left: X + LBL + 4, top: top - 6, opacity: kPct}}>
              <H size={44} color={r.color === 'coral' ? C.coral : r.color === 'teal' ? C.teal : C.gold} style={NUM}>{`${r.pct.toFixed(1)}%`}</H>
            </div>
            {r.partNote && <div style={{position: 'absolute', left: X + LBL + 4, top: top - 4, opacity: kNote}}><H size={40} color={C.gold} style={NUM}>{r.partNote}</H></div>}
            {r.restNote && <div style={{position: 'absolute', left: X + LBL + BW * seg + 18, top: top - 4, opacity: kNote}}><H size={40} color={C.white} style={NUM}>{r.restNote}</H></div>}
          </React.Fragment>
        );
      })}
    </AbsoluteFill>
  );
};

export const CUSTOMEP13: CustomMap = {doc: Doc, bars: Bars};
