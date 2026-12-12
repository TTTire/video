// 一次打包、连渲多张单帧（比逐帧跑 npx remotion still 快十倍）。拼图每个场景只抽开头几帧，晚出的字要靠这个看。
// 用法：node scripts/stills.mjs <合成 id> <输出目录> <名字=帧号 …> [--props <json 文件>]
//   node scripts/stills.mjs Ai07FullCheck out/ai07-keys open=313 keyrisk=5457 board2=8598
// 每帧一张 <输出目录>/<名字>-<帧号>.jpg；--props 给合成传输入参数（出样张的覆盖参数 {"fx": {"style": …}}，见 src/photo/register.tsx）
import {bundle} from '@remotion/bundler';
import {renderStill, selectComposition} from '@remotion/renderer';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const argv = process.argv.slice(2);
const pi = argv.indexOf('--props');
const inputProps = pi >= 0 ? JSON.parse(fs.readFileSync(path.resolve(ROOT, argv[pi + 1]), 'utf8')) : {};
if (pi >= 0) argv.splice(pi, 2);
const [compId, outDir, ...specs] = argv;
const frames = specs.map((s) => {
  const [label, frame] = s.includes('=') ? s.split('=') : [s, s];
  return {label, frame: parseInt(frame, 10)};
});
if (!compId || !outDir || !frames.length || frames.some((f) => Number.isNaN(f.frame))) {
  console.error('用法：node scripts/stills.mjs <合成 id> <输出目录> <名字=帧号 …> [--props <json 文件>]');
  process.exit(1);
}

const dir = path.resolve(ROOT, outDir);
fs.mkdirSync(dir, {recursive: true});
const serveUrl = await bundle({entryPoint: path.join(ROOT, 'src/index.ts'), publicDir: path.join(ROOT, 'public')});
// 空闲端口：Remotion 默认只在 3000–3100 里找，Windows 开了 Hyper-V / WSL 时这一段常被系统整段保留
const port = await new Promise((resolve) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); }); });
const composition = await selectComposition({serveUrl, id: compId, port, inputProps});
for (const {label, frame} of frames) {
  const output = path.join(dir, `${label}-${frame}.jpg`);
  await renderStill({composition, serveUrl, output, frame, imageFormat: 'jpeg', jpegQuality: 88, port, inputProps});
  console.log(`  ${label} @${frame} → ${path.relative(ROOT, output)}`);
}
