// 抽屉角色条的纯渲染测试：只拼字符串，不碰 DOM。
// 重点守两条：用户数据（角色名/缩略图地址）必须转义；选中态与数量上限不能漂。
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'modules', 'prompt-drawer-personas.js'), 'utf8');
const sandbox = {window: {}};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const DRAWER = sandbox.window.PromptDrawerPersonas;

const ROWS = [
  {id: 'custom:1', name: '砚秋', look: {hat: 'none'}},
  {id: 'game:art-director', name: '游戏美术总监', look: {hat: 'cap'}},
];

// 角色名进 innerHTML：必须转义，别把引号当属性分隔符
const evil = DRAWER.stripHtml([{id: 'x', name: '<img src=x onerror="alert(1)">', look: {}}], '');
assert.ok(!evil.includes('<img src=x'), evil);
assert.ok(evil.includes('&lt;img'), evil);
console.log('persona names are escaped: ok');

// 选中态
const html = DRAWER.stripHtml(ROWS, 'game:art-director', () => '<svg></svg>');
assert.strictEqual((html.match(/sp-ai-persona is-on/g) || []).length, 1);
assert.ok(html.includes('data-ai-persona="game:art-director"'));
assert.ok(html.includes('<b>砚秋</b>'));
console.log('active card is marked once: ok');

// 缩略图走 img（明确选了立绘的角色），否则交给 renderFace
const portrait = DRAWER.faceHtml({avatar_style: 'portrait', thumbnail: '/api/packs/persona-thumbnails/a.png'}, () => '<svg/>');
assert.ok(portrait.startsWith('<img src="/api/packs/persona-thumbnails/a.png"'), portrait);
const pixel = DRAWER.faceHtml({avatar_style: 'pixel'}, () => '<svg class="island-svg"/>');
assert.ok(pixel.includes('island-svg'), pixel);
console.log('portrait uses img, pixel uses the look renderer: ok');

// 空列表不产出空壳 div（否则抽屉顶部会留一条空白）
assert.strictEqual(DRAWER.stripHtml([], 'x'), '');
assert.strictEqual(DRAWER.stripHtml(null, 'x'), '');
console.log('empty roster renders nothing: ok');

// 数量上限：名册 60+，全渲染会让横向条拖不完
const many = Array.from({length: 40}, (_, i) => ({id: 'p' + i, name: 'P' + i}));
const capped = DRAWER.stripHtml(many, '', () => '');
assert.strictEqual((capped.match(/data-ai-persona=/g) || []).length, DRAWER.MAX_CARDS);
console.log('card count is capped: ok');

// 当前角色排在第一位：名册只显示前 24 张时，选中的那个不能被截掉
const deepActive = DRAWER.stripHtml(many, 'p39', () => '');
assert.ok(deepActive.indexOf('data-ai-persona="p39"') < deepActive.indexOf('data-ai-persona="p0"'), deepActive.slice(0, 200));
assert.ok(deepActive.includes('sp-ai-persona is-on'), '当前角色要带 is-on');
console.log('active persona is hoisted to the front: ok');

// 旧风格说明条已随风格功能下线，角色条只负责选人
assert.strictEqual(DRAWER.noteHtml, undefined);
console.log('legacy style note is gone: ok');
