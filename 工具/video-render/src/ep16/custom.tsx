// 第 16 期的特殊画面。photo.json 里用 {"type":"custom","name":"xxx"} 引用（全屏覆盖层，盖在照片上、字的下面）。
// 录前版：场景里的先后都按讲稿卡字数估的时间轴写（「这条要点开始后第几帧」：at(p, i) + N），录完按粗剪逐字时间和 photo.json 一起改。
//   doc   09 potato（讲到 1.4 才滑入：D01 → 翻到 D02）、12 paper（D01）、16 result（D03）：文档页，组件是 src/photo/docpage.tsx 的 DocPage，
//         配置写在场景的 doc 里。09 是场景中途才出：整层（黑底网格 + 页）跟着淡入 DUR.move，不然照片会一下硬切成黑底；场景一开头就出的不加
//   hook  01 hook：斯蒂格勒那句话，文楷 + 金色引号、逐字入场（引擎的 h 写了 quote 就不走 stagger）；居中母版，字、出现时间、字号写在场景的 hook 里
//   kcal  17 kcal：湖南这些人家一天的热量从哪来（补贴前），一条拆分条：米 64%（论文表 2），其余灰色不标数；出现时间写在场景的 kcal 里
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {useC} from '../ui';
import {FONTS, H, P, REGIONS, SHADOW, T, at} from '../photo/kit';
import {DUR, clamp, easeOut} from '../photo/motion';
import {CustomMap, SceneSpec} from '../photo/engine';
import {DocPage, DocSpec} from '../photo/docpage';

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

// ---------- 01：对白逐字入场（居中） ----------
// 和引擎 stagger 同一套：每字晚 3 帧、DUR.fade 帧渐显、上浮 0.25×字号；长相和引擎 Quote 一样（文楷、白字、金色引号、投影）。
// 本期是 center 母版 + 2.35:1 黑边：字放 TW 那一行（x 90、宽 1740、居中），顶在 y 200，避开上面 130 的黑边
type HookSpec = {text: string; at?: number; delay?: number; size?: number; top?: number};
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
    <div style={{position: 'absolute', left: REGIONS.TW.x, top: h.top ?? 200, width: REGIONS.TW.w, textAlign: 'center', fontFamily: FONTS.kai, fontWeight: 500, fontSize: size, lineHeight: 1.4, letterSpacing: 1, color: C.white, textShadow: SHADOW}}>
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

// ---------- 17：一天的热量从哪来（湖南，补贴前） ----------
// 只有一个真数：米占热量 64%（论文表 2，发布清单事实核对 7）；其余几样（油、面、肉蛋、菜、豆）合成一段灰色，不标数。
// 整条一起淡入（不从 0 长到 64%：长的过程会经过从没存在过的占比），米那段随后亮起金色。
// 画在照片上半部：条 x 300–1600（右边界不过 SAFE_RIGHT_X）、y 330–420；上面一行小字说口径，下面 y 470 起留给引擎的结论字
type KcalSpec = {at?: number; delay?: number};
const BAR = {x: 300, y: 330, w: 1300, h: 90};
const RICE = 0.64;
const Kcal: React.FC<P & {spec: SceneSpec}> = (p) => {
  const C = useC();
  const f = useCurrentFrame();
  const k = (p.spec as SceneSpec & {kcal?: KcalSpec}).kcal ?? {};
  const a = at(p, k.at ?? 0) + (k.delay ?? 0);
  if (f < a) return null;
  const inK = interpolate(f, [a, a + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  const lift = interpolate(f, [a, a + DUR.move], [24, 0], {...clamp, easing: easeOut});
  const glow = interpolate(f, [a + DUR.move, a + DUR.move + DUR.wipe], [0, 1], {...clamp, easing: easeOut});
  const riceW = Math.round(BAR.w * RICE);
  return (
    <AbsoluteFill style={{opacity: inK, transform: `translateY(${lift}px)`}}>
      <div style={{position: 'absolute', left: BAR.x, top: BAR.y - 64, width: BAR.w, textAlign: 'center'}}>
        <T size={30} style={{letterSpacing: 4, textShadow: SHADOW}}>湖南这些人家 · 一天的热量从哪来（补贴前）</T>
      </div>
      <div style={{position: 'absolute', left: BAR.x, top: BAR.y, width: BAR.w, height: BAR.h, borderRadius: 18, overflow: 'hidden', display: 'flex',
        border: `1px solid ${C.white}55`, boxShadow: '0 30px 70px -24px #000000CC'}}>
        <div style={{width: riceW, height: '100%', background: C.gold, opacity: 0.55 + 0.45 * glow, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 18}}>
          <H size={52} color="#1A0E06" style={{lineHeight: 1, textShadow: 'none'}}>米</H>
          <H size={56} color="#1A0E06" style={{lineHeight: 1, fontFamily: FONTS.num, letterSpacing: 0, textShadow: 'none'}}>64%</H>
        </div>
        <div style={{flex: 1, height: '100%', background: `${C.white}1F`, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
          <T size={30} color={C.dim}>油、面、肉蛋、菜、豆……</T>
        </div>
      </div>
      <div style={{position: 'absolute', left: BAR.x + riceW - 1, top: BAR.y - 8, width: 2, height: BAR.h + 16, background: C.white, opacity: 0.6 * glow}} />
    </AbsoluteFill>
  );
};

export const CUSTOMEP16: CustomMap = {doc: Doc, hook: Hook, kcal: Kcal};
