// 对话页角色选择器的纯逻辑测试：只加载模块，不需要浏览器与服务。
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
// vm 里的数组来自另一个 realm，用结构比较而不是引用比较
const same = (actual, expected, label) => assert.equal(JSON.stringify(actual), JSON.stringify(expected), label);

const ctx = {window: {}};
vm.runInNewContext(fs.readFileSync('static/modules/chat-persona-picker.js', 'utf8'), ctx);
const api = ctx.window.ChatPersonaPicker;

// 列表：丢掉没有 id/name 的垃圾项，按名字排，id 统一成字符串
const personas = api.normalize([
  {id: 'custom:b', name: '小画师', thumbnail: '/t/b.png', visual_ready: true},
  {id: 'custom:a', name: '阿尔法'},
  {name: '只有名字'},
  {},
  null,
]);
same(personas.map(item => item.name), ['阿尔法', '小画师', '只有名字'].sort((a, b) => a.localeCompare(b, 'zh-Hans-CN')));
assert.equal(personas.find(item => item.name === '小画师').visualReady, true);
assert.equal(personas.find(item => item.name === '只有名字').id, '只有名字');
same(api.normalize(null), []);

// 标签：未选角色时是「不用角色」，不要显示成空
assert.equal(api.labelOf(personas, ''), '不用角色');
assert.equal(api.labelOf(personas, 'custom:b'), '小画师');
assert.equal(api.labelOf(personas, 'custom:gone'), '不用角色');

// 请求用谁：预选优先（首句还没发出），否则用会话上绑定的角色
assert.equal(api.personaForRequest('custom:b', ''), 'custom:b');
assert.equal(api.personaForRequest('', 'custom:a'), 'custom:a');
assert.equal(api.personaForRequest('', ''), '');
assert.equal(api.personaForRequest(undefined, undefined), '');

// 极简 DOM：只为验证挂载与点击回调，不模拟样式与布局
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.dataset = {};
    this.style = {};
    this.attrs = {};
    this.classes = new Set();
    this.hidden = false;
    this._text = '';
  }
  get className() { return [...this.classes].join(' '); }
  set className(value) { this.classes = new Set(String(value).split(/\s+/).filter(Boolean)); }
  get classList() {
    const classes = this.classes;
    return {toggle(name, on) { if (on) classes.add(name); else classes.delete(name); }};
  }
  append(...nodes) { nodes.forEach(node => this.appendChild(node)); }
  appendChild(node) { this.children.push(node); node.parent = this; return node; }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  setAttribute(key, value) { this.attrs[key] = String(value); }
  get textContent() { return this._text || this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this._text = String(value); this.children = []; }
  focus() {}
  matches(selector) { return selector.startsWith('.') && this.classes.has(selector.slice(1)); }
  querySelectorAll(selector) {
    const found = [];
    const walk = node => node.children.forEach(child => {
      if (child.matches(selector)) found.push(child);
      walk(child);
    });
    walk(this);
    return found;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  addEventListener() {}
}

const document = {
  createElement: tag => new El(tag),
  createElementNS: (ns, tag) => new El(tag),
  addEventListener() {},
};
const container = new El('div');
const picked = [];
const picker = api.create({
  document,
  container,
  fetch: async () => ({ok: true, json: async () => ({personas: [
    {id: 'custom:b', name: '小画师', thumbnail: '/t/b.png', visual_ready: true},
    {id: 'custom:a', name: '阿尔法'},
  ]})}),
  getHeaders: () => ({}),
  onSelect: id => picked.push(id),
});

(async () => {
  await picker.load();
  same(picker.getPersonas().map(item => item.name), ['阿尔法', '小画师']);
  assert.equal(container.querySelector('.chat-persona-pick').textContent, '不用角色');
  picker.setValue('custom:a');
  assert.equal(container.querySelector('.chat-persona-pick').textContent, '阿尔法');

  const menu = container.querySelector('.chat-persona-menu');
  picker.open();
  assert.equal(menu.hidden, false);
  const items = menu.querySelectorAll('.chat-persona-item');
  same(items.map(item => item.dataset.persona), ['', 'custom:a', 'custom:b']);
  // 形象徽标只给配了形象的角色
  assert.ok(items[2].querySelector('.chat-persona-badge'));
  assert.equal(items[1].querySelector('.chat-persona-badge'), null);
  items[2].onclick();
  same(picked, ['custom:b']);
  assert.equal(menu.hidden, true, '选完要收起菜单');

  console.log('chat-persona-picker ok');
})();
