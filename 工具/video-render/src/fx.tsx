import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {useC} from './ui';

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

// ---------- 音效 ----------
export {Sfx} from './sfx';
export type {SfxName} from './sfx';

// ---------- 场景入场/出场 + 镜头缓推 ----------
export type Enter = 'zoom' | 'slideL' | 'blur' | 'flip' | 'cut';
export const SceneMotion: React.FC<{dur: number; enter: Enter; children: React.ReactNode}> = ({dur, enter, children}) => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  const p = enter === 'cut' ? 1 : spring({frame: f, fps, config: {damping: 18, stiffness: 110}});
  const out = enter === 'cut' ? 0 : interpolate(f, [dur - 10, dur], [0, 1], clamp);
  const push = interpolate(f, [0, dur], [1, 1.045]);
  let tf = '', filter = '';
  if (enter === 'zoom') tf = `scale(${1.18 - 0.18 * p})`;
  if (enter === 'slideL') tf = `translateX(${(1 - p) * 260}px)`;
  if (enter === 'flip') tf = `perspective(1400px) rotateX(${(1 - p) * -70}deg)`;
  if (enter !== 'flip' && enter !== 'cut') filter = `blur(${(1 - p) * 14 + out * 10}px)`;
  return (
    <AbsoluteFill style={{opacity: Math.min(p * 1.4, 1) * (1 - out), transform: `${tf} scale(${push + out * 0.06}) translate(0px, 0px)`, filter}}>
      {children}
    </AbsoluteFill>
  );
};

// ---------- 常用动效元件 ----------
// 从远处砸下来的印章
export const Stamp: React.FC<{at: number; children: React.ReactNode; color?: string; rotate?: number; size?: number}> = ({at, children, color, rotate = -10, size = 90}) => {
  const C = useC();
  const f = useCurrentFrame();
  if (f < at) return null;
  const s = interpolate(f - at, [0, 6], [3, 1], clamp);
  const o = interpolate(f - at, [0, 3], [0, 1], clamp);
  const col = color ?? C.coral;
  return (
    <div style={{transform: `rotate(${rotate}deg) scale(${s})`, opacity: o, border: `10px solid ${col}`, color: col, fontFamily: C.font, fontWeight: 900, fontSize: size, padding: '4px 34px', borderRadius: 18, letterSpacing: 6, boxShadow: `0 0 40px ${col}66`, background: '#0006'}}>{children}</div>
  );
};

// 画出来的删除线
export const StrikeLine: React.FC<{at: number; color?: string}> = ({at, color}) => {
  const C = useC();
  const f = useCurrentFrame();
  const w = interpolate(f, [at, at + 12], [0, 104], clamp);
  return <div style={{position: 'absolute', left: '-2%', top: '50%', height: 14, width: `${w}%`, background: color ?? C.coral, borderRadius: 7, transform: 'rotate(-3deg)', boxShadow: `0 0 20px ${color ?? C.coral}`}} />;
};

// 数字滚动
// decimals：保留几位小数（18.5% 这类数写 1；不写按整数滚）
export const CountUp: React.FC<{from?: number; to: number; at: number; dur?: number; format?: (n: number) => string; decimals?: number}> = ({from = 0, to, at, dur = 30, format, decimals = 0}) => {
  const f = useCurrentFrame();
  const v = interpolate(f, [at, at + dur], [from, to], {...clamp, easing: (t) => 1 - Math.pow(1 - t, 3)});
  if (decimals > 0) return <>{v.toFixed(decimals)}</>;
  const n = Math.round(v);
  return <>{format ? format(n) : n.toLocaleString('en-US')}</>;
};

// 文字入场：纯渐显，不动位置
export const FADE_FRAMES = 10;
export const FadeIn: React.FC<{at: number; children: React.ReactNode; style?: React.CSSProperties}> = ({at, children, style}) => {
  const f = useCurrentFrame();
  const o = interpolate(f, [at, at + FADE_FRAMES], [0, 1], clamp);
  return <div style={{opacity: o, ...style}}>{children}</div>;
};
