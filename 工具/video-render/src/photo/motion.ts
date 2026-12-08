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
  // ---- 试验（2026-12，默认关；见 photo-json.md「试验效果」）----
  slam: 7,     // 砸入：越落越快，第 7 帧撞上（numfx 的 Slam 和按角色入场的「砸入」共用）
  rise: 12,    // 上浮：小标题、说明字往上浮一点、清掉模糊、同时淡入
  pop: 12,     // 弹出：小物件、名牌，一丁点过冲（easeOutPop）
  through: 18, // 一镜到底转场（推进 / 缩进）：交接窗口，上一场在下面多画这几帧
  turn: 26,    // 翻面转场：整个画面像牌一样翻过来（easeInOut 把转动挤在中间，短了看不出是在翻）
} as const;

export const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);
export const easeIn = (t: number) => t * t * t;
export const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
// 弹出专用：先快后稳，终点前过冲约 1.5%（easeOutBack 把常数从 1.70 压到 0.9）；只给「弹出」用，别的入场不回弹
export const easeOutPop = (t: number) => { const c1 = 0.9, c3 = c1 + 1, u = t - 1; return 1 + c3 * u * u * u + c1 * u * u; };
export const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
