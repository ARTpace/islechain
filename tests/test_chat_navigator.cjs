// 画布对话查找条的纯逻辑测试：只加载模块，不需要浏览器与服务。
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const ctx = {window: {}};
vm.runInNewContext(fs.readFileSync('static/modules/chat-navigator.js', 'utf8'), ctx);
const api = ctx.window.ChatNavigator;

assert.equal(typeof api.scan, 'function');
assert.equal(typeof api.mount, 'function');

// vm 里的对象来自另一个 realm，用结构比较而不是引用比较
const same = (actual, expected, label) => assert.equal(JSON.stringify(actual), JSON.stringify(expected), label);

// 空查询不返回任何命中，避免空框时满屏高亮
same(api.scan([{role: 'user', text: '任意内容'}], ''), {total: 0, items: []});
same(api.scan([{role: 'user', text: '任意内容'}], '   '), {total: 0, items: []});

// 大小写不敏感 + 一条消息多次命中
const messages = [
  {id: 'u1', role: 'user', text: '帮我把 Canvas 的连线检查一下，canvas 里有个断点'},
  {id: 'a1', role: 'assistant', text: '已检查 Canvas，问题在输出节点。'},
  {id: 'a2', role: 'assistant', text: '没有提到关键词的消息'},
  {id: 'a3', role: 'assistant', text: ''},
  {role: 'system', text: 'canvas 不该被统计'},
  null,
];
const result = api.scan(messages, 'canvas');
assert.equal(result.total, 3);
same(result.items.map(item => [item.id, item.count]), [['u1', 2], ['a1', 1]]);
assert.ok(result.items[0].snippet.includes('Canvas'));

// 中文与空白折叠：预览只留一行，超长截断
const cjk = api.scan([{id: 'u2', role: 'user', text: '先看\n\n  画布  再改画布'}], '画布');
assert.equal(cjk.total, 2);
assert.ok(!cjk.items[0].snippet.includes('\n'));
assert.ok(cjk.items[0].snippet.length <= 80);
const long = api.scan([{id: 'u4', role: 'user', text: '画布'.repeat(120)}], '画布');
assert.ok(long.items[0].snippet.length <= 80);

// 同一消息内相邻命中不合并
const adjacent = api.scan([{id: 'u3', role: 'user', text: 'aaaa'}], 'aa');
assert.equal(adjacent.total, 2);

// 没有 DOM 时不挂载，返回 null 而不是抛错
assert.equal(api.mount({panel: null, host: null}), null);
