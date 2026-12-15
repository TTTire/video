// 出镜层脸轨：scripts/aroll_face.py 按 src/*/aroll-face.json 生成，别手改
import type {FaceKey} from './aroll';
import ai07 from '../ai07/aroll-face.json';
import ep12 from '../ep12/aroll-face.json';
import ep13 from '../ep13/aroll-face.json';
import ep14 from '../ep14/aroll-face.json';
import ep15 from '../ep15/aroll-face.json';

export const FACE_TRACKS: Record<string, FaceKey[]> = {
  Ai07: ai07.keys as FaceKey[],
  Ep12: ep12.keys as FaceKey[],
  Ep13: ep13.keys as FaceKey[],
  Ep14: ep14.keys as FaceKey[],
  Ep15: ep15.keys as FaceKey[],
};
