// 文档页（文件高亮风格）：网格黑底 + 原文页滑入 + 荧光黄高亮 + 镜头跟读 + 透视翻页。
// 设计和字段见 工具/video-broll-maker/references/document-highlight.md「DocPage」。
// 新期在自己的 custom.tsx 里注册成 doc，场景里写 "doc": {...} + {"type": "custom", "name": "doc"}。
// 不改 engine.tsx，是本期 custom.tsx 里注册的组件。
//
// 版式：原文页是这一场的主角，窗口 DOC_WIN 占满字幕线以上、抖音图标列以左（x 90–1620、y 60–820）。
// 文档页出来以后这一场不叠别的字；英文原文的中文短译写在那一拍的 gloss，贴在高亮句下面。这一场写 "arollSide": "right"（小圆在右上，x ≥ 1640）。
// 镜头：有高亮的一拍自动对准这一拍的高亮——整句框进窗口，高亮框推到约 READ 像素高，整句放不下就按宽放满；不用写 focus。
// check_ep.py 照同一套算法查高亮框在画面上的高、有没有被窗口裁掉：改这里的常数和 viewOf，同步改 check_ep.py 的 DOC_ 常数和 doc_views。
import React from 'react';
import {AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame} from 'remotion';
import {Sfx} from '../fx';
import {FONTS, P, at} from './kit';
import {DUR, clamp, easeIn, easeInOut, easeOut} from './motion';
import type {SceneSpec} from './engine';
// 背景网格：工具/论文背景.png（用户 2026-11-15 给的）从 (29, 29) 切 600×600，正好 10×10 格，平铺无缝：每 60 px 一条 2 px 灰线
import gridBg from '../../assets/docpage/grid.png';

type Box = [number, number, number, number];   // 页面截图上的归一化框 [x, y, w, h]
// at / delay：场景内第几条要点开始后第几帧；page：pages 下标（和上一拍不同 = 翻页）；
// hl：高亮框，一行一个框（同一页累积，最新一拍的亮、之前的变淡；clear 清掉之前的）；
// focus：不写 = 有高亮就对准这一拍的高亮、没高亮沿用同一页上一拍的；写框 = 对准这一块（要把这一拍的高亮整个框进去）；null = 回整页；
// gloss：中文短译（英文原文才写），这一拍的高亮擦完、镜头停稳后出在高亮句下面，下一拍开始时收
export type DocBeat = {at?: number; delay?: number; page: number; hl?: Box[]; clear?: boolean; focus?: Box | null; gloss?: string};
export type DocSpec = {pages: {src: string; w: number; h: number}[]; beats: DocBeat[]; enter?: 'slide' | 'none'};

export const DOC_WIN = {x: 90, y: 60, w: 1530, h: 760};
const READ = 80;                         // 镜头把高亮框推到约这么高（px）：中文字高约 62（ep12 实测）
const MAX_SCALE = 1.5;                   // 页面最多放大到截图原像素的 1.5 倍，再大字会糊
const FIT = 0.96;                        // 整页放进窗口，四周留 2%
const FOCUS_W = 0.92, FOCUS_H = 0.55;    // 对准的那一块最多占窗口宽 92%、高 55%
const GLOSS = {size: 50, padX: 26, padY: 12, bar: 6, gap: 20, edge: 16};   // 短译：字号、内边距、左边那道黄、离高亮句、离窗口边
const MOVE = DUR.move;    // 镜头平移 / 缩放（帧）
const FLIP = DUR.flip;    // 翻页：前一半旧页转到侧面（越转越快），后一半新页从侧面转回来（越转越慢），带透视
const SLIDE = DUR.move;   // 第一拍从下往上滑入
const WIPE = DUR.wipe;    // 高亮从左往右擦出
const HL = '#F2F10A';     // 高亮色固定荧光黄（用户 2026-11-15 定，不跟本期 gold）；multiply 叠在白纸上，黑字照样黑

type View = {scale: number; cx: number; cy: number};   // 页面像素 → 画布的缩放；窗口中心对准页面上哪一点（归一化）
const union = (bs: Box[]): Box => bs.reduce((u, x) => {
  const x0 = Math.min(u[0], x[0]), y0 = Math.min(u[1], x[1]);
  return [x0, y0, Math.max(u[0] + u[2], x[0] + x[2]) - x0, Math.max(u[1] + u[3], x[1] + x[3]) - y0];
});
// 页面比窗口大的那一维，中心夹在页内（窗口里不露出页外的网格）；页面比窗口小就居中
const keepIn = (c: number, size: number, win: number) => (size <= win ? 0.5 : Math.min(Math.max(c, win / size / 2), 1 - win / size / 2));
const CJK = /[\u2e80-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef\u3000-\u303f“”‘’]/;

