// 角色视觉注入的纯逻辑测试：只跑 modules/persona-visual-plan.js，不需要浏览器与服务。
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
// vm 里创建的对象来自另一个 realm，原型不同，用结构比较而不是引用比较
const same = (actual, expected, label) => assert.equal(JSON.stringify(actual), JSON.stringify(expected), label);

const ctx = {window: {}};
vm.runInNewContext(fs.readFileSync('static/modules/persona-visual-plan.js', 'utf8'), ctx);
const api = ctx.window.PersonaVisualPlan;

const strictVisual = {
  active: true,
  visual: {image_prompt: 'silver hair, red eyes', negative: 'hat, lowres', strength: 'strict',
    loras: [{name: 'chara_silver', strength: 0.8}]},
  refs: [{url: 'data:image/png;base64,AAA', name: '角色参考1'}],
};

// 没配形象 / 关闭 / 建议模式：都不动参数
for (const [visual, options] of [[null, {}], [strictVisual, {off: true}],
  [{...strictVisual, visual: {...strictVisual.visual, strength: 'soft'}}, {}],
  [{...strictVisual, active: false}, {}]]) {
  const plan = api.plan('a girl', [{url: 'u1'}], visual, options);
  assert.equal(plan.prompt, 'a girl');
  assert.equal(plan.negative, '');
  same(plan.loras, []);
  same(plan.applied, []);
  same(plan.refs, [{url: 'u1'}]);
}

// 关键回归：配了形象但这一轮没点名 → 风景就是风景，角色不入画
const asked = {character: '砚秋', userText: '画一下砚秋站在古桥上'};
for (const [prompt, options] of [
  ['foggy valley, old stone bridge, matte painting', {character: '砚秋', userText: '晨雾山谷，古桥村落，体积光压山脊'}],
  ['a girl standing', {}],                                  // 老调用方没传名字/原话
  ['a girl standing', {userText: '画一个女孩站在桥上'}],      // 泛词不算点名
]) {
  const plan = api.plan(prompt, [{url: 'u1'}], strictVisual, options);
  assert.equal(plan.prompt, prompt);
  assert.equal(plan.negative, '');
  same(plan.loras, []);
  same(plan.applied, []);
  same(plan.refs, [{url: 'u1'}]);
}

// 点名判定：角色名或强信号词
for (const [text, name, want] of [
  ['画一下砚秋站在古桥上', '砚秋', true],
  ['来张她的立绘', '', true],
  ['这个角色换成战斗姿态', '', true],
  ['晨雾山谷，古桥村落', '砚秋', false],
  ['draw her on the bridge', '砚秋', false],
  ['', '砚秋', false],
]) {
  assert.equal(api.wantsCharacter(text, name), want, `wantsCharacter(${text})`);
}

// 严格模式：前缀、负面、LoRA、参考图全部并入
const plan = api.plan('a girl standing', [{url: 'u1', name: '自己的图'}], strictVisual, asked);
assert.equal(plan.prompt, 'silver hair, red eyes, a girl standing');
assert.equal(plan.negative, 'hat, lowres');
same(plan.loras, [{name: 'chara_silver', strength: 0.8}]);
same(plan.refs.map(ref => ref.url), ['u1', 'data:image/png;base64,AAA']);
assert.ok(plan.applied.includes('形象锚定'));
assert.ok(plan.applied.includes('负面词'));
assert.ok(plan.applied.includes('LoRA ×1'));
assert.ok(plan.applied.includes('参考图 ×1'));

// 已有前缀不重复；参考图重复不再追加；上限 3 张
const again = api.plan('silver hair, red eyes, smile', [{url: 'data:image/png;base64,AAA'}], strictVisual, asked);
assert.equal(again.prompt, 'silver hair, red eyes, smile');
assert.ok(!again.applied.includes('形象锚定'));
assert.equal(again.refs.length, 1);
assert.ok(!again.applied.includes('参考图 ×1'));

const many = api.plan('x', [{url: 'u1'}, {url: 'u2'}, {url: 'u3'}], strictVisual, asked);
same(many.refs.map(ref => ref.url), ['u1', 'u2', 'u3']);

// 空提示词只留形象前缀，不产生逗号开头
assert.equal(api.plan('', [], strictVisual, asked).prompt, 'silver hair, red eyes');

// 负面词合并：去重、保持顺序、中英文逗号都认
assert.equal(api.mergeNegative('lowres，hat', 'hat, bad hands'), 'lowres, hat, bad hands');
assert.equal(api.mergeNegative('', 'hat'), 'hat');
assert.equal(api.mergeNegative('a', ''), 'a');

// LoRA 合并：同名按小写覆盖，用户在前的顺序保留，新名字追加
same(
  api.mergeLoras([{name: 'A', strength: 1}, {name: 'b', strength: 1}], [{name: 'a', strength: 0.5}, {name: 'c', strength: 1}]),
  [{name: 'a', strength: 0.5}, {name: 'b', strength: 1}, {name: 'c', strength: 1}]);
same(api.mergeLoras(null, null), []);

console.log('persona visual plan: ok');
