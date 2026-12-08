// 把一期 photo.json 注册成三个合成：EpNPhoto（剪辑用，只有音效）/ EpNPhotoCheck（烧字幕核对）/ EpNSheet（关键帧拼图）
import React, {useMemo} from 'react';
import {Episode, Timeline} from '../Episode';
import {CustomMap, EpisodeSpec, Item, SceneSpec, Style, buildPhotoEpisode} from './engine';
import {useFonts} from './kit';
import {Sheet, pickThumbs, sheetHeight} from './sheet';
import {ArollLayer, buildArollSegs} from './aroll';
import {FACE_TRACKS} from './faces';

// A-roll cue 的 at → 帧：写要点 id（"1.3"，"end" = 片尾），查 make_timeline.py 写的 timeline.points
export const cueFrame = (tl: Timeline) => (at: string): number => {
  if (at === '0.1') return 0;   // 第一条要点从第 0 帧算（开口前有几帧静音，别让 idle 闪一下）
  if (at === 'end') return tl.total;
  const fr = tl.points?.[at];
  if (fr === undefined) throw new Error(`aroll cue 里的要点 id「${at}」timeline.points 里没有：讲稿卡改过要点就改 cue，再重跑 make_timeline.py`);
  return fr;
};

export type Comp = {id: string; total: number; C: React.FC<CompProps>; width?: number; height?: number};
// 渲染时的覆盖参数（试验效果出样张用，不改 photo.json）：npx remotion render … --props '{"fx": {...}}'，stills.mjs --props <json 文件>
//   style：合进 style；scenes.<id>：合进那一场，其中 items 按下标合进对应元素（{"2": {"behind": true}}）
export type FxOverride = {style?: Partial<Style>; scenes?: Record<string, Partial<Omit<SceneSpec, 'items'>> & {items?: Record<string, Partial<Item>>}>};
export type CompProps = {fx?: FxOverride};
export const applyFx = (spec: EpisodeSpec, fx?: FxOverride): EpisodeSpec => {
  if (!fx) return spec;
  const scenes = spec.scenes.map((s) => {
    const o = fx.scenes?.[s.id];
    if (!o) return s;
    const {items: itemsOverride, ...rest} = o;
    const items = itemsOverride ? (s.items ?? []).map((it, i) => (itemsOverride[String(i)] ? {...it, ...itemsOverride[String(i)]} as Item : it)) : s.items;
    return {...s, ...rest, items} as SceneSpec;
  });
  return {...spec, style: {...(spec.style ?? {}), ...(fx.style ?? {})}, scenes};
};

export const photoComps = (id: string, timeline: Timeline, spec: EpisodeSpec, custom: CustomMap = {}, names: Record<string, string> = {}): Comp[] => {
  const built0 = buildPhotoEpisode(spec, custom);
  // 出镜层跟本期的版式走（aroll 里单独写了 layout 就以它为准）；脸轨按合成 id 从 faces.ts 取
  const ar = spec.aroll && {...spec.aroll, layout: spec.aroll.layout ?? spec.style?.layout, faceKeys: FACE_TRACKS[id]};
  const segs = ar ? buildArollSegs(ar, cueFrame(timeline), timeline.total, timeline.scenes.map((sc) => {
    const s = spec.scenes.find((x) => x.id === sc.scene);
    // sound：这个场景开头自己响（章节卡 / 栏目卡 flip，普通场景 enterSfx 默认 pop）
    return {...sc, side: s?.arollSide, pos: s?.arollPos, size: s?.arollSize, sound: sc.scene === 'chapter' || s?.type === 'chapter' || s?.type === 'series' || s?.enterSfx !== null};
  })) : [];
  const Ep: React.FC<{subtitles?: boolean; grid?: boolean; aroll?: boolean; fx?: FxOverride}> = ({subtitles, grid, aroll, fx}) => {
    useFonts();
    const fxKey = fx ? JSON.stringify(fx) : '';
    const built = useMemo(() => (fx ? buildPhotoEpisode(applyFx(spec, fx), custom) : built0), [fxKey]);   // eslint-disable-line react-hooks/exhaustive-deps
    const overlay = aroll && ar ? <ArollLayer spec={ar} segs={segs} /> : undefined;
    return <Episode timeline={timeline} scenes={built.scenes} theme={built.theme} enter={built.enter} transitions={built.transitions} subtitles={subtitles} grid={grid} overlay={overlay} />;
  };
  const thumbs = pickThumbs(timeline, names);
  const comps: Comp[] = [
    {id: `${id}Photo`, total: timeline.total, C: ({fx}) => <Ep fx={fx} />},
    {id: `${id}PhotoCheck`, total: timeline.total, C: ({fx}) => <Ep subtitles fx={fx} />},
    // 拼图叠审查网格（区域名 + 字幕禁区线），审查时按区域名提修改意见
    {id: `${id}Sheet`, total: 1, width: 1920, height: sheetHeight(thumbs.length), C: ({fx}) => <Sheet thumbs={thumbs} total={timeline.total}><Ep subtitles grid fx={fx} /></Sheet>},
  ];
  // 有 A-roll 时多出两个合成：EpNFull（B-roll + 出镜层，交付用）/ EpNFullCheck（带字幕核对）
  if (spec.aroll) {
    comps.push({id: `${id}Full`, total: timeline.total, C: ({fx}) => <Ep aroll fx={fx} />});
    comps.push({id: `${id}FullCheck`, total: timeline.total, C: ({fx}) => <Ep aroll subtitles fx={fx} />});
    comps.push({id: `${id}FullSheet`, total: 1, width: 1920, height: sheetHeight(thumbs.length), C: ({fx}) => <Sheet thumbs={thumbs} total={timeline.total}><Ep aroll subtitles grid fx={fx} /></Sheet>});
  }
  return comps;
};
