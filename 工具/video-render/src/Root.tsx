import React from 'react';
import {Composition} from 'remotion';
import {Timeline} from './Episode';
import {photoComps} from './photo/register';
import {Lab} from './stylelab/Lab';
import {EngineLab} from './stylelab/EngineLab';
import {CardsLab, CARDS_CASES} from './stylelab/CardsLab';
import {MotionLab, MOTION_TL} from './stylelab/MotionLab';
import {CustomMap, EpisodeSpec} from './photo/engine';
import ai07 from './ai07/timeline.json';
import ep12 from './ep12/timeline.json';
import ai08 from './ai08/timeline.json';
// ---- 通用照片引擎的期数（由 scripts/new_episode.py 追加，别删这几行标记） ----
import ai07photo from './ai07/photo.json';
import ai07names from './ai07/scene-names.json';
import {CUSTOMAI07} from './ai07/custom';
import ep12photo from './ep12/photo.json';
import ep12names from './ep12/scene-names.json';
import {CUSTOMEP12} from './ep12/custom';
import ai08photo from './ai08/photo.json';
import ai08names from './ai08/scene-names.json';
import {CUSTOMAI08} from './ai08/custom';
// ---- /imports ----

const comps: {id: string; total: number; C: React.FC; width?: number; height?: number}[] = [];

// 每期 src/<期号>/photo.json → <期号>Photo / PhotoCheck / Sheet；有出镜层再加 Full / FullCheck / FullSheet
const photoEps: {id: string; tl: Timeline; spec: EpisodeSpec; custom?: CustomMap; names?: Record<string, string>}[] = [
  // ---- episodes ----
  {id: 'Ai07', tl: ai07, spec: ai07photo as EpisodeSpec, custom: CUSTOMAI07, names: ai07names},
  {id: 'Ep12', tl: ep12, spec: ep12photo as EpisodeSpec, custom: CUSTOMEP12, names: ep12names},
  {id: 'Ai08', tl: ai08, spec: ai08photo as EpisodeSpec, custom: CUSTOMAI08, names: ai08names},
  // ---- /episodes ----
];
photoEps.forEach((e) => comps.push(...photoComps(e.id, e.tl, e.spec, e.custom, e.names)));

// 验证台（不接进任何一期）。样式草图 / 引擎字段 / 卡片和数值动效：python scripts/lab.py <帧号 | cards>
comps.push({id: 'StyleLab', total: 10, C: () => <Lab />});
comps.push({id: 'EngineLab', total: 5, C: () => <EngineLab />});
comps.push({id: 'CardsLab', total: CARDS_CASES, C: () => <CardsLab />});
// 动效验证台（改引擎动效前后各渲一遍对比）：npx remotion render src/index.ts MotionLab out/<名字>.mp4
comps.push({id: 'MotionLab', total: MOTION_TL.total, C: () => <MotionLab />});

export const Root: React.FC = () => (
  <>
    {comps.map((e) => (
      <Composition key={e.id} id={e.id} component={e.C} durationInFrames={e.total} fps={30} width={e.width ?? 1920} height={e.height ?? 1080} />
    ))}
  </>
);
