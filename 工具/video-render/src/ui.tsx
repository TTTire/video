import React from 'react';
import {useCurrentFrame} from 'remotion';

// 默认配色；照片引擎用 photo/kit.tsx 的 PHOTO_THEME，每期 photo.json 的 style.theme 再覆盖
export const C = {
  bg: '#0B1020', bg2: '#141B33', gold: '#E8C27A', white: '#F5F3EE', dim: '#8A93B2',
  coral: '#FF6B6B', teal: '#5ED3C5', font: '"NotoSansSC","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif',
};
export type Theme = typeof C;
export const ThemeCtx = React.createContext<Theme>(C);
export const useC = () => React.useContext(ThemeCtx);

// 当前已经开始的第几条要点（场景内）
export const useStep = (steps: number[]) => {
  const f = useCurrentFrame();
  let n = 0;
  steps.forEach((s) => { if (f >= s) n++; });
  return n - 1;
};
