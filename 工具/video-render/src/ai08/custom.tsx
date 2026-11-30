// 第 08 期的特殊画面。photo.json 里用 {"type":"custom","name":"xxx"} 引用（全屏覆盖层，盖在照片上、字的下面）。
// 本期没有自画图表：对比、流程、因果都用引擎自带的卡片和翻牌。
//   doc    11 fivesec（D01 → 翻到 D02）、17 verdict（D03 → D04 → D05 → D06）：文档页，组件是 src/photo/docpage.tsx 的 DocPage，
//          配置写在场景的 doc 里；两场都是一开场就滑入，不用另包一层淡入。
//          beats 的 delay 现在按讲稿卡字数估（200 字/分），录完对着粗剪的逐字时间改。
import {CustomMap} from '../photo/engine';
import {DocPage} from '../photo/docpage';

export const CUSTOMAI08: CustomMap = {doc: DocPage};
