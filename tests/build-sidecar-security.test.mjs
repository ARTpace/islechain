import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = fs.readFileSync(path.join(root, 'desktop', 'scripts', 'build-sidecar.mjs'), 'utf8');
const start = source.indexOf('const skipDirs = new Set([');
const copyEnd = source.indexOf('\nif (fs.existsSync(appDir))');
const scanStart = source.indexOf('function findPrivateContent');
const scanEnd = source.indexOf('\nconst leaked =');
assert.ok(start >= 0 && copyEnd > start && scanStart >= 0 && scanEnd > scanStart,
  '无法定位 sidecar 安检规则');
const context = vm.createContext({fs, path, project: root, console, process});
vm.runInContext(source.slice(start, copyEnd) + '\n' + source.slice(scanStart, scanEnd), context);

function scanFixture(files) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'sidecar-security-test-'));
  try {
    for (const [relative, content] of Object.entries(files)) {
      const target = path.join(directory, relative);
      fs.mkdirSync(path.dirname(target), {recursive: true});
      fs.writeFileSync(target, content);
    }
    return Array.from(vm.runInContext('findPrivateContent', context)(directory)).sort();
  } finally {
    fs.rmSync(directory, {recursive: true, force: true});
  }
}

test('sidecar 反向安检覆盖私有目录、凭据、备份与数据库', () => {
  const leaked = scanFixture({
    'main.py': 'print("ok")\n',
    'core/credentials.py': 'TOKEN = None\n',
    'packs/demo/SKILL.md': '# Demo\n',
    'data/tripo-studio/state.json': '{}\n',
    'static/uploads/image.png': 'image',
    'node-plugins/credentials/token.bin': 'secret',
    'output/image.png': 'image',
    'assets/private.png': 'image',
    'api.env': 'KEY=value\n',
    '.env.local': 'KEY=value\n',
    'users.json': '[]\n',
    'shared_folders.json': '[]\n',
    'runninghub_workflows.json': '[]\n',
    'debug.log': 'log\n',
    'state.bak.20261129': 'backup\n',
    'state.backup.1': 'backup\n',
    'store.sqlite-wal': 'db\n',
    'static/app/_test_a.png': 'image',
  });
  assert.deepEqual(leaked, [
    '.env.local',
    'api.env',
    'assets/',
    'data/tripo-studio/',
    'debug.log',
    'node-plugins/credentials/',
    'output/',
    'runninghub_workflows.json',
    'shared_folders.json',
    'state.backup.1',
    'state.bak.20261129',
    'static/app/_test_a.png',
    'static/uploads/',
    'store.sqlite-wal',
    'users.json',
  ]);
});

test('sidecar 安检不误伤凭据管理源码与技能正文', () => {
  assert.deepEqual(scanFixture({
    'core/node_credentials.py': 'TOKEN = None\n',
    'tools/tripo-studio/plugin/server/credentials.js': 'export {};\n',
    'packs/demo/SKILL.md': '# Demo\n',
    'packs/demo/references/guide.md': '# Guide\n',
    'packs/demo/assets/icon.svg': '<svg/>\n',
    'static/assets/login/logo.webp': 'image',
  }), []);
});

test('sidecar 复制规则保留内置 assets，仅排除根目录运行期 assets', () => {
  const skip = vm.runInContext('skip', context);
  assert.equal(skip('assets', root, true), true);
  assert.equal(skip('assets', path.join(root, 'static'), true), false);
  assert.equal(skip('assets', path.join(root, 'packs', 'demo'), true), false);
  assert.equal(skip('shared_folders.json', path.join(root, 'data'), false), true);
  assert.equal(skip('runninghub_workflows.json', path.join(root, 'data'), false), true);
});

test('sidecar 保留 Agent 运行时提示文档', () => {
  const skip = vm.runInContext('skip', context);
  assert.equal(skip('safety.md', path.join(root, 'core', 'agent_prompts'), false), false);
  assert.equal(skip('developer-notes.md', path.join(root, 'core'), false), true);
});