export const DocPage: React.FC<P & {spec: SceneSpec}> = (p) => {
  const f = useCurrentFrame();
  const doc = (p.spec as SceneSpec & {doc?: DocSpec}).doc;
  if (!doc || !doc.beats.length) return null;
  const beats = doc.beats.map((b) => ({...b, t: at(p, b.at ?? 0) + (b.delay ?? 0)}));
  const t0 = beats[0].t;
  if (f < t0) return null;

  let cur = 0;
  beats.forEach((b, i) => { if (f >= b.t) cur = i; });
  // 每一拍对准哪一块（null = 整页），和按多高的行去推（这一拍高亮框的行高，归一化；对准的不是高亮就不按行推）
  const focusOf: (Box | null)[] = [];
  const lineOf: (number | null)[] = [];
  beats.forEach((b, i) => {
    const prevSame = i > 0 && beats[i - 1].page === b.page;
    const hl = b.hl ?? [];
    focusOf.push(b.focus !== undefined ? b.focus : hl.length ? union(hl) : prevSame ? focusOf[i - 1] : null);
    lineOf.push(hl.length ? Math.max(...hl.map((h) => h[3])) : b.focus === undefined && prevSame ? lineOf[i - 1] : null);
  });
  const viewOf = (i: number): View => {
    const pg = doc.pages[beats[i].page];
    const fit = Math.min(DOC_WIN.w / pg.w, DOC_WIN.h / pg.h) * FIT;
    const b = focusOf[i];
    if (!b) return {scale: fit, cx: 0.5, cy: 0.5};
    let s = Math.min(MAX_SCALE, (DOC_WIN.w * FOCUS_W) / (b[2] * pg.w), (DOC_WIN.h * FOCUS_H) / (b[3] * pg.h));
    const line = lineOf[i];
    if (line) s = Math.min(s, READ / (line * pg.h));
    s = Math.max(s, fit);
    return {scale: s, cx: keepIn(b[0] + b[2] / 2, pg.w * s, DOC_WIN.w), cy: keepIn(b[1] + b[3] / 2, pg.h * s, DOC_WIN.h)};
  };

  const b = beats[cur];
  const flipping = cur > 0 && beats[cur - 1].page !== b.page && f < b.t + FLIP;
  const firstHalf = flipping && f < b.t + FLIP / 2;
  const shown = firstHalf ? cur - 1 : cur;   // 画哪一拍的页（翻页前一半还是旧页）
  const page = doc.pages[beats[shown].page];
  let view = viewOf(shown);
  let flipDeg = 0;
  if (flipping) {
    const k = (f - b.t) / (FLIP / 2);
    flipDeg = firstHalf ? 90 * easeIn(k) : -90 * (1 - easeOut(k - 1));
  } else if (cur > 0 && beats[cur - 1].page === b.page) {
    const v0 = viewOf(cur - 1);
    const k = easeInOut(interpolate(f, [b.t, b.t + MOVE], [0, 1], clamp));
    const s = v0.scale + (view.scale - v0.scale) * k;
    view = {scale: s, cx: keepIn(v0.cx + (view.cx - v0.cx) * k, page.w * s, DOC_WIN.w), cy: keepIn(v0.cy + (view.cy - v0.cy) * k, page.h * s, DOC_WIN.h)};
  }
  const W = page.w * view.scale, H = page.h * view.scale;
  const left = DOC_WIN.w / 2 - view.cx * W, top = DOC_WIN.h / 2 - view.cy * H;
  const slide = doc.enter === 'none' ? 1 : interpolate(f, [t0, t0 + SLIDE], [0, 1], {...clamp, easing: easeOut});

  // 每一拍这一页真正开始的帧：翻页那一拍要等翻完；enter none 的第一拍是接着上一场，当作早已开始
  const startOf = (i: number) => (i === 0 && doc.enter === 'none' ? beats[0].t - MOVE : beats[i].t + (i > 0 && beats[i - 1].page !== beats[i].page ? FLIP : 0));
  // 这一页上已经出过的高亮：换页或 clear 从头算
  let hls: {box: Box; t: number; fresh: boolean}[] = [];
  for (let i = 0; i <= shown; i++) {
    const bb = beats[i];
    if (i > 0 && beats[i - 1].page !== bb.page) hls = [];
    if (bb.clear) hls = [];
    (bb.hl ?? []).forEach((box) => hls.push({box, t: startOf(i), fresh: i === shown}));
  }
  // 对准了哪一块时，页上只留最新高亮（没有就留对准的那块）亮着，其余压暗；压暗只盖页面，不盖窗口里页外的网格
  const foc = flipping ? null : focusOf[shown];
  const fresh = hls.filter((h) => h.fresh).map((h) => h.box);
  const hole: Box | null = !foc ? null : fresh.length ? union(fresh) : foc;
  const wasFocused = shown > 0 && beats[shown - 1].page === beats[shown].page && focusOf[shown - 1] !== null;
  const dimK = wasFocused ? 1 : interpolate(f, [startOf(shown), startOf(shown) + MOVE], [0, 1], clamp);

  // 短译：高亮擦完、镜头停稳再出，下一拍开始时收；贴在这一拍的高亮下面（下面放不下就放上面），翻页那一下不画
  const glossOpacity = (i: number) => {
    const tg = Math.max(startOf(i) + WIPE, beats[i].t + MOVE);
    const fadeIn = interpolate(f, [tg, tg + DUR.fade], [0, 1], {...clamp, easing: easeOut});
    const fadeOut = i + 1 < beats.length ? interpolate(f, [beats[i + 1].t, beats[i + 1].t + DUR.exit], [1, 0], {...clamp, easing: easeIn}) : 1;
    return fadeIn * fadeOut;
  };
  const glossOf = (i: number) => {
    const g = beats[i].gloss, o = glossOpacity(i);
    if (!g || o <= 0) return null;
    const hl = beats[i].hl ?? [];
    const anchor: Box = hl.length ? union(hl) : focusOf[i] ?? [0, 0, 1, 1];
    // 估算宽：和 check_ep.py 的思源黑度量一样（汉字和全角标点 1 em，空格 0.25，其他 0.56）
    const em = [...g].reduce((s, ch) => s + (CJK.test(ch) ? 1 : ch === ' ' ? 0.25 : 0.56), 0);
    const w = em * GLOSS.size + GLOSS.padX * 2 + GLOSS.bar, h = GLOSS.size * 1.3 + GLOSS.padY * 2;
    const below = top + (anchor[1] + anchor[3]) * H + GLOSS.gap;
    const y = below + h <= DOC_WIN.h - GLOSS.edge ? below : top + anchor[1] * H - GLOSS.gap - h;
    const x = Math.min(Math.max(left + anchor[0] * W, GLOSS.edge), DOC_WIN.w - GLOSS.edge - w);
    return (
      <div key={'g' + i} style={{position: 'absolute', left: x, top: y + (1 - o) * 10, opacity: o, whiteSpace: 'nowrap',
        fontFamily: FONTS.sans, fontWeight: 700, fontSize: GLOSS.size, lineHeight: 1.3, color: '#FFFFFF',
        padding: `${GLOSS.padY}px ${GLOSS.padX}px`, background: 'rgba(12,12,12,0.9)', borderLeft: `${GLOSS.bar}px solid ${HL}`, borderRadius: 12, boxShadow: '0 14px 36px #000A'}}>
        {g}
      </div>
    );
  };
  const glossBeats = flipping ? [] : [cur - 1, cur].filter((i) => i >= 0 && beats[i].page === beats[cur].page);

  return (
    <AbsoluteFill style={{backgroundColor: '#000', backgroundImage: `url(${gridBg})`, backgroundRepeat: 'repeat', backgroundSize: '600px 600px'}}>
      {doc.enter !== 'none' && <Sfx at={t0} name="whoosh" vol={0.3} />}
      {beats.map((bb, i) => (i > 0 && beats[i - 1].page !== bb.page && f >= bb.t ? <Sfx key={i} at={bb.t} name="flip" vol={0.4} /> : null))}
      <div style={{position: 'absolute', left: DOC_WIN.x, top: DOC_WIN.y, width: DOC_WIN.w, height: DOC_WIN.h, overflow: 'hidden',
        opacity: slide, transform: `translateY(${(1 - slide) * 260}px)`}}>
        {/* 翻页的透视距离跟着页宽走：推近以后页比窗口宽好几倍，固定距离时转到侧面那一半会翻到镜头后面 */}
        <div style={{position: 'absolute', left, top, width: W, height: H, background: '#FFFFFF', overflow: 'hidden', boxShadow: '0 30px 80px #000C, 0 0 0 1px #FFFFFF22',
          transform: `perspective(${Math.max(W, DOC_WIN.w) * 2.6}px) rotateY(${flipDeg}deg)`, transformOrigin: `${DOC_WIN.w / 2 - left}px 50%`}}>
          <Img src={staticFile(page.src)} style={{width: '100%', height: '100%', display: 'block'}} />
          {hls.map((h, i) => (
            <div key={i} style={{position: 'absolute', left: h.box[0] * W, top: h.box[1] * H, height: h.box[3] * H, borderRadius: 3,
              width: h.box[2] * W * interpolate(f, [h.t, h.t + WIPE], [0, 1], {...clamp, easing: easeOut}),
              background: HL, opacity: h.fresh ? 1 : 0.45, mixBlendMode: 'multiply'}} />
          ))}
          {hole && <div style={{position: 'absolute', left: hole[0] * W - 8, top: hole[1] * H - 8, width: hole[2] * W + 16, height: hole[3] * H + 16, borderRadius: 8,
            boxShadow: `0 0 0 ${Math.round(4 * Math.max(W, H))}px rgba(0,0,0,${(0.62 * dimK).toFixed(3)})`}} />}
        </div>
        {glossBeats.map(glossOf)}
      </div>
    </AbsoluteFill>
  );
};
