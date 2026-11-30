#!/usr/bin/env node
/* UI Kit 门禁：把原先靠临时脚本人工过一遍的四项检查固化下来。
 *
 *   node scripts/check-ui-kit.mjs [--verbose] [--root <dir>] [--whitelist <file>]
 *
 * 检查项：
 *   1. 原生弹窗：扫描页面里的 alert(/window.alert(/confirm(/window.confirm(/
 *      prompt(/window.prompt( 调用形态；alert/confirm 一律不允许，prompt 必须命中
 *      ui-kit-whitelist.json 的 dialog 白名单（file + snippet + reason，行号仅作提示）。
 *      排除 UIKit./kit./Studio. 等对象前缀，排除字符串字面量与注释内的出现。
 *   2. emoji 白名单：页面里的 \p{Extended_Pictographic} 字符及补充状态符号
 *      （✓ ✔ ○）必须逐条命中 emoji 白名单（file + char + reason）。
 *   3. 引用一致性：css/js 的 ?v= 必须等于文件 sha256 前 16 位，且在
 *      static/asset-versions.json 登记且值一致；登记表条数与基线比对并报出变动。
 *      HTML/图片等旧日期戳版本号只做提示，不做哈希比对。
 *   4. 共享层哈希：五个共享文件的 sha256 前 16 位必须等于白名单基线值。
 *
 * 退出码：存在 FAIL 时非 0；WARN（含 stale 白名单、并行改动期间的哈希漂移）不打红。
 * 纯 Node 标准库，不引依赖、不联网。
 *
 * 扫描范围（检查 1/2）：HTML 页面（static、static/app、static/setting）+
 * 脚本（static/modules/*.js、static/js/*.js、static/*.js）。检查 3 的 ?v= 引用
 * 只来自 HTML。排除 static/vendor/**、dist/、node_modules/、*.pre-*.html|js、
 * *sync-conflict*、static/app/ui-kit-preview.html（原型页豁免）。
 * 仍未覆盖：desktop/（打包侧车副本）与构建产物目录（详见白名单 header.uncoveredScope）。
 *
 * 环境变量：
 *   ISLECHAIN_ROOT   覆盖仓库根目录（自测时指向临时目录）
 * 命令行参数优先级高于环境变量。
 */
import { readFileSync, readdirSync, existsSync, writeFileSync } from 'node:fs';
import { join, resolve, relative } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const scriptDir = fileURLToPath(new URL('.', import.meta.url));

// ---------- 参数 ----------
const argv = process.argv.slice(2);
const opts = { verbose: false, root: null, whitelist: null, reportJson: null };
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === '--verbose' || a === '-v') opts.verbose = true;
  else if (a === '--root') opts.root = argv[++i];
  else if (a === '--whitelist') opts.whitelist = argv[++i];
  else if (a === '--report-json') opts.reportJson = argv[++i];
  else { console.error(`未知参数: ${a}`); process.exit(2); }
}
const ROOT = resolve(opts.root || process.env.ISLECHAIN_ROOT || join(scriptDir, '..'));
const WL_PATH = opts.whitelist || join(scriptDir, 'ui-kit-whitelist.json');

// ---------- 工具 ----------
const digest = content => createHash('sha256').update(content, 'utf8').digest('hex').slice(0, 16);
const norm = s => s.replace(/\s+/g, '');
const toRel = p => relative(ROOT, p).replace(/\\/g, '/');
const readText = p => readFileSync(p, 'utf8').replace(/^\uFEFF/, '');

const fails = [];
const warns = [];
const fail = (check, file, line, reason, suggestion) =>
  fails.push({ check, file, line, reason, suggestion });
const warn = (check, file, line, reason, suggestion) =>
  warns.push({ check, file, line, reason, suggestion });

// ---------- 白名单 ----------
let WL;
try {
  WL = JSON.parse(readText(WL_PATH));
} catch (err) {
  console.error(`FAIL 无法读取白名单 ${WL_PATH}: ${err.message}`);
  process.exit(2);
}
const dialogWL = WL.dialog || [];
const emojiWL = WL.emoji || [];
const exemptFiles = new Set((WL.header?.exemptFiles || []).map(e => e.file));

// ---------- 页面清单 ----------
const SCAN_DIRS = ['static', 'static/app', 'static/setting'];
const pageFilter = name =>
  name.endsWith('.html') &&
  !name.includes('sync-conflict') &&
  !/\.pre-.+\.html$/i.test(name);

const pages = [];
for (const d of SCAN_DIRS) {
  const dir = join(ROOT, d);
  if (!existsSync(dir)) continue;
  for (const f of readdirSync(dir)) {
    if (pageFilter(f)) pages.push(join(dir, f));
  }
}

