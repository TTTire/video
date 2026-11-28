// 动效验证台：一段约 53 秒的合成片，把引擎里会动的东西各演一遍——收字、淡入、卡片入场、盖章、砸入、擦出、划线、文档页、
// 章节卡、柔切 / 缩放 / 横推 / 硬切四种转场、长短场景的推拉速度。改引擎动效前后各渲一遍对比：
//   npx remotion render src/index.ts MotionLab out/<名字>.mp4
// 底图借 public/ai07/photos/（AI07 入库的 S01–S08），文档页借 public/motionlab/docs/（ep11 的 D01、D02）。
import React from 'react';
import {Episode, Timeline} from '../Episode';
import type {Enter} from '../fx';
import {buildPhotoEpisode, CustomMap, EpisodeSpec, SceneSpec} from '../photo/engine';
import {DocPage} from '../photo/docpage';
import {useFonts} from '../photo/kit';

const spec: EpisodeSpec = {
  ep: 'motionlab', badge: '', photos: 'ai07/photos', chapterPhoto: 'S01',
  style: {
    layout: 'right', tint: '#101C2E', tintOpacity: 0.28, enter: 'cut', letterbox: false, grain: false,
    theme: {gold: '#D8B36A', coral: '#E05A4E', teal: '#4FB3A8', bg: '#070B12', dim: '#B8C2D0'},
  },
  scenes: [
    {id: 'exit', photo: 'S02', items: [
      {type: 't', text: '收字', at: 0},
      {type: 'h', text: '第一条，下一条要点收走', at: 0, until: 1},
      {type: 'h', text: '第二条，接在同一位置', at: 1, until: 2},
      {type: 'h', text: '第三条', at: 2},
    ]},
    {id: 'card', photo: 'S03', move: 'out', card: 'tab', cardLabel: '卡片入场', items: [
      {type: 'h', text: '从侧面飞入，轻回弹', at: 0},
      {type: 't', text: '第二行晚一条要点出', at: 1},
    ]},
    {id: 'stamp', photo: 'S04', items: [
      {type: 't', text: '盖章 · 砸入（听声音）', at: 0},
      {type: 'stamp', text: '已确认', at: 0, delay: 25},
      {type: 'slam', text: '30%', at: 1},
    ]},
    {id: 'reveal', photo: 'S05', move: 'still', items: [
      {type: 't', text: '擦出 · 划线', at: 0},
      {type: 'h', text: '揭晓：从左擦出', textfx: 'reveal', at: 0, delay: 10},
      {type: 'h', text: '旧判断，被划掉', at: 1, strikeAt: 2},
    ]},
    {id: 'doc', photo: 'S03', move: 'still', grad: 'none', arollSide: 'right', enterSfx: null,
      boxes: {left: {x: 90, y: 170, w: 860, align: 'left'}},
      doc: {
        pages: [{src: 'motionlab/docs/D01.png', w: 2808, h: 946}, {src: 'motionlab/docs/D02.png', w: 2808, h: 2178}],
        beats: [
          {at: 0, delay: 0, page: 0},
          {at: 0, delay: 50, page: 0, focus: [0.03, 0.25, 0.49, 0.12], hl: [[0.0424, 0.2843, 0.4562, 0.0856]]},
          {at: 0, delay: 120, page: 1, focus: [0.039, 0.4408, 0.4238, 0.0927], hl: [[0.041, 0.4725, 0.3554, 0.0294], [0.0417, 0.5041, 0.4195, 0.0294]]},
        ],
      },
      items: [
        {type: 'custom', name: 'doc'},
        {type: 'h', text: '文档页', box: 'left', delay: 10},
        {type: 't', text: '高亮 · 聚焦 · 翻页', box: 'left', delay: 30},
      ]} as SceneSpec,
    {id: 'tblur', photo: 'S06', items: [{type: 'h', text: '柔切', at: 0}]},
    {id: 'tzoom', photo: 'S07', move: 'out', items: [{type: 'h', text: '缩放', at: 0}]},
    {id: 'tslide', photo: 'S08', items: [{type: 'h', text: '横推', at: 0}]},
    {id: 'tcut', photo: 'S01', items: [{type: 'h', text: '硬切', at: 0}]},
    {id: 'short', photo: 'S02', items: [{type: 't', text: '短场景 3 秒', at: 0}]},
    {id: 'long', photo: 'S04', items: [{type: 't', text: '长场景 9 秒：推拉幅度和上一场一样', at: 0}]},
  ],
};

// 场景顺序、时长（帧）、每条要点在场景内的起点（帧）
const PLAN: [string, number, number[], Enter, {chapter?: number; title?: string}?][] = [
  ['exit', 180, [0, 60, 120], 'cut'],
  ['card', 150, [0, 75], 'cut'],
  ['stamp', 165, [0, 80], 'cut'],
  ['reveal', 150, [0, 50, 100], 'cut'],
  ['doc', 210, [0], 'cut'],
  ['chapter', 90, [0], 'flip', {chapter: 1, title: '章节卡'}],
  ['tblur', 75, [0], 'blur'],
  ['tzoom', 75, [0], 'zoom'],
  ['tslide', 75, [0], 'slideL'],
  ['tcut', 75, [0], 'cut'],
  ['short', 90, [0], 'cut'],
  ['long', 270, [0], 'cut'],
];
const scenes: Timeline['scenes'] = [];
let from = 0;
PLAN.forEach(([scene, dur, steps, , extra]) => { scenes.push({scene, from, dur, steps, ...(extra ?? {})}); from += dur; });
export const MOTION_TL: Timeline = {fps: 30, total: from, scenes, subs: []};
const ENTER = Object.fromEntries(PLAN.map(([scene, , , enter]) => [scene, enter])) as Record<string, Enter>;

const CUSTOM: CustomMap = {doc: DocPage};
const built = buildPhotoEpisode(spec, CUSTOM);

export const MotionLab: React.FC = () => {
  useFonts();
  return <Episode timeline={MOTION_TL} scenes={built.scenes} theme={built.theme} enter={ENTER} />;
};
