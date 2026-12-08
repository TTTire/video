import React from 'react';
import {AbsoluteFill, Sequence} from 'remotion';
import {Theme, ThemeCtx, useStep} from './ui';
import {Enter, PrevScene, SceneMotion, SceneTransition, TransitionSpec} from './fx';
import {GridOverlay, P} from './photo/kit';
import {DUR} from './photo/motion';

// 时间轴的一个场景：from / dur 是帧；steps 是场景内每条要点开始的帧（相对场景开头）；章节卡带 chapter / title
export type TimelineScene = {scene: string; from: number; dur: number; steps: number[]; chapter?: number; title?: string};
// points：{要点 id: 开始帧}（make_timeline.py 写）；source：estimate 录前估时 | starts 录后按要点起点表
export type Timeline = {fps: number; total: number; scenes: TimelineScene[]; subs: {from: number; dur: number; text: string}[]; points?: Record<string, number>; source?: string};
export type EpisodeProps = {
  timeline: Timeline; scenes: Record<string, React.FC<P>>; theme: Theme;
  enter: Record<string, Enter>;  // 每个场景的入场方式（photo.json 的 style.enter，章节卡固定 flip）
  transitions?: Record<string, TransitionSpec>;   // 试验：写了 "transition" 的场景 → 一镜到底转场（fx.tsx SceneTransition），盖过 enter
  subtitles?: boolean;           // 烧核对字幕（…Check 合成用）
  grid?: boolean;                // 叠审查网格（拼图用）
  overlay?: React.ReactNode;     // 叠在所有场景之上、字幕之下的一层（出镜层用）
};

const SceneWrap: React.FC<{sc: TimelineScene; Comp: React.FC<P>; enter: Enter; transition?: {t: TransitionSpec; prev: PrevScene}}> = ({sc, Comp, enter, transition}) => {
  const step = useStep(sc.steps);
  if (transition) return <SceneTransition t={transition.t} prev={transition.prev}><Comp {...sc} step={step} /></SceneTransition>;
  return <SceneMotion enter={enter}><Comp {...sc} step={step} /></SceneMotion>;
};

export const Episode: React.FC<EpisodeProps> = ({timeline, scenes, theme: C, enter, transitions, subtitles = false, grid = false, overlay}) => (
  <ThemeCtx.Provider value={C}>
    <AbsoluteFill style={{background: C.bg}}>
      {timeline.scenes.map((sc, i) => {
        const next = timeline.scenes[i + 1];
        const prev = timeline.scenes[i - 1];
        // 一镜到底转场（试验）：上一场在新场景的 Sequence 里画，上一场不用多画尾巴
        const tr = prev ? transitions?.[sc.scene] : undefined;
        const nextTr = next ? transitions?.[next.scene] : undefined;
        // 下一场是柔切 / 缩放 / 横推 / 章节卡：这一场多画 DUR.cross 帧垫在下面，两场交叠，不暗场
        const tail = next && !nextTr && (enter[next.scene] ?? 'cut') !== 'cut' ? DUR.cross : 0;
        return <Sequence key={i} from={sc.from} durationInFrames={sc.dur + tail} premountFor={30}><SceneWrap sc={sc} Comp={scenes[sc.scene]} enter={enter[sc.scene] ?? 'cut'} transition={tr ? {t: tr, prev: {sc: prev, Comp: scenes[prev.scene]}} : undefined} /></Sequence>;
      })}
      {overlay}
      {subtitles && timeline.subs.map((s, i) => (
        <Sequence key={'s' + i} from={s.from} durationInFrames={s.dur + 8} layout="none">
          <AbsoluteFill style={{justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 70}}>
            <div style={{fontFamily: C.font, fontWeight: 700, fontSize: 46, color: C.white, background: '#000A', padding: '12px 36px', borderRadius: 14, maxWidth: 1700, textAlign: 'center', lineHeight: 1.35}}>{s.text}</div>
          </AbsoluteFill>
        </Sequence>
      ))}
      {grid && <GridOverlay />}
    </AbsoluteFill>
  </ThemeCtx.Provider>
);