// ---------- 脚本清单（检查 1/2 与页面同口径） ----------
const JS_DIRS = ['static/modules', 'static/js', 'static'];
const scriptFilter = name =>
  name.endsWith('.js') &&
  !name.includes('sync-conflict') &&
  !/\.pre-.+\.js$/i.test(name) &&
  !/\.min\.js$/i.test(name);

const scripts = [];
for (const d of JS_DIRS) {
  const dir = join(ROOT, d);
  if (!existsSync(dir)) continue;
  for (const f of readdirSync(dir)) {
    if (scriptFilter(f)) scripts.push(join(dir, f));
  }
}
const targets = [
  ...pages.map(p => ({ path: p, kind: 'html' })),
  ...scripts.map(p => ({ path: p, kind: 'js' })),
];

// ---------- 弹窗扫描：字符级状态机，先遮掉字符串 / 注释 / HTML 注释 ----------
// state 在跨行之间保留：多行模板字符串、未闭合块注释。
function maskCode(line, state) {
  let out = '';
  let i = 0;
  while (i < line.length) {
    const ch = line[i];
    const nx = line[i + 1];
    if (state.inHtml) {
      const end = line.indexOf('-->', i);
      if (end < 0) { out += ' '.repeat(line.length - i); break; }
      out += ' '.repeat(end + 3 - i);
      i = end + 3;
      state.inHtml = false;
      continue;
    }
    if (state.inBlock) {
      if (ch === '*' && nx === '/') { out += '  '; i += 2; state.inBlock = false; }
      else { out += ' '; i++; }
      continue;
    }
    if (state.quote) {
      if (ch === '\\') { out += '  '; i += 2; continue; }
      if (ch === state.quote) { state.quote = null; out += ' '; i++; continue; }
      out += ' '; i++;
      continue;
    }
    if (ch === '<' && nx === '!' && line[i + 2] === '-' && line[i + 3] === '-') {
      state.inHtml = true;
      out += '    ';
      i += 4;
      continue;
    }
    if (ch === '/' && nx === '*') { state.inBlock = true; out += '  '; i += 2; continue; }
    if (ch === '/' && nx === '/') break;
    if (ch === "'" || ch === '"' || ch === '`') { state.quote = ch; out += ' '; i++; continue; }
    out += ch;
    i++;
  }
  return out;
}

