// 第 15 期的特殊画面。photo.json 里用 {"type":"custom","name":"xxx"} 引用（全屏覆盖层，盖在照片上、字的下面）。
// 场景里的先后都写成「这条要点开始后第几帧」：at(p, 0) + N。录前 N 按讲稿卡字数估（make_timeline.py 的估算时间轴），
// 录完按粗剪的逐字时间改，和 photo.json 里的 delay 一起改。
//   doc   09 define（D01）、14 official（D02）、17 survey（D03 → D04 → D05）：文档页，组件是 src/photo/docpage.tsx 的 DocPage，
//         配置写在场景的 doc 里；三处都是场景一开头就滑入，不用另包淡入
//   bars  03 bars：2019 年五种肉的全年涨幅柱状图（统计局赵茂宏 2020-01-19 解读，发布清单事实核对 3）
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {useC} from '../ui';
import {Sfx} from '../fx';
import {FONTS, P, SHADOW, T, at} from '../photo/kit';
import {DUR, clamp, easeOut} from '../photo/motion';
import {CustomMap} from '../photo/engine';
import {DocPage} from '../photo/docpage';

const NUM: React.CSSProperties = {fontFamily: FONTS.num, fontVariantNumeric: 'tabular-nums', letterSpacing: 0, lineHeight: 1};

// ---------- 03：2019 年五种肉的全年涨幅 ----------
// 数据：猪肉 42.5、牛肉 12.1、羊肉 11.9、鸡肉 11.7、鸭肉 8.1（%，全年平均、比上年）。柱高按数值线性画，不画刻度。
// 画在 S03 右侧留给图的暗区：x 842–1600（不进抖音图标列）、y 120–790（类别名到 y 790 为止，不进字幕区），底线 y 730，猪肉那根 470 高。
// 猪肉用本期金色（主角），另外四根白色；四根矮柱上方一道括线「都不得猪瘟」。
// 对口播（0.3 从 00:27.62 起算）：「那一年算下来」(+95) 出标题；「猪肉平均涨了 42.5%」(+143) 长猪肉；
// 「鸡肉也涨了 11.7%」(+227) 长鸡肉；「牛肉、羊肉、鸭肉」(+295/+314/+329) 依次长出；「一样都没落下」(+347) 出括线
type Bar = {name: string; v: number; at: number};
const BARS: Bar[] = [
  {name: '猪肉', v: 42.5, at: 143},
  {name: '牛肉', v: 12.1, at: 292},
  {name: '羊肉', v: 11.9, at: 300},
  {name: '鸡肉', v: 11.7, at: 227},
  {name: '鸭肉', v: 8.1, at: 308},
];
const BASE = 730, K = 470 / 42.5, BW = 110, GAP = 52;
const X0 = 1600 - (BARS.length * BW + (BARS.length - 1) * GAP);   // 842
const barX = (i: number) => X0 + i * (BW + GAP);
const T_TITLE = 95, T_BRACKET = 335;
const BR_Y = BASE - 12.1 * K - 104;   // 括线高度：四根矮柱里最高的那根再往上 104，让开柱顶的数

const Bars: React.FC<P> = (p) => {
  const C = useC();
  const f = useCurrentFrame();
  const s0 = at(p, 0);
  if (f < s0 + T_TITLE) return null;
  const fade = (t: number) => interpolate(f, [s0 + t, s0 + t + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  const bx0 = barX(1), bx1 = barX(BARS.length - 1) + BW;
  return (
    <AbsoluteFill>
      <Sfx at={s0 + BARS[0].at + DUR.slow} name="ding" vol={0.25} />
      <div style={{position: 'absolute', left: X0, top: 120, opacity: fade(T_TITLE)}}>
        <T size={36} style={{letterSpacing: 2}}>2019 年 · 全年平均涨幅</T>
      </div>
      <svg width={1920} height={1080} style={{position: 'absolute', left: 0, top: 0}}>
        {BARS.map((b, i) => {
          const h = b.v * K * interpolate(f, [s0 + b.at, s0 + b.at + DUR.slow], [0, 1], {...clamp, easing: easeOut});
          return h > 0 ? <rect key={i} x={barX(i)} y={BASE - h} width={BW} height={h} rx={6} fill={i === 0 ? C.gold : C.white} fillOpacity={i === 0 ? 1 : 0.86} /> : null;
        })}
        {f >= s0 + T_BRACKET && (
          <path d={`M ${bx0} ${BR_Y + 22} V ${BR_Y} H ${bx1} V ${BR_Y + 22}`} fill="none" stroke={C.white} strokeWidth={3} strokeOpacity={fade(T_BRACKET)} />
        )}
      </svg>
      {BARS.map((b, i) => (
        <React.Fragment key={i}>
          <div style={{position: 'absolute', left: barX(i) - 30, width: BW + 60, top: BASE - b.v * K - 58, textAlign: 'center', opacity: fade(b.at + DUR.slow - 6), ...NUM, fontSize: 44, color: i === 0 ? C.gold : C.white, textShadow: SHADOW}}>{b.v}%</div>
          <div style={{position: 'absolute', left: barX(i) - 20, width: BW + 40, top: BASE + 12, textAlign: 'center', opacity: fade(b.at)}}>
            <T size={36} color={C.white}>{b.name}</T>
          </div>
        </React.Fragment>
      ))}
      <div style={{position: 'absolute', left: bx0, width: bx1 - bx0, top: BR_Y - 56, textAlign: 'center', opacity: fade(T_BRACKET)}}>
        <T size={36} color={C.white}>都不得猪瘟</T>
      </div>
    </AbsoluteFill>
  );
};

export const CUSTOMEP15: CustomMap = {doc: DocPage, bars: Bars};
