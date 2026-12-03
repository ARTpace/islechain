/* 角色详情「装备 / 档案 / 记忆」三个页签：沿用技能区的设计语言与交互。
 *
 * 无浏览器环境下用 vm 跑纯函数，其余用源码静态断言守住精简文案、
 * 恒等卡片尺寸、单行省略、开关与两段式删除，以及详情页按钮脱离文档树时不崩。
 */
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const PAGE_SOURCE = fs.readFileSync('static/app/skill-library.html', 'utf8');

function extractFunction(source, name) {
  const hit = source.indexOf(`function ${name}(`);
  assert.ok(hit >= 0, `找不到 ${name}`);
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

// 1. 装备槽：默认 4 格，装多了自动扩槽且永远留一个空位
const countCtx = vm.createContext({Math});
vm.runInContext(extractFunction(PAGE_SOURCE, 'equipmentSlotCount'), countCtx);
vm.runInContext(extractConst(PAGE_SOURCE, 'EQUIPMENT_SLOTS'), countCtx);
assert.equal(vm.runInContext('EQUIPMENT_SLOTS', countCtx), 4, '默认槽数写在配置缝里');
assert.equal(vm.runInContext('equipmentSlotCount({tools: []})', countCtx), 4, '空角色也有 4 张卡片槽');
assert.equal(vm.runInContext('equipmentSlotCount({tools: [1,2,3,4,5]})', countCtx), 6, '装满后扩槽并留空位');

// 2. 空槽工厂：技能区与装备区共用，卡片上只留短文案，完整说明挂 title
const slotCtx = vm.createContext({
  document: {createElement: () => ({})},
  ICONS: {plus: '<svg>+</svg>'},
});
vm.runInContext(extractFunction(PAGE_SOURCE, 'makeEmptySlot'), slotCtx);
const slot = vm.runInContext("makeEmptySlot('空槽', '点击添加', '挑选能力包')", slotCtx);
assert.match(slot.className, /compact-skill skill-slot is-empty/, '空槽复用技能卡片样式');
assert.match(slot.innerHTML, /空槽|点击添加/, '空槽只显示极短文案');
assert.equal(slot.type, 'button', '空槽本身可点击');
assert.equal(slot.title, '挑选能力包', '完整说明挂 title，不占卡片空间');

// 3. 装备页：卡片即槽位，孤立 + 框与旧卡片下线，能加能删
assert.match(PAGE_SOURCE, /\.equipment-grid \{[^}]*grid-auto-rows:72px/, '装备网格与技能区同款固定行高');
assert.match(PAGE_SOURCE, /makeEmptySlot\('空槽', '点击添加'/, '装备空槽用统一工厂');
assert.ok(!/equipment-add|equipment-tile/.test(PAGE_SOURCE), '孤立的小 + 框与旧装备卡片已移除');
assert.match(PAGE_SOURCE, /compact-skill skill-slot equipment-card/, '已装装备复用技能卡片骨架');
assert.match(PAGE_SOURCE, /name\.title = tool\.name/, '装备名完整内容挂 title');
assert.match(PAGE_SOURCE, /tool\.ok \? '已装' : '未装'/, '状态词精简');
assert.match(PAGE_SOURCE, /skill-slot-remove/, '装备移除也走两段式删除');
assert.match(PAGE_SOURCE, /raw\.server_ids = .*filter/, '移除会从角色配置摘掉能力包 id');

// 4. 档案页：名称在标题栏改，简介/分类/标签由 AI 生成，不再逐项输入
assert.match(PAGE_SOURCE, /function editHeroName\(p, title\)/, '名称就地编辑集中在 editHeroName');
assert.match(PAGE_SOURCE, /title\.onclick = \(\) => editHeroName\(p, title\)/, '标题栏点击即改名');
assert.match(PAGE_SOURCE, /hero-name-input/, '编辑态是标题同尺寸的输入框');
assert.ok(!/renderProfileTab|sheetField\(/.test(PAGE_SOURCE), '名称/分类/简介/标签的输入卡片已下线');
assert.match(PAGE_SOURCE, /AI 按角色指令生成/, '概览标明内容由 AI 推导');
assert.match(PAGE_SOURCE, /role-auto-intro/, '简介只做两行展示');
assert.match(PAGE_SOURCE, /role-auto-cat/, '分类以胶囊显示');
assert.match(PAGE_SOURCE, /role-auto-tag/, '标签以胶囊显示');
assert.match(PAGE_SOURCE, /cell\.textContent = value \|\| '—'/, '空值用极短符号');
assert.match(PAGE_SOURCE, /cell\.title = value \|\| '尚未生成'/, '完整值挂 title');

// 5. 记忆页：文案精简、checkbox 换开关、按钮右对齐、空态提示
assert.match(PAGE_SOURCE, /placeholder="写点要记住的"/, '记忆输入提示压短');
assert.match(PAGE_SOURCE, /placeholder="写点要一直记住的"/, '便笺提示压短');
assert.ok(!/输入希望角色记住的内容|写点它该一直记着的事/.test(PAGE_SOURCE), '长提示已下线');
assert.match(PAGE_SOURCE, /organize\.textContent = '合并'/, '合并按钮短文案');
assert.match(PAGE_SOURCE, /summarize\.textContent = '总结'/, '总结按钮短文案');
assert.match(PAGE_SOURCE, /autoText\.textContent = '自动记'/, '自动记短文案');
assert.match(PAGE_SOURCE, /autoBox\.className = 'ui-switch'/, '自动记复用技能区开关样式');
assert.match(PAGE_SOURCE, /autoBox\.setAttribute\('role', 'switch'\)/, '开关语义完整');
assert.ok(!/autoBox\.type = 'checkbox'/.test(PAGE_SOURCE), '旧 checkbox 已移除');
assert.match(PAGE_SOURCE, /\.mini-form > \.btn \{ justify-self:end/, '保存按钮不再撑满整行');
assert.match(PAGE_SOURCE, /empty\.textContent = '暂无记忆'/, '空列表给一句短提示');
assert.match(PAGE_SOURCE, /\.mini-empty/, '空态有对应样式');

// 6. 交互流程：去掉系统确认框，破坏性操作一律两段式
assert.ok(!/if \(!confirm\('合并内容/.test(PAGE_SOURCE), '无损合并不再弹确认框');
assert.ok(!/window\.confirm\('删除这条记忆/.test(PAGE_SOURCE), '记忆删除不再弹系统确认框');
assert.match(PAGE_SOURCE, /del\.textContent = '确认删除'/, '第一下进入确认态');
assert.match(PAGE_SOURCE, /del\.onblur = \(\) => \{ if \(armed\) disarm\(\); \}/, '失焦自动复位');
assert.match(PAGE_SOURCE, /\.memory-remove\.is-armed/, '确认态有危险色');

// 7. 便笺：长说明挂 title，只留一行极短保存状态
assert.ok(!/class="desk-hint"/.test(PAGE_SOURCE), '书桌便笺的长说明段落已移除');
assert.match(PAGE_SOURCE, /<h3 title="角色在对话和任务里能看到/, '便笺说明改挂 title');
assert.match(PAGE_SOURCE, /status\.textContent = '已保存 '/, '标题右侧只留保存状态');
assert.match(PAGE_SOURCE, /\.desk-status:empty \{ display:none/, '无状态时不占空间');

// 8. 顶栏整合：返回 / 启用并入 hero 行，两个都是纯图标按钮
assert.match(PAGE_SOURCE, /topbar\.hidden = isDetail/, '详情页收掉整行顶栏');
assert.match(PAGE_SOURCE, /function syncDetailActions/, '启用按钮状态集中在一处');
assert.match(PAGE_SOURCE, /primary\.className = 'btn btn-primary btn-icon detail-action'/, '启用改成纯图标按钮');
assert.match(PAGE_SOURCE, /hero\.querySelector\('\.detail-actions'\)\.append\(primary\)/, '启用挪进 hero 图标组');
assert.match(PAGE_SOURCE, /back\.classList\.add\('detail-action'\)/, '返回按钮同样图标化');
assert.match(PAGE_SOURCE, /topActions\.append\(primary\)/, '离开详情页按钮自动归位顶栏');
assert.match(PAGE_SOURCE, /\.detail-actions \{ display:flex/, 'hero 图标组有布局');

// 9. 内容区：自动档案（右边内嵌风格雷达）+ 角色指令 + 角色规则，两块参数都常驻展开
const setupSrc = extractFunction(PAGE_SOURCE, 'renderSetup');
assert.equal((setupSrc.match(/createElement\('details'\)/g) || []).length, 0, '档案页不再有折叠项');
assert.equal((setupSrc.match(/createElement\('textarea'\)/g) || []).length, 2, '只剩角色指令与角色规则两个参数框');
assert.match(setupSrc, /area\.value = String\(p\.standards \|\| ''\) \+ String\(p\.acceptance \|\| ''\)/, '两个旧字段拼接显示');
assert.match(setupSrc, /p\.standards = text\.slice\(0, 4000\)/, '合并文本按单字段上限切回，不改后端契约');
assert.match(setupSrc, /role-style/, '风格雷达放进自动档案右侧');
assert.match(setupSrc, /renderStyleRadar\(/, '风格改用雷达控件，不再是一行行滑条');
assert.match(setupSrc, /\[data-traits-ai\]/, '权重可交给 AI 生成');
assert.ok(!/工作风格|renderStyleTab/.test(PAGE_SOURCE), '旧滑条面板已下线');
assert.match(PAGE_SOURCE, /function renderStyleRadar\(/, '雷达自绘 + 拖动');
assert.match(PAGE_SOURCE, /p\.traits\[index\] = Math\.round\(Math\.max\(-1, Math\.min\(1, t\)\) \* 50 \+ 50\)/, '拖动按轴投影换算成 0-100');
assert.match(PAGE_SOURCE, /runProfileDigest\(p, ui, \{auto: true\}\)/, '改完指令立刻重算简介/分类/标签');
assert.match(PAGE_SOURCE, /runProfileDigest\(p, ui, \{auto: true, silent: true\}\)/, '首次进入缺简介时静默补齐');
assert.match(PAGE_SOURCE, /profile\/digest/, '走角色简介生成接口');
assert.ok(!/dossier-brief|yuan-chip|identityRow|renderPromptTab/.test(PAGE_SOURCE), '影子 UI 与死样式已清理');

// 10. 点卡片进详情：按钮先被移进尚未插入文档的 hero，getElementById 返回 null，
//     旧写法会在 primary.className 处抛 "Cannot set properties of null" 打不开页面。
const detailSrc = extractFunction(PAGE_SOURCE, 'renderDetail');
assert.match(detailSrc, /const primary = \$\('primaryAction'\)/, 'renderDetail 自己先取到按钮节点');
assert.match(detailSrc, /syncDetailActions\(p, primary\)/, '同步状态显式传节点，不依赖 DOM 插入时机');
assert.match(PAGE_SOURCE, /function syncDetailActions\(p, node\)/, 'syncDetailActions 支持传入节点');
assert.match(PAGE_SOURCE, /const primary = node \|\| \$\('primaryAction'\);\s*\n\s*if \(!primary\) return;/, '节点取不到时静默跳过');

const actionsCtx = vm.createContext({
  document: {getElementById: () => null}, // 按钮已脱离文档树
  $: () => null,
  ICONS: {check: '<svg>ok</svg>', sparkles: '<svg>spark</svg>'},
  localStorage: {setItem() {}},
  showToast() {},
  render() {},
  state: {activeId: ''},
  node: {className: '', innerHTML: '', title: '', setAttribute(key, value) { this[key] = value; }},
});
vm.runInContext(extractFunction(PAGE_SOURCE, 'syncDetailActions'), actionsCtx);
vm.runInContext("syncDetailActions({id:'p1', name:'测试'}, node)", actionsCtx);
assert.match(actionsCtx.node.className, /btn-icon detail-action/, '脱离文档树时仍能图标化');
assert.equal(typeof actionsCtx.node.onclick, 'function', '启用事件仍然绑定');
assert.doesNotThrow(
  () => vm.runInContext("syncDetailActions({id:'p1'})", actionsCtx),
  '取不到节点时静默跳过，不再阻塞详情页渲染',
);

console.log('DETAIL_TABS_OK: 装备卡片即槽位 / 档案单行不折叠 / 顶栏图标整合 / 记忆开关与两段式 / 详情按钮脱离文档树不崩');
