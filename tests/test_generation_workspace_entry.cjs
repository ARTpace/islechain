const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const legacy = fs.readFileSync('static/app/zimage.html', 'utf8');
const script = legacy.match(/<script>([\s\S]*?)<\/script>/)[1];
for (const [search, hash] of [['', ''], ['?chat=1&v=123', '#message-42'], ['?canvasComposer=1', '#preview']]) {
  let target;
  vm.runInNewContext(script, {location: {search, hash, replace(url) { target = url; }}});
  assert.equal(target, '/static/app/generation-workspace.html' + search + hash);
}
assert.ok(fs.existsSync('static/app/generation-workspace.html'));
for (const [path, expected] of [
  ['static/gpt-chat.html', 'assistant=1'],
  ['static/setting/gpt-chat.html', 'assistant=1'],
  ['static/app/studio-chat.html', 'chat=1'],
  ['static/app/chat-gen.html', 'legacy_chat_history=1'],
]) {
  const html = fs.readFileSync(path, 'utf8');
  let target;
  const location = {origin:'http://localhost', search:'?v=123&chat=0', hash:'#message-42',
    replace(url) { target = url; }};
  vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], {location, URL, URLSearchParams});
  assert.equal(target.pathname, '/static/app/generation-workspace.html');
  assert.equal(target.searchParams.get('chat'), '1');
  assert.equal(target.searchParams.get('v'), '123');
  assert.equal(target.hash, '#message-42');
  assert.ok(target.search.includes(expected));
  assert.doesNotMatch(html, /fetch\(|\/api\//);
}
const controller = fs.readFileSync('static/app/workspace/chat-controller.js', 'utf8');
const restore = controller.slice(controller.indexOf('function restoreLegacyImageChat()'),
  controller.indexOf('async function restoreChat()'));
let rendered;
const history = [
  {role:'user', text:'旧提示词', refs:['/input/ref.png']},
  {role:'assistant', images:['/output/result.png', 'javascript:ignored']},
  {role:'assistant', pending:true},
];
const restored = vm.runInNewContext(restore + '\nrestoreLegacyImageChat()', {
  textAssistant:false, URLSearchParams, location:{search:'?legacy_chat_history=1'},
  localStorage:{getItem(key) {
    if (key === 'xy_auth_user') return '{"username":"alice"}';
    assert.equal(key, 'chat_gen_thread:alice');
    return JSON.stringify(history);
  }},
  renderSavedMessages(messages) { rendered = messages; },
});
assert.ok(restored);
assert.equal(rendered[0].content, '旧提示词');
assert.equal(rendered[0].attachments[0].url, '/input/ref.png');
assert.equal(rendered[1].image_urls.join(','), '/output/result.png');
assert.equal(rendered[2].generation_error, '生成已中断');
console.log('Generation workspace entry compatibility passed');
