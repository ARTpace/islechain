// 角色技能装备面板的纯逻辑测试：只跑模块，不用浏览器。
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
// vm 里的数组来自另一个 realm，原型不同，统一按 JSON 结构比较
const same = (a, b) => assert.equal(JSON.stringify(a), JSON.stringify(b));

const ctx = {window: {}};
vm.runInNewContext(fs.readFileSync('static/modules/persona-skill-loadout.js', 'utf8'), ctx);
const api = ctx.window.PersonaSkillLoadout;

const skills = [
  {name: 'studio-code-review', displayName: '代码审查', description: '检查改动的风险', icon: 'shield', affinity: '程序与技术美术', slot: 'persona'},
  {name: 'studio-dev-story', displayName: '开发手记', description: '记录契约', icon: 'book', affinity: '项目与测试', slot: 'persona'},
  {name: 'scene-production', displayName: '场景生产', description: '搭场景', icon: 'cube', affinity: '场景与美术', slot: 'persona'},
  {name: 'anima', displayName: '动漫二次元', description: '历史 prompt 技能', icon: 'brush', affinity: '图像与提示词', slot: 'prompt'},
];
const persona = {name: '砚秋', skill_bindings: [
  {skill: 'studio-code-review', mode: 'pin', enabled: true, keywords: []},
  {skill: 'studio-dev-story', mode: 'keyword', enabled: true, keywords: ['验收']},
  {skill: 'scene-production', mode: 'auto', enabled: true, keywords: []},
  {skill: 'anima', mode: 'pin', enabled: true, keywords: []},
  {skill: 'studio-quick-design', mode: 'pin', enabled: false, keywords: []},
]};

// 分组：关掉的、提示词槽的都不当作技能装备
const groups = api.equipped(persona, skills);
same(groups.pin.map(x => x.skill), ['studio-code-review']);
same(groups.keyword.map(x => x.skill), ['studio-dev-story']);
same(groups.auto.map(x => x.skill), ['scene-production']);
assert.equal(groups.pin.length + groups.keyword.length + groups.auto.length, 3);
console.log('equipped grouping: ok');

// 渲染：装备槽、卡片徽章都在；旧风格折叠条与 prompt 技能都不出现
const html = api.render(persona, skills, {category: '', query: ''});
for (const part of ['装备槽', '已有能力', '技能库', 'psl-slot-filled',
  'psl-keyword', 'psl-auto', '指定', '触发', '常驻']) {
  assert.ok(html.includes(part), `missing ${part}`);
}
assert.ok(!html.includes('data-skill-card="anima"'), 'prompt slot leaked into library');
assert.ok(!html.includes('data-skill-style-toggle'), 'legacy style bar must stay gone');
assert.ok(!html.includes('提示词风格'), 'legacy style label must stay gone');
assert.ok(html.includes('data-skill-remove="studio-code-review"'), 'pin slot has no remove button');
console.log('render structure: ok');

// XSS：技能名/描述里的尖括号必须转义
const evil = api.render({name: '<img>', skill_bindings: []}, [
  {name: 'x', displayName: '<script>alert(1)</script>', description: '" onmouseover="x', slot: 'persona'},
], {});
assert.ok(!evil.includes('<script>'));
assert.ok(evil.includes('&lt;script&gt;'));
assert.ok(!evil.includes('onmouseover="x'));
console.log('escaping: ok');

// 关键词自动生成：展示名 + id 词根，不为空也不超过上限
const words = api.keywordsFor(skills[2]);
assert.ok(words.includes('场景生产'));
assert.ok(words.includes('场景'));
assert.ok(words.includes('scene'));
assert.ok(words.length <= 6);
console.log('keywords: ok');

// 指定 → 卸下 → 触发：其它技能原样保留
const afterPin = api.toggleBinding(persona, 'scene-production', 'pin', skills);
assert.equal(afterPin.find(r => r.skill === 'scene-production').mode, 'pin');
assert.equal(afterPin.length, 5); // 关掉的那条也保留
assert.equal(persona.skill_bindings.length, 5); // 不改入参
const afterUnpin = api.toggleBinding({skill_bindings: afterPin}, 'scene-production', 'pin', skills);
assert.ok(!afterUnpin.some(r => r.skill === 'scene-production'));
const afterCue = api.toggleBinding(persona, 'scene-production', 'keyword', skills);
const cue = afterCue.find(r => r.skill === 'scene-production');
assert.equal(cue.mode, 'keyword');
assert.ok(cue.keywords.includes('场景'));
assert.ok(cue.keywords.includes('scene'));
console.log('toggle binding: ok');

console.log('persona skill loadout: ok');
