// 第 14 期的特殊画面。photo.json 里用 {"type":"custom","name":"xxx"} 引用（全屏覆盖层，盖在照片上、字的下面）。
// 出现时间按 粗剪审核完毕.mp4 的逐字时间对过（photo.json 里 bars / doc.beats 的 delay）。
//   doc    03 curb（D01）、15 dineout（D02 → 翻到 D03）、18 define（D04）：文档页，组件是 src/photo/docpage.tsx 的 DocPage，配置写在场景的 doc 里。
//          第一拍不在场景开头的（讲到一半才滑入），整层（黑底网格 + 页）跟着淡入 DUR.move，不然照片会一下硬切成黑底
//   bars   16 poorer：油价涨一倍，麦片打折货份额按店铺顾客收入四档涨了多少（27 / 17 / 18 / 15，NBER WP 13614 第 18 页，发布清单事实核对 5）；
//          出现时间写在场景的 bars 里：delay 柱子长出来，hiDelay 讲到「最低的那档」时第一根变金色，dimDelay 讲到「最高的那档」时中间两档压暗（只留两头对比）；收图用 photo.json 里这一条的 until
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {useC} from '../ui';
import {Sfx} from '../fx';
import {FONTS, H, P, T, at} from '../photo/kit';
import {DUR, clamp, easeOut} from '../photo/motion';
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

// ---------- 16：四档收入的柱状图 ----------
// 画在 S10 左上留给图的暗区（L 列 x 120–850、y 150–450，黑边下沿是 130），下面 BL 放「收入最低的五分之一家庭」那张卡（卡顶约 y 482）。
// 四个真点，柱高按数值线性画（27% → 120 px），不画纵轴刻度；最低收入那档讲到时变金色，其余白色。
// 字号都 ≥ 34（手机上 ≥ 19 px）：四档的美元分界写不下，只标两头「收入最低 / 收入最高」，分界留在发布清单事实核对 5。
const BARS = [
  {v: 27, label: '收入最低'},
  {v: 17, label: ''},
  {v: 18, label: ''},
  {v: 15, label: '收入最高'},
];
const X0 = 120, BW = 130, GAP = 70, BASE = 390, PX_PER = 120 / 27;
type BarsSpec = {at?: number; delay?: number; hiDelay?: number; dimDelay?: number};

const Bars: React.FC<P & {spec: SceneSpec}> = (p) => {
  const C = useC();
  const f = useCurrentFrame();
  const b = (p.spec as SceneSpec & {bars?: BarsSpec}).bars ?? {};
  const a = at(p, b.at ?? 0) + (b.delay ?? 0);
  const hi = at(p, b.at ?? 0) + (b.hiDelay ?? b.delay ?? 0);
  if (f < a) return null;
  const fade = (t: number) => interpolate(f, [t, t + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  const kHi = interpolate(f, [hi, hi + DUR.wipe], [0, 1], {...clamp, easing: easeOut});
  const dm = b.dimDelay === undefined ? null : at(p, b.at ?? 0) + b.dimDelay;
  const kDim = dm === null ? 0 : interpolate(f, [dm, dm + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  return (
    <AbsoluteFill style={{opacity: fade(a)}}>
      <Sfx at={hi} name="ding" vol={0.25} />
      <div style={{position: 'absolute', left: X0, top: 150, whiteSpace: 'nowrap'}}>
        <T size={36} color={C.white}>油价涨一倍 · 麦片打折货份额</T>
      </div>
      <div style={{position: 'absolute', left: X0 - 10, top: BASE, width: 4 * BW + 3 * GAP + 20, height: 2, background: `${C.white}66`}} />
      {BARS.map((bar, i) => {
        const t0 = a + 6 + i * 8;
        const k = interpolate(f, [t0, t0 + DUR.slow], [0, 1], {...clamp, easing: easeOut});
        const hgt = bar.v * PX_PER * k;
        const x = X0 + i * (BW + GAP);
        const gold = i === 0 ? kHi : 0;
        return (
          <div key={i} style={{opacity: i === 1 || i === 2 ? 1 - 0.65 * kDim : 1}}>
            <div style={{position: 'absolute', left: x, top: BASE - hgt, width: BW, height: hgt, borderRadius: '10px 10px 0 0', background: `${C.white}D9`}} />
            <div style={{position: 'absolute', left: x, top: BASE - hgt, width: BW, height: hgt, borderRadius: '10px 10px 0 0', background: C.gold, opacity: gold}} />
            <div style={{position: 'absolute', left: x - 30, width: BW + 60, top: BASE - bar.v * PX_PER - 50, textAlign: 'center', opacity: fade(t0 + DUR.slow - 6)}}>
              <H size={40} color={i === 0 && gold > 0.5 ? C.gold : C.white} align="center" style={NUM}>+{bar.v}%</H>
            </div>
            {bar.label && (
              <div style={{position: 'absolute', left: x - 35, width: BW + 70, top: BASE + 12, textAlign: 'center', whiteSpace: 'nowrap'}}>
                <T size={34}>{bar.label}</T>
              </div>
            )}
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

export const CUSTOMEP14: CustomMap = {doc: Doc, bars: Bars};
