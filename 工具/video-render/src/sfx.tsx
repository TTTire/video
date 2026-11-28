import React from 'react';
import {Html5Audio, Sequence, interpolate, random, staticFile, useVideoConfig} from 'remotion';

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

import manifest from './sfx-manifest.json';

// 音效类型：用 工具/音效库 导入的（scripts/import_sfx.py → sfx-manifest.json），同类多个版本按时间点轮流
export type SfxName = 'whoosh' | 'pop' | 'impact' | 'swipe' | 'tick' | 'ding' | 'riser' | 'flip' | 'cash' | 'error' | 'typing' | 'notify' | 'boom' | 'shutter' | 'ambience'
  | 'stamp' | 'page' | 'click' | 'drop' | 'bell' | 'crowd' | 'machine';
// 音效库里还没有的新类型，先借用相近的旧类型（见 工具/音效库/补充音效清单.md）
const BORROW: Partial<Record<SfxName, SfxName>> = {stamp: 'impact', page: 'flip', click: 'tick', drop: 'impact', bell: 'ding', crowd: 'ambience', machine: 'ambience'};
type SfxEntry = {file: string; dur: number; from: string; variant: string | null};
const LIBRARY: Record<string, SfxEntry[]> = manifest;
export const Sfx: React.FC<{at: number; name: SfxName; variant?: string; vol?: number; dur?: number; endAt?: number; fade?: number}> = ({at, name, variant, vol = 0.35, dur, endAt, fade = 0}) => {
  // at：开始帧；dur：最多播几秒（用于截断连续音，如计数声）；endAt：让声音在这一帧结束（用于 riser 对齐揭晓点）；fade：首尾淡入淡出秒数
  // variant：同类里指定用哪个（按导入时文件名里的词，如 ambience 的 '奶茶店'）；找不到就在同类里随机
  const {fps} = useVideoConfig();
  if (!LIBRARY[name]?.length && BORROW[name]) name = BORROW[name]!;
  let list = LIBRARY[name] ?? [];
  if (variant) { const hit = list.filter((x) => x.variant && (x.variant.includes(variant) || variant.includes(x.variant))); if (hit.length) list = hit; }
  const pick = list.length ? list[Math.floor(random(`${name}-${Math.round(at)}`) * list.length)] : null;
  if (!pick) return null;
  const len = Math.round((dur ?? pick.dur) * fps);
  const start = Math.round(endAt !== undefined ? endAt - Math.round(pick.dur * fps) : at);
  // 场景开头之前就该开始的部分（比如 riser 前半段）直接裁掉，保证结尾对准揭晓点
  const skip = Math.max(0, -start);
  const fd = Math.round(fade * fps);
  return (
    <Sequence from={Math.max(0, start)} durationInFrames={Math.max(1, len - skip)} layout="none">
      <Html5Audio src={staticFile(`sfx/${pick.file}`)} trimBefore={skip || undefined} volume={(f) => (fd ? vol * interpolate(f, [0, fd, len - fd, len], [0, 1, 1, 0], clamp) : vol)} />
    </Sequence>
  );
};

