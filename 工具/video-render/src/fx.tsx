import React from 'react';
import {AbsoluteFill, Sequence, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {useC, useStep} from './ui';
import {DUR, clamp, easeIn, easeInOut, easeOut, easeOutPop} from './photo/motion';
import {SLAM_HIT, slamMotion} from './photo/numfx';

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

// ---------- 文字按角色入场（试验，默认关；photo.json style.textEnter = "role"，或元素上写 "enter"）----------
// 砸入 slam（核心大词：从大往小落位，模糊同时清掉，和 numfx 的 Slam 同一条曲线，不响）/ 墨迹扫出 wipe（左右对照的大字：从左往右扫出，前缘虚化）/
// 上浮 rise（小标题、说明字：往上浮一点、清掉模糊、同时淡入）/ 弹出 pop（小物件、名牌：一丁点过冲）/ 硬换 cut（踩着节拍换的字：直接出现）/ fade = 原来的渐显
// 停稳以后不留 transform / filter / mask：那一帧起和没做入场一模一样，字不糊。lead：同一组里错开出发（晚几帧出发，一起停稳）
export type TextEnterKind = 'fade' | 'rise' | 'wipe' | 'slam' | 'pop' | 'cut';
export const TextEnter: React.FC<{kind: TextEnterKind; at: number; lead?: number; dist?: number; origin?: string; children: React.ReactNode}> = ({kind, at, lead = 0, dist = 22, origin = '50% 50%', children}) => {
  const f = useCurrentFrame();
  if (kind === 'fade') return <FadeIn at={at}>{children}</FadeIn>;
  if (kind === 'cut') return <div style={{opacity: f >= at ? 1 : 0}}>{children}</div>;
  const start = at + lead;
  if (f < start) return <div style={{opacity: 0}}>{children}</div>;
  if (kind === 'slam') {
    // 组里错开出发时把时间压一下，照样在 at + DUR.slam 撞上
    const d = (f - start) * SLAM_HIT / Math.max(1, SLAM_HIT - lead);
    if (d >= SLAM_HIT + 6) return <div>{children}</div>;
    const {s, o, sx, sy, blur} = slamMotion(d, 6);
    return <div style={{transform: `scale(${s}) translate(${sx}px, ${sy}px)`, transformOrigin: origin, opacity: o, filter: blur > 0 ? `blur(${blur}px)` : undefined}}>{children}</div>;
  }
  const D = Math.max(1, (kind === 'wipe' ? DUR.wipe : kind === 'pop' ? DUR.pop : DUR.rise) - lead);
  const t = Math.min(1, (f - start) / D);
  if (t >= 1) return <div>{children}</div>;
  if (kind === 'rise') {
    const k = easeOut(t);
    return <div style={{opacity: k, transform: `translateY(${((1 - k) * dist).toFixed(2)}px)`, filter: `blur(${((1 - k) * 5).toFixed(2)}px)`}}>{children}</div>;
  }
  if (kind === 'pop') {
    const k = easeOutPop(t), o = easeOut(Math.min(1, (f - start) / 4));
    return <div style={{opacity: o, transform: `scale(${(0.7 + 0.3 * k).toFixed(4)})`, transformOrigin: origin}}>{children}</div>;
  }
  // wipe：遮罩从左往右扫，前缘留 25% 的渐变当虚化
  const k = easeOut(t), o = easeOut(Math.min(1, (f - start) / 3));
  const mask = `linear-gradient(90deg, #000 ${(k * 125 - 25).toFixed(1)}%, transparent ${(k * 125).toFixed(1)}%)`;
  return <div style={{opacity: o, WebkitMaskImage: mask, maskImage: mask}}>{children}</div>;
};

// ---------- 一镜到底转场（试验，默认关；场景上写 "transition"）----------
// 不改任何场景的起止帧：转场只占新场景开头的 DUR.through / DUR.turn 帧，上一场在这个窗口里被画在新场景的 Sequence 里（帧号接着它自己的 dur 往后数）。
//   zoomThrough  镜头推进上一场画面里的一块（rect：屏幕、文档页、一个框），它铺满后变成下一场：两层同一台镜头推，新场景从框里淡出来
//   shrinkInto   上一场缩进下一场里的某一层（rect 在下一场的坐标里）：镜头从框里拉回整幅，上一场缩着淡掉
//   flip         整个画面像牌一样翻过来，背面是下一场；翻到侧面那一帧底下是压暗的下一场，不空
// 都用 easeInOut；新场景的字和卡等窗口走完再出（EnterHoldCtx）
export type TransitionKind = 'zoomThrough' | 'shrinkInto' | 'flip';
export type Rect = {x: number; y: number; w: number; h: number};
export type TransitionSpec = {kind: TransitionKind; rect: Rect};
export const transitionDur = (kind: TransitionKind) => (kind === 'flip' ? DUR.turn : DUR.through);
type SceneP = {steps: number[]; step: number; dur: number; chapter?: number; title?: string};
export type PrevScene = {sc: {scene: string; from: number; dur: number; steps: number[]; chapter?: number; title?: string}; Comp: React.FC<SceneP>};
// 镜头从整幅推到 r 铺满画面，e 是进度 0–1（0 = 整幅）；S 是让 r 盖满画面的倍数
const push = (r: Rect, e: number): React.CSSProperties => {
  const cx = r.x + r.w / 2, cy = r.y + r.h / 2, S = Math.max(1920 / r.w, 1080 / r.h);
  return {transform: `translate(${((960 - cx) * e).toFixed(2)}px, ${((540 - cy) * e).toFixed(2)}px) scale(${(1 + (S - 1) * e).toFixed(5)})`, transformOrigin: `${cx}px ${cy}px`};
};
// 把整幅画面缩进 r 里（镜头推到底时它正好铺满）
const inside = (r: Rect): React.CSSProperties => {
  const cx = r.x + r.w / 2, cy = r.y + r.h / 2, S = Math.max(1920 / r.w, 1080 / r.h);
  return {transform: `translate(${(cx - 960).toFixed(2)}px, ${(cy - 540).toFixed(2)}px) scale(${(1 / S).toFixed(5)})`, transformOrigin: '960px 540px'};
};
// 上一场在新场景的 Sequence 里再画一遍：帧号 = 新场景的帧 + 上一场的 dur（时间轴连续，两场正好接上）
const PrevView: React.FC<{prev: PrevScene}> = ({prev}) => {
  const step = useStep(prev.sc.steps);
  return <prev.Comp {...prev.sc} step={step} />;
};
export const SceneTransition: React.FC<{t: TransitionSpec; prev: PrevScene; children: React.ReactNode}> = ({t, prev, children}) => {
  const f = useCurrentFrame();
  const T = transitionDur(t.kind);
  const k = Math.min(1, f / T);
  if (f >= T) return <AbsoluteFill>{children}</AbsoluteFill>;
  const e = easeInOut(k);
  const prevView = <Sequence from={-prev.sc.dur} layout="none"><PrevView prev={prev} /></Sequence>;
  let body: React.ReactNode;
  if (t.kind === 'zoomThrough') {
    body = (
      <>
        <AbsoluteFill style={push(t.rect, e)}>{prevView}</AbsoluteFill>
        <AbsoluteFill style={{...push(t.rect, e), opacity: interpolate(k, [0.25, 0.85], [0, 1], {...clamp, easing: easeInOut})}}>
          <AbsoluteFill style={inside(t.rect)}>{children}</AbsoluteFill>
        </AbsoluteFill>
      </>
    );
  } else if (t.kind === 'shrinkInto') {
    body = (
      <>
        <AbsoluteFill style={push(t.rect, 1 - e)}>{children}</AbsoluteFill>
        <AbsoluteFill style={{...push(t.rect, 1 - e), opacity: interpolate(k, [0.55, 1], [1, 0], {...clamp, easing: easeIn})}}>
          <AbsoluteFill style={inside(t.rect)}>{prevView}</AbsoluteFill>
        </AbsoluteFill>
      </>
    );
  } else {
    // 翻面：正面是上一场、背面是下一场，各自绕中轴转（前半程只看得见正面，后半程只看得见背面；不用 preserve-3d + backface，
    // 那一套在场景这种带 blend / opacity 的子树里会被拍平成不转）。牌转到侧面时缩到 0.84 倍、底下垫着压暗的上一场，翻的过程看得出是一张牌、也不空；
    // 下一场从第 0 帧就挂着（前半程透明），开场音效照常响
    const deg = 180 * e;
    const shade = Math.sin((deg / 180) * Math.PI);
    const front = deg < 90;
    const card = (angle: number) => `perspective(2400px) scale(${(1 - 0.16 * shade).toFixed(4)}) rotateY(${angle.toFixed(3)}deg)`;
    const dark = <AbsoluteFill style={{background: '#000', opacity: 0.45 * shade}} />;
    body = (
      <>
        <AbsoluteFill>{prevView}</AbsoluteFill>
        <AbsoluteFill style={{background: '#000', opacity: 0.5 + 0.3 * shade}} />
        <AbsoluteFill style={{transform: card(-deg), transformOrigin: '50% 50%', opacity: front ? 1 : 0}}>{prevView}{dark}</AbsoluteFill>
        <AbsoluteFill style={{transform: card(180 - deg), transformOrigin: '50% 50%', opacity: front ? 0 : 1}}>{children}{dark}</AbsoluteFill>
      </>
    );
  }
  return <EnterHoldCtx.Provider value={T}><AbsoluteFill>{body}</AbsoluteFill></EnterHoldCtx.Provider>;
};
