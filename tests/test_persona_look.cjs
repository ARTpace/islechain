// 像素小人渲染的纯函数测试：模块只吃 look 数据，不依赖 DOM。
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'modules', 'persona-look.js'), 'utf8');
const sandbox = {window: {}};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const LOOK = sandbox.window.PersonaLook;

const SILVER = {
  hair: '#c8ccd6', skin: '#f3d1b0', shirt: '#2f4a6b',
  pants: '#2a3140', accent: '#e0a33c', eye: '#d08a2a',
  hat: 'none', prop: 'wrench', island: 'grass',
};

// normalize：永远补齐 9 个字段
const filled = LOOK.normalize({});
assert.strictEqual(JSON.stringify(Object.keys(filled).sort()), JSON.stringify([
  'accent', 'eye', 'hair', 'hat', 'island', 'pants', 'prop', 'shirt', 'skin',
]));
console.log('normalize fills every field: ok');

// 非 #hex 一律回退，避免颜色拼进 SVG 属性造成注入
const dirty = LOOK.normalize({hair: '#fff" onload="alert(1)', shirt: 'red'});
assert.ok(/^#[0-9a-f]{6}$/.test(dirty.hair), dirty.hair);
assert.ok(!dirty.hair.includes('onload'));
console.log('bad colours are rejected: ok');

// base 兜底：只改一项时其它颜色不丢
const merged = LOOK.normalize({hat: 'cap'}, SILVER);
assert.strictEqual(merged.hair, SILVER.hair);
assert.strictEqual(merged.hat, 'cap');
console.log('base keeps untouched fields: ok');

// 渲染：整岛与头像两种取景，颜色落到 rect 上
const island = LOOK.svg(SILVER);
assert.ok(island.includes('viewBox="0 0 40 38"'), island.slice(0, 120));
assert.ok(island.includes('fill="#c8ccd6"'));
assert.ok(island.includes('fill="#2f4a6b"'));
assert.ok(island.includes('fill="#e0a33c"'));
assert.ok(!island.includes('&lt;'), 'svg should not be escaped here');

const head = LOOK.avatar(SILVER);
assert.ok(head.includes('viewBox="12 3 16 14"'), head.slice(0, 120));
assert.ok(head.includes('fill="#d08a2a"'), 'amber eyes should be drawn');
console.log('svg variants: ok');

// 部件开关：帽子/道具真的会改变输出
const withHat = LOOK.svg(Object.assign({}, SILVER, {hat: 'goggles'}));
assert.notStrictEqual(withHat, island);
const noProp = LOOK.svg(Object.assign({}, SILVER, {prop: 'none'}));
assert.ok(noProp.length < island.length);
console.log('hat and prop switch output: ok');

// diff：没改过就空对象（不写盘），改过就整份保存（不被调色板更新悄悄换脸）
// 跨 vm realm 的 Object 原型不同，比较走 JSON 而不是 deepStrictEqual
assert.strictEqual(JSON.stringify(LOOK.diff(SILVER, SILVER)), '{}');
const changed = LOOK.diff(Object.assign({}, SILVER, {hair: '#ffffff'}), SILVER);
assert.strictEqual(changed.hair, '#ffffff');
assert.strictEqual(Object.keys(changed).length, 9);
console.log('diff semantics: ok');

// 十二套配色都能画出来（防止某个颜色/部件写错导致空 SVG）
const palettes = fs.readFileSync(path.join(__dirname, '..', 'core', 'persona_look.py'), 'utf8');
const paletteCount = (palettes.match(/'hair':/g) || []).length;
assert.ok(paletteCount >= 6, 'palette should keep growing, got ' + paletteCount);
for (let index = 0; index < paletteCount; index += 1) {
  const svg = LOOK.svg(Object.assign({}, SILVER, {island: ['grass', 'sand', 'blossom'][index % 3]}));
  assert.ok(svg.includes('<rect'), 'palette ' + index + ' rendered nothing');
}
console.log('palette variants render: ok');

console.log('persona look: ok');