// 只认调用形态；lookbehind 排除 . 前缀（UIKit./kit./Studio.）与标识符/变量名。
const CALL_RE = /(?<![.\w$])(?:window\.)?(alert|confirm|prompt)\s*\(/g;

const stats = {
  pages: pages.length,
  scripts: scripts.length,
  dialogHits: 0,
  dialogWhitelisted: 0,
  emojiChars: 0,
  emojiWhitelisted: 0,
  refs: 0,
  refsCssJs: 0,
  refsLegacy: 0,
  registryEntries: 0,
  sharedChecked: 0,
};

const dialogHits = [];
const emojiHits = [];

// ===== 检查 1：原生弹窗 =====
for (const t of targets) {
  const relPath = toRel(t.path);
  if (t.kind === 'html' && exemptFiles.has(relPath)) continue;
  const raw = readText(t.path);
  const state = { quote: null, inBlock: false, inHtml: false };
  raw.split('\n').forEach((line, idx) => {
    const masked = maskCode(line, state);
    for (const m of masked.matchAll(CALL_RE)) {
      stats.dialogHits++;
      const entry = dialogWL.find(
        w => w.file === relPath && norm(line).includes(norm(w.snippet))
      );
      if (entry) {
        entry._hit = true;
        stats.dialogWhitelisted++;
        if (opts.verbose) console.log(`  [dialog] whitelisted ${relPath}:${idx + 1} ${m[1]}(...)`);
      } else {
        fails.push({
          check: 'dialog', file: relPath, line: idx + 1,
          reason: `原生 ${m[1]}() 调用`,
          suggestion: '改用 UIKit 弹层 / .ui-modal；确需保留时在 ui-kit-whitelist.json 的 dialog 中登记 file + snippet + reason',
        });
        dialogHits.push({ file: relPath, line: idx + 1, call: m[1], text: line.trim().slice(0, 180) });
      }
    }
  });
}
for (const entry of dialogWL) {
  if (!entry._hit) {
    warn('dialog', entry.file, entry.line ?? '-',
      '白名单条目已不再命中（stale）：对应原生弹窗应已改造为 .ui-modal',
      '确认改造完成后从 ui-kit-whitelist.json 移除该条目');
  }
}

// ===== 检查 2：emoji 白名单 =====
const PICTO_RE = /\p{Extended_Pictographic}/gu;
const SUPP_CHARS = new Set(['✓', '✔', '○']);
function emojiCharsOf(line) {
  const out = new Set();
  for (const m of line.matchAll(PICTO_RE)) out.add(m[0]);
  for (const ch of line) if (SUPP_CHARS.has(ch)) out.add(ch);
  return out;
}

for (const t of targets) {
  const relPath = toRel(t.path);
  if (t.kind === 'html' && exemptFiles.has(relPath)) continue;
  const raw = readText(t.path);
  const found = new Map(); // char -> 首次出现行号
  raw.split('\n').forEach((line, idx) => {
    for (const ch of emojiCharsOf(line)) {
      if (!found.has(ch)) found.set(ch, idx + 1);
    }
  });
  for (const [ch, line] of found) {
    stats.emojiChars++;
    const entry = emojiWL.find(e => e.file === relPath && e.char === ch);
    if (entry) {
      entry._hit = true;
      stats.emojiWhitelisted++;
      if (opts.verbose) console.log(`  [emoji] whitelisted ${relPath}:${line} ${ch}`);
    } else {
      const cp = 'U+' + ch.codePointAt(0).toString(16).toUpperCase().padStart(4, '0');
      fails.push({
        check: 'emoji', file: relPath, line,
        reason: `未登记的 emoji 字符 ${ch} (${cp})`,
        suggestion: '确认是业务图标后在 ui-kit-whitelist.json 的 emoji 中登记 file + char + reason；否则移除该字符',
      });
      emojiHits.push({ file: relPath, line, char: ch, cp, text: (raw.split('\n')[line - 1] || '').trim().slice(0, 140) });
    }
  }
}
for (const entry of emojiWL) {
  if (!entry._hit) {
    warn('emoji', entry.file, '-',
      `白名单条目已不再命中（stale）：字符 ${entry.char}`,
      '确认字符已移除后从 ui-kit-whitelist.json 移除该条目');
  }
}

// ===== 检查 3：引用一致性 + 登记表 =====
const REG_PATH = join(ROOT, 'static', 'asset-versions.json');
let registry = { assets: {} };
if (existsSync(REG_PATH)) {
  try { registry = JSON.parse(readText(REG_PATH)); }
  catch (err) { fail('registry', 'static/asset-versions.json', '-', `登记表解析失败: ${err.message}`, '检查 JSON 格式'); }
} else {
  fail('registry', 'static/asset-versions.json', '-', '登记表不存在', '运行 node scripts/asset-versions.mjs 生成');
}
const reg = registry.assets || {};
stats.registryEntries = Object.keys(reg).length;

const REF_RE = /(?:src|href)=["'](\/static\/[^"'?#]+)\?v=([^"'#]+)["']/g;
const refs = new Map(); // asset -> { v, pages: Set }
for (const page of pages) {
  const raw = readText(page);
  for (const m of raw.matchAll(REF_RE)) {
    if (!refs.has(m[1])) refs.set(m[1], { v: m[2], pages: new Set() });
    refs.get(m[1]).pages.add(toRel(page));
  }
}

const SHA16_RE = /^[0-9a-f]{16}$/;
const CSSJS_RE = /\.(css|js)$/;
const reportedRegDrift = new Set();
for (const [asset, { v, pages: refPages }] of [...refs.entries()].sort()) {
  stats.refs++;
  const fp = join(ROOT, asset.replace(/^\//, ''));
  const exists = existsSync(fp);
  const actual = exists ? digest(readText(fp)) : null;
  const regVal = reg[asset];
  const isCssJs = CSSJS_RE.test(asset);
  const isSha16 = SHA16_RE.test(v);

  if (!isCssJs) {
    // HTML / 图片等旧日期戳版本号：不属于 sha256 钉版体系，只提示不比对。
    stats.refsLegacy++;
    if (opts.verbose) console.log(`  [ref] legacy ${asset} ?v=${v} (${refPages.size} 页)`);
    continue;
  }
  stats.refsCssJs++;

  if (!exists) {
    warn('ref', asset, '-',
      `引用的 css/js 文件不存在（sidecar 残留或已删除），?v=${v}，引用页 ${[...refPages].join(', ')}`,
      '移除该失效引用，或确认文件是否被并行改动误删');
    continue;
  }
  if (regVal === undefined) {
    fail('registry', asset, '-',
      '已引用的 css/js 未登记进 asset-versions.json',
      '运行 node scripts/asset-versions.mjs 登记并同步 ?v=');
  }
  if (isSha16 && actual !== v) {
    warn('ref', asset, '-',
      `?v=${v} 与文件实际哈希 ${actual} 不一致（stale）`,
      '运行 node scripts/asset-versions.mjs 同步页面 ?v= 与登记表');
  }
  if (regVal !== undefined && regVal !== actual) {
    reportedRegDrift.add(asset);
    warn('registry', asset, '-',
      `登记表值 ${regVal} 与文件实际哈希 ${actual} 不一致（stale）`,
      '运行 node scripts/asset-versions.mjs 同步登记表');
  }
  if (regVal !== undefined && v !== regVal) {
    warn('registry', asset, '-',
      `页面 ?v=${v} 与登记表 ${regVal} 不一致`,
      '运行 node scripts/asset-versions.mjs 同步');
  }
}

// 登记表全量审计
for (const [asset, regVal] of Object.entries(reg)) {
  const fp = join(ROOT, asset.replace(/^\//, ''));
  if (!existsSync(fp)) {
    warn('registry', asset, '-', '登记表条目对应文件不存在', '清理登记表条目或恢复文件');
    continue;
  }
  const actual = digest(readText(fp));
  if (actual !== regVal && !reportedRegDrift.has(asset)) {
    warn('registry', asset, '-',
      `登记表值 ${regVal} 与实际哈希 ${actual} 不一致（stale）`,
      '运行 node scripts/asset-versions.mjs 同步登记表');
  }
}
const baselineCount = WL.baselines?.registryCount;
if (baselineCount != null && stats.registryEntries !== baselineCount) {
  warn('registry', 'static/asset-versions.json', '-',
    `登记表 ${stats.registryEntries} 条，基线 ${baselineCount} 条（条数变动）`,
    '确认是新增 / 移除资源后的正常变动；必要时更新白名单 baselines.registryCount');
}

// ===== 检查 4：共享层哈希 =====
const sharedBaseline = WL.baselines?.sharedLayer || {};
for (const [asset, expected] of Object.entries(sharedBaseline)) {
  stats.sharedChecked++;
  const fp = join(ROOT, asset.replace(/^\//, ''));
  if (!existsSync(fp)) {
    fail('shared', asset, '-', '共享层文件缺失', '确认文件是否被误删；共享层改动必须串行');
    continue;
  }
  const actual = digest(readText(fp));
  if (actual !== expected) {
    fail('shared', asset, '-',
      `哈希 ${actual} ≠ 基线 ${expected}`,
      '改共享层必须串行 + 全站同步 ?v= 与登记表（node scripts/asset-versions.mjs）');
  } else if (opts.verbose) {
    console.log(`  [shared] ok ${asset} ${actual}`);
  }
}

// ---------- 输出 ----------
console.log('== check-ui-kit ==');
if (opts.verbose) {
  for (const note of WL.header?.uncoveredScope || []) console.log(`  [scope] ${note}`);
}
console.log(`[1] 原生弹窗 : 页面 ${stats.pages} + 脚本 ${stats.scripts} · 命中 ${stats.dialogHits}（白名单 ${stats.dialogWhitelisted}）· 白名单条目 ${dialogWL.length}`);
console.log(`[2] emoji   : 页面 ${stats.pages} + 脚本 ${stats.scripts} · 字符条目 ${stats.emojiChars}（白名单 ${stats.emojiWhitelisted}）· 白名单条目 ${emojiWL.length}`);
console.log(`[3] 引用一致性: css/js 引用 ${stats.refsCssJs} · 旧版日期戳引用 ${stats.refsLegacy} · 登记表 ${stats.registryEntries} 条（基线 ${baselineCount ?? '?'}）`);
console.log(`[4] 共享层哈希: ${stats.sharedChecked - fails.filter(f => f.check === 'shared').length}/${stats.sharedChecked} 匹配`);

if (warns.length) {
  console.log(`\nWARN ${warns.length} 项（不打红）:`);
  for (const w of warns) {
    console.log(`  WARN  [${w.check}] ${w.file}${w.line !== '-' ? ':' + w.line : ''} — ${w.reason}`);
    if (w.suggestion) console.log(`        建议: ${w.suggestion}`);
  }
}

if (opts.reportJson) {
  writeFileSync(opts.reportJson, JSON.stringify({
    stats,
    dialogHits: dialogHits.sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line),
    emojiHits: emojiHits.sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line),
  }, null, 2), 'utf8');
  console.log(`\n明细已写入 ${opts.reportJson}`);
}

if (fails.length) {
  console.log(`\nFAIL ${fails.length} 项:`);
  for (const f of fails) {
    console.log(`  FAIL  [${f.check}] ${f.file}${f.line !== '-' ? ':' + f.line : ''} — ${f.reason}`);
    if (f.suggestion) console.log(`        建议: ${f.suggestion}`);
  }
  console.log(`\nFAILED (${fails.length})`);
  process.exit(1);
}

console.log(`\nALL_OK · ${warns.length} 条 warning`);
process.exit(0);
