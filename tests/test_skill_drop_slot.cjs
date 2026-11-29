/* 装备槽拖拽安装：默认固定卡片槽，空槽可点击 / 拖入，已装卡片也是拖入槽。
 *
 * 用 vm 沙箱跑页面里的纯函数与拖放绑定，不依赖真实浏览器与后端。
 */
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const PAGE = 'static/app/skill-library.html';
const PAGE_SOURCE = fs.readFileSync(PAGE, 'utf8');

function extractFunction(source, name) {
  const hit = source.indexOf(`function ${name}(`);
  assert.ok(hit >= 0, `找不到 ${name}`);
  // async function 也要连前缀一起截，否则 await 在 vm 里会语法报错
  const start = source.slice(Math.max(0, hit - 8), hit).trimEnd().endsWith('async')
    ? source.lastIndexOf('async', hit)
    : hit;
  let depth = 0;
  const begin = source.indexOf('{', start);
  for (let i = begin; i < source.length; i += 1) {
    if (source[i] === '{') depth += 1;
    else if (source[i] === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(start, i + 1);
    }
  }
  throw new Error(`${name} 括号不配对`);
}

function extractConst(source, name) {
  const match = source.match(new RegExp(`const ${name} = [^;]+;`));
  assert.ok(match, `找不到常量 ${name}`);
  return match[0];
}

/* 造一个最小 DOM 节点，够 classList / dataset / append / contains 用。 */
function makeNode(tag = 'div', className = '') {
  const classes = new Set(className.split(/\s+/).filter(Boolean));
  const node = {
    tagName: tag.toUpperCase(),
    children: [],
    parentElement: null,
    dataset: {},
    attributes: {},
    innerHTML: '',
    ondragover: null, ondragleave: null, ondrop: null, onclick: null,
    classList: {
      add: (...names) => names.forEach(name => classes.add(name)),
      remove: (...names) => names.forEach(name => classes.delete(name)),
      contains: name => classes.has(name),
    },
    get className() { return Array.from(classes).join(' '); },
    set className(value) {
      classes.clear();
      String(value).split(/\s+/).filter(Boolean).forEach(name => classes.add(name));
    },
    setAttribute(key, value) { node.attributes[key] = String(value); },
    append(...items) {
      for (const item of items) { item.parentElement = node; node.children.push(item); }
    },
    contains: other => other === node || node.children.includes(other),
  };
  return {node, classes};
}

function makeTransfer() {
  return {types: ['Files'], items: [], files: [], dropEffect: ''};
}

function buildContext(installedName = 'dropped-skill') {
  const context = {
    console, JSON, Array, Set, Math, Number, String, Promise, Error, RegExp,
    ICONS: {plus: '<svg>+</svg>', x: '<svg>x</svg>', check: '<svg>v</svg>',
      trash: '<svg>trash</svg>',
      pin: '<svg>pin</svg>', zap: '<svg>zap</svg>', sparkles: '<svg>sparkles</svg>'},
    setTimeout: () => 1, clearTimeout: () => {},
    window: {
      SkillDrop: {install: async () => installedName},
    },
    document: {
      createElement: tag => makeNode(tag).node,
    },
  };
  vm.createContext(context);
  for (const name of ['skillSlotCount', 'installSkillIntoSlot', 'attachSlotDrop',
    'attachSkillDrop', 'makeEmptySlot', 'makeEmptySkillSlot', 'attachTwoStepRemove']) {
    vm.runInContext(extractFunction(PAGE_SOURCE, name), context);
  }
  vm.runInContext(extractConst(PAGE_SOURCE, 'SKILL_SLOTS'), context);
  vm.runInContext('const skillDropHasFiles = event => Array.from(event.dataTransfer?.types || []).includes("Files");', context);
  vm.runInContext(`
    var __saved = [];
    var __toasts = [];
    var __rendered = 0;
    var __persona = {id:'custom:abc', pin:[], auto:[], disabledSkills:new Set(), raw:{skill_bindings:[]}};
    function showToast(msg) { __toasts.push(msg); }
    function reload() { return Promise.resolve(); }
    function savePersona(p) { __saved.push(JSON.parse(JSON.stringify({pin:p.pin.slice(), auto:p.auto.slice()}))); return Promise.resolve(); }
    function renderDetail() { __rendered += 1; }
    var state = {selectedId:'custom:abc', view:'detail', detailTab:'skills'};
    function personaById(id) { return __persona; }
  `, context);
  return context;
}

