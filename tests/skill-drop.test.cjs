/* 拖拽安装模块的目录读取测试：验证递归、噪音过滤与路径还原。 */
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SOURCE = path.join(__dirname, '..', 'static', 'modules', 'skill-drop.js');

function loadModule() {
  const window = {};
  const context = {window, FormData: class {}, fetch: () => {}, console};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(SOURCE, 'utf8'), context);
  return window.SkillDrop;
}

/* 造一个假的 FileSystemEntry 树，模拟浏览器拖入文件夹。 */
function makeEntry(name, isDirectory, children = [], content = '') {
  if (!isDirectory) {
    return {
      name,
      isFile: true,
      isDirectory: false,
      file: (resolve) => resolve({name, size: content.length}),
    };
  }
  return {
    name,
    isFile: false,
    isDirectory: true,
    createReader: () => {
      let served = false;
      return {
        readEntries: (resolve) => {
          if (served) return resolve([]);
          served = true;
          resolve(children);
        },
      };
    },
  };
}

function transferOf(entries) {
  return {
    items: entries.map((entry) => ({webkitGetAsEntry: () => entry})),
    files: [],
  };
}

test('读出拖入文件夹的完整相对路径', async () => {
  const {readDropped} = loadModule();
  const tree = makeEntry('my-skill', true, [
    makeEntry('SKILL.md', false, [], 'body'),
    makeEntry('references', true, [makeEntry('extra.md', false, [], 'ref')]),
  ]);
  const result = await readDropped(transferOf([tree]));
  assert.strictEqual(result.name, 'my-skill');
  // 路径带顶层文件夹名，后端 strip_root 会剥掉这层，让 SKILL.md 落到技能根
  const paths = result.files.map((item) => item.path).sort();
  assert.deepStrictEqual(Array.from(paths), ['my-skill/SKILL.md', 'my-skill/references/extra.md']);
});

test('跳过噪音目录', async () => {
  const {readDropped} = loadModule();
  const tree = makeEntry('pkg', true, [
    makeEntry('SKILL.md', false, [], 'body'),
    makeEntry('.git', true, [makeEntry('config', false, [], 'x')]),
    makeEntry('node_modules', true, [makeEntry('dep.js', false, [], 'x')]),
  ]);
  const result = await readDropped(transferOf([tree]));
  assert.deepStrictEqual(Array.from(result.files, (item) => item.path), ['pkg/SKILL.md']);
});

test('读单个压缩包时取去扩展名的名字', async () => {
  const {readDropped} = loadModule();
  const zip = makeEntry('bundle.zip', false, [], 'PK');
  const result = await readDropped(transferOf([zip]));
  assert.strictEqual(result.name, 'bundle');
  assert.deepStrictEqual(Array.from(result.files, (item) => item.path), ['bundle.zip']);
});

test('没有 entry 时退回 files 列表', async () => {
  const {readDropped} = loadModule();
  const result = await readDropped({
    items: [],
    files: [{name: 'SKILL.md'}],
  });
  assert.strictEqual(result.name, 'SKILL');
  assert.deepStrictEqual(Array.from(result.files, (item) => item.path), ['SKILL.md']);
});

test('空拖放不报错', async () => {
  const {readDropped} = loadModule();
  const result = await readDropped({items: [], files: []});
  assert.strictEqual(result.files.length, 0);
});
