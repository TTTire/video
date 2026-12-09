import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {useC} from './ui';
import {DUR, clamp, easeIn, easeInOut, easeOut} from './photo/motion';

// ---------- 音效 ----------
export {Sfx} from './sfx';
export type {SfxName} from './sfx';

// ---------- 场景入场 ----------
// 柔切 / 缩放 / 横推 / 章节卡翻页：新场景在上一场上面淡进来（Episode 让上一场多画 DUR.cross 帧垫在下面），不暗场；硬切直接换。
// 场景层本身不缓推：照片自己推拉（kit.tsx Photo），字留在原位，字幕线 y=820、抖音图标列 x≥1620 按画面坐标算就是准的。
export type Enter = 'zoom' | 'slideL' | 'blur' | 'flip' | 'cut';
// 交叠的这几帧里新场景的字和卡先不进，等转场走完再出（同一时刻只有一个焦点）
export const EnterHoldCtx = React.createContext(0);
export const SceneMotion: React.FC<{enter: Enter; children: React.ReactNode}> = ({enter, children}) => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  if (enter === 'cut') return <AbsoluteFill>{children}</AbsoluteFill>;
  const p = spring({frame: f, fps, config: {damping: 18, stiffness: 110}});
  const o = interpolate(f, [0, DUR.cross], [0, 1], {...clamp, easing: easeOut});
  const tf = enter === 'zoom' ? `scale(${1.18 - 0.18 * p})` : enter === 'slideL' ? `translateX(${(1 - p) * 260}px)` : enter === 'flip' ? `perspective(1400px) rotateX(${(1 - p) * -70}deg)` : undefined;
  return (
    <EnterHoldCtx.Provider value={DUR.cross}>
      <AbsoluteFill style={{opacity: o, transform: tf, filter: enter === 'flip' ? undefined : `blur(${(1 - p) * 14}px)`}}>{children}</AbsoluteFill>
    </EnterHoldCtx.Provider>
  );
};

// ---------- 常用动效元件 ----------
// 印章：从 3 倍越落越快砸下来，第 STAMP_LAND 帧落定，音效对这一帧
export const STAMP_LAND = 6;
export const Stamp: React.FC<{at: number; children: React.ReactNode; color?: string; rotate?: number; size?: number}> = ({at, children, color, rotate = -10, size = 90}) => {
  const C = useC();
  const f = useCurrentFrame();
  if (f < at) return null;
  const s = interpolate(f - at, [0, STAMP_LAND], [3, 1], {...clamp, easing: easeIn});
  const o = interpolate(f - at, [0, 3], [0, 1], clamp);
  const col = color ?? C.coral;
  return (
    <div style={{transform: `rotate(${rotate}deg) scale(${s})`, opacity: o, border: `10px solid ${col}`, color: col, fontFamily: C.font, fontWeight: 900, fontSize: size, padding: '4px 34px', borderRadius: 18, letterSpacing: 6, boxShadow: `0 0 40px ${col}66`, background: '#0006'}}>{children}</div>
  );
};

// 画出来的删除线：像手划一笔，起笔收笔慢、中间快
export const StrikeLine: React.FC<{at: number; color?: string}> = ({at, color}) => {
  const C = useC();
  const f = useCurrentFrame();
  const w = interpolate(f, [at, at + DUR.wipe], [0, 104], {...clamp, easing: easeInOut});
  return <div style={{position: 'absolute', left: '-2%', top: '50%', height: 14, width: `${w}%`, background: color ?? C.coral, borderRadius: 7, transform: 'rotate(-3deg)', boxShadow: `0 0 20px ${color ?? C.coral}`}} />;
};

// 数字滚动
// decimals：保留几位小数（18.5% 这类数写 1；不写按整数滚）
export const CountUp: React.FC<{from?: number; to: number; at: number; dur?: number; format?: (n: number) => string; decimals?: number}> = ({from = 0, to, at, dur = DUR.slow, format, decimals = 0}) => {
  const f = useCurrentFrame();
  const v = interpolate(f, [at, at + dur], [from, to], {...clamp, easing: easeOut});
  if (decimals > 0) return <>{v.toFixed(decimals)}</>;
  const n = Math.round(v);
  return <>{format ? format(n) : n.toLocaleString('en-US')}</>;
};

// 文字入场：纯渐显，不动位置；先快后稳，第 2 帧就到一半
export const FadeIn: React.FC<{at: number; children: React.ReactNode; style?: React.CSSProperties}> = ({at, children, style}) => {
  const f = useCurrentFrame();
  const o = interpolate(f, [at, at + DUR.fade], [0, 1], {...clamp, easing: easeOut});
  return <div style={{opacity: o, ...style}}>{children}</div>;
};
