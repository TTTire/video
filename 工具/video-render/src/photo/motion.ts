// 动效的共用时长（帧，30fps）和缓动曲线：同类动作用同一个数，改一处全片同步。
// 依据迪士尼 12 原则的视频版检查（工具/video-broll-maker/references/motion.md）：进场 ease-out（先快后稳），出场和撞击 ease-in（越来越快），
// 画面内的移动 ease-in-out；不用匀速运动——照片缓推是唯一例外，它的头尾都被剪掉，匀速才不会每个镜头里加减速一次。
export const DUR = {
  fade: 10,    // 字、卡渐显
  exit: 8,     // 收字、收卡：在 until 那一刻之前淡完，下一条字到点时位置已经空了
  cross: 8,    // 换场景交叠（柔切 / 缩放 / 横推）：上一场在下面多画这几帧，不暗场
  wipe: 14,    // 擦出、划线、高亮
  flip: 16,    // 翻牌、翻页
  move: 24,    // 画面里的移动：换图、分屏、换位、连线、聚焦、出镜切换、里程表
  slow: 40,    // 数字滚动、液面
} as const;

export const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);
export const easeIn = (t: number) => t * t * t;
export const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
export const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
