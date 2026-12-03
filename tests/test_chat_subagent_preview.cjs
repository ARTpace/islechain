// 子代理会话预览：纯逻辑断言（DOM 部分走真机验收）
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const ctx = {window: {}, setTimeout, clearTimeout};
vm.runInNewContext(fs.readFileSync('static/modules/chat-subagent-preview.js', 'utf8'), ctx);
const api = ctx.window.ChatSubagentPreview;

assert.equal(typeof api.open, 'function');
assert.equal(typeof api.close, 'function');
assert.equal(api.isOpen(), false);

// 状态文案中文兜底，未知状态原样返回而不是「未知」
assert.equal(api._statusText('running'), '执行中');
assert.equal(api._statusText('done'), '已完成');
assert.equal(api._statusText('review_failed'), '未通过验收');
assert.equal(api._statusText('weird'), 'weird');
assert.equal(api._statusText(''), '未知');

// 缺 runId / stepId 不打开，避免半截抽屉
assert.equal(api.open({}), false);
assert.equal(api.open({runId: 'r1'}), false);
assert.equal(api.open({stepId: 's1'}), false);
assert.equal(api.isOpen(), false);

// close 在没有打开过时也不抛
api.close();
assert.equal(api.isOpen(), false);
