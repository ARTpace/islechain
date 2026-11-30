#!/usr/bin/env node
/* 侧车副本自检：装配后确认「源 static ↔ sidecar-server/app/static」逐文件一致。
 *
 *   node desktop/scripts/check-sidecar-sync.mjs
 *
 * 做两件事：
 *   1. 跑 asset-versions 的 --check：资源版本过期（页面 ?v= 与登记表不同步）直接失败，
 *      避免把旧版本号打进安装包。
 *   2. 比对 HTML/CSS/JS 三类静态资源在源工作区与装配副本里的 sha256，任何一处不一致
 *      即失败并列出文件；同时检查页面引用的未跟踪样式（如 app/skill-library.css）是否进包。
 *
 * 退出码：0 一致；1 不一致 / 版本过期。纯 Node 标准库。
 */
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join, resolve, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { syncAssets } from '../../scripts/asset-versions.mjs';

const here = resolve(fileURLToPath(new URL('.', import.meta.url)), '..');
const project = resolve(here, '..');
const copyStatic = join(here, 'src-tauri', 'sidecar-server', 'app', 'static');
const srcStatic = join(project, 'static');

const stale = syncAssets({ root: project, check: true });
if (stale.length) {
  console.error(`资源版本过期（${stale.length} 个文件待同步），请先运行: node scripts/asset-versions.mjs`);
  for (const f of stale.slice(0, 10)) console.error('  - ' + relative(project, f));
  process.exit(1);
}

const EXT = new Set(['.html', '.css', '.js']);
const skipName = (name) =>
  name.includes('sync-conflict') ||
  /\.pre-/.test(name) ||
  /\.(bak|backup)$/i.test(name) ||
  /\.min\.js$/i.test(name);
const skipDir = new Set(['vendor', 'uploads', 'assets', 'images', 'node_modules', 'dist']);

function collect(base) {
  const out = new Map();
  const walk = (dir) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      if (e.isDirectory()) {
        if (!skipDir.has(e.name)) walk(join(dir, e.name));
        continue;
      }
      if (!EXT.has(e.name.slice(e.name.lastIndexOf('.'))) || skipName(e.name)) continue;
      const p = join(dir, e.name);
      out.set(relative(base, p).replace(/\\/g, '/'),
        createHash('sha256').update(readFileSync(p)).digest('hex').slice(0, 16));
    }
  };
  if (existsSync(base)) walk(base);
  return out;
}

if (!existsSync(copyStatic)) {
  console.error(`装配副本不存在: ${copyStatic}\n请先运行: node desktop/scripts/build-sidecar.mjs`);
  process.exit(1);
}

const src = collect(srcStatic);
const dst = collect(copyStatic);
const missing = [];
const different = [];
for (const [rel, hash] of src) {
  if (!dst.has(rel)) missing.push(rel);
  else if (dst.get(rel) !== hash) different.push(rel);
}
const extra = [...dst.keys()].filter((k) => !src.has(k));

if (missing.length || different.length || extra.length) {
  console.error('侧车副本与源不一致：');
  for (const m of missing) console.error('  缺失 ' + m);
  for (const d of different) console.error('  内容不同 ' + d);
  for (const e of extra) console.error('  副本多出 ' + e);
  process.exit(1);
}

console.log(`侧车副本自检通过：${src.size} 个 html/css/js 与源逐文件一致（版本号已同步）`);