async function run() {
  const context = buildContext();

  // 1. 固定槽数：常驻 2 槽、按需 4 槽；装满了也始终留一个空槽可添加 / 拖入
  assert.equal(context.skillSlotCount('pin', context.__persona), 2, '常驻默认 2 个卡片槽');
  assert.equal(context.skillSlotCount('auto', context.__persona), 4, '按需默认 4 个卡片槽');
  context.__persona.pin = ['a', 'b', 'c'];
  assert.equal(context.skillSlotCount('pin', context.__persona), 4, '超出基础槽数时自动扩槽且留空位');

  // 2. 空槽就是一张卡片：虚线占位、可点、带槽位序号与无障碍说明
  const {node: empty, classes} = makeNode('button');
  context.document.createElement = () => empty;
  const slot = context.makeEmptySkillSlot('pin', 1);
  assert.equal(slot, empty, '空槽由 createElement 造出');
  assert.equal(slot.tagName, 'BUTTON', '空槽是可点击的按钮卡片');
  assert.ok(classes.has('compact-skill') && classes.has('is-empty'), '空槽复用技能卡片的视觉');
  assert.equal(slot.dataset.slotIndex, '1', '空槽带槽位序号供兜底拖放定位');
  assert.match(slot.attributes['aria-label'], /常驻第 2 槽/, '空槽有清晰的无障碍说明');
  assert.match(slot.innerHTML, /点击或拖入/, '空槽用最短文案写明既能点击也能拖入');
  assert.ok(!/点击添加或拖入技能包|空技能槽/.test(slot.innerHTML), '空槽不再重复长文案');
  assert.match(slot.title, /ZIP/, '完整说明挂 title，精简后信息不丢');

  // 3. 拖到某张卡片上：只点亮这一张，并清掉同组其它卡片的高亮
  const {node: target, classes: targetClasses} = makeNode('article', 'compact-skill skill-slot');
  const {node: sibling, classes: siblingClasses} = makeNode('button', 'is-empty');
  siblingClasses.add('is-dropping');
  const grid = makeNode('div', 'compact-skills').node;
  grid.append(target, sibling);
  context.attachSlotDrop(target, context.__persona, 'pin', 0);
  let prevented = false;
  let stopped = false;
  const transfer = makeTransfer();
  target.ondragover({
    dataTransfer: transfer,
    preventDefault() { prevented = true; },
    stopPropagation() { stopped = true; },
  });
  assert.equal(prevented, true, 'dragover 应阻止默认行为');
  assert.equal(stopped, true, '卡片级拖放不应冒泡到分组兜底');
  assert.equal(transfer.dropEffect, 'copy', '拖放光标为复制');
  assert.ok(targetClasses.has('is-dropping'), '目标卡片高亮');
  assert.ok(!siblingClasses.has('is-dropping'), '同组其它卡片不高亮');

  // 4. 松手：安装并装进指定槽位，保存角色，且不留高亮
  context.__persona.pin = [];
  context.__persona.auto = [];
  await target.ondrop({dataTransfer: makeTransfer(), preventDefault() {}, stopPropagation() {}});
  const saved = context.__saved;
  assert.equal(saved.length, 1, '应保存一次角色');
  assert.deepEqual(Array.from(saved[0].pin), ['dropped-skill'], '技能应装进常驻槽');
  assert.deepEqual(Array.from(saved[0].auto), [], '按需槽不应被改动');
  assert.ok(context.__toasts.some(t => t.includes('dropped-skill') && t.includes('第 1 槽')), '应提示落到了哪一槽');
  assert.equal(context.__rendered, 1, '保存后应刷新详情页');
  assert.ok(!targetClasses.has('is-dropping') && !targetClasses.has('is-busy'), '结束后清掉临时状态');

  // 5. 拖到已装卡片 = 替换这一槽，不把其它技能往后挤
  const replace = buildContext('new-skill');
  replace.__persona.pin = ['old-a', 'old-b'];
  const installed = await replace.installSkillIntoSlot(replace.__persona, 'pin', 0, makeTransfer(), null);
  assert.equal(installed, 'new-skill');
  assert.deepEqual(Array.from(replace.__saved[0].pin), ['new-skill', 'old-b'], '只替换目标槽');

  // 6. 拖入的技能已在另一组时先摘掉，避免同一技能重复装备
  const crossGroup = buildContext('shared-skill');
  crossGroup.__persona.auto = ['shared-skill'];
  await crossGroup.installSkillIntoSlot(crossGroup.__persona, 'pin', 1, makeTransfer(), null);
  assert.deepEqual(Array.from(crossGroup.__saved[0].auto), [], '另一组的同名技能被摘掉');
  assert.deepEqual(Array.from(crossGroup.__saved[0].pin), ['shared-skill'], '只在本组装备一次');

  // 7. 页面不再有「添加技能」小按钮
  assert.ok(!/ICONS\.plus\}添加技能/.test(PAGE_SOURCE), '不应再渲染「+ 添加技能」');
  assert.ok(!/skill-drop-hint/.test(PAGE_SOURCE), '整组拖放提示已由卡片槽取代');

  // 8. 分组兜底：拖到卡片之间的空白时，落到本组第一个空槽
  const fallback = buildContext('blank-skill');
  const {node: section} = makeNode('section', 'loadout-group');
  const {node: fallbackGrid} = makeNode('div', 'compact-skills');
  const {node: emptyCard} = makeNode('button', 'compact-skill skill-slot is-empty');
  emptyCard.dataset.slotIndex = '2';
  fallbackGrid.append(emptyCard);
  section.append(fallbackGrid);
  section.querySelector = sel => (sel === '.compact-skills' ? fallbackGrid : null);
  fallback.attachSkillDrop(section, fallback.__persona, 'auto');
  await section.ondrop({dataTransfer: makeTransfer(), preventDefault() {}});
  assert.deepEqual(Array.from(fallback.__saved[0].auto), ['blank-skill'], '空白处松手落到本组空槽');

  // 9. 卡片恒等尺寸、文字截断、开关与两段式删除
  assert.match(PAGE_SOURCE, /grid-auto-rows:72px/, '网格行高固定，卡片不会因文字撑高');
  assert.match(PAGE_SOURCE, /\.skill-slot \{[^}]*height:72px/, '槽位高度固定');
  assert.match(PAGE_SOURCE, /text-overflow:ellipsis; white-space:nowrap/, '文字单行省略，不改变卡片尺寸');
  assert.match(PAGE_SOURCE, /name\.title = skill\.name/, '完整名称挂 title 供悬停查看');
  assert.match(PAGE_SOURCE, /'role', 'switch'/, '启用开关用 role=switch');
  assert.match(PAGE_SOURCE, /aria-checked/, '开关状态用 aria-checked');
  assert.ok(!/toggle\.setAttribute\('aria-pressed'/.test(PAGE_SOURCE), '开关不再用旧的 pressed 语义');
  // 技能库另有 .skill-card .skill-remove { position:absolute }，装备槽按钮绝不能复用该类名，
  // 否则会脱离 flex 流压到名称和开关上（曾导致按钮重叠）。
  assert.ok(!/remove\.className = '[^']*\bskill-remove\b/.test(PAGE_SOURCE),
    '装备槽删除按钮不复用技能库的绝对定位类名');
  assert.match(PAGE_SOURCE, /\.skill-slot > button \{ position:relative/,
    '槽位内按钮强制留在 flex 流内');

  const ctrl = buildContext();
  const {node: delBtn, classes: delClasses} = makeNode('button', 'skill-slot-remove');
  ctrl.__btn = delBtn;
  vm.runInContext(`
    var __removed = 0;
    attachTwoStepRemove(__btn, 'demo-skill', async () => { __removed += 1; });
  `, ctrl);
  await delBtn.onclick();
  assert.equal(ctrl.__removed, 0, '第一下只进入确认态，不删除');
  assert.ok(delClasses.has('is-armed'), '确认态有视觉标识');
  assert.match(delBtn.innerHTML, /trash/, '确认态换成垃圾桶图标');
  assert.match(delBtn.attributes['aria-label'], /再点一次确认/, '确认态有明确提示');
  await delBtn.onclick();
  assert.equal(ctrl.__removed, 1, '第二下才真正删除');
  assert.ok(!delClasses.has('is-armed'), '删除后退出确认态');

  const again = buildContext();
  const {node: blurBtn} = makeNode('button', 'skill-slot-remove');
  again.__btn = blurBtn;
  vm.runInContext(`
    var __removed2 = 0;
    attachTwoStepRemove(__btn, 'demo-skill', async () => { __removed2 += 1; });
  `, again);
  await blurBtn.onclick();
  blurBtn.onblur();
  assert.equal(again.__removed2, 0, '失焦后复位，后续单击不会误删');
  assert.ok(!blurBtn.classList.contains('is-armed'), '失焦后确认态清除');

  console.log('SKILL_DROP_SLOT_OK: 卡片即槽位 / 恒等尺寸 / 开关 / 两段式删除 / 单卡拖入与替换');
}

run().catch((error) => { console.error(error); process.exitCode = 1; });
