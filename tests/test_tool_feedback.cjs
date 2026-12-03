const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = file => fs.readFileSync(file, 'utf8');
function declaration(html, name) {
    const match = html.match(new RegExp('^        function ' + name + '\\([^]*?^        \\}', 'm'));
    assert(match, name);
    return match[0];
}
for (const name of ['2dstyle', 'cgstyle', 'kuotu', 'rmbg', 'textmatting']) {
    const html = source('static/app/' + name + '.html');
    const attrs = new Map([['aria-label', '原始操作']]);
    const classes = new Set();
    const button = {
        innerHTML: '<svg></svg><span id="btnText">原始操作</span>', disabled: false,
        hasAttribute: key => attrs.has(key), getAttribute: key => attrs.get(key) ?? null,
        setAttribute: (key, value) => attrs.set(key, value), removeAttribute: key => attrs.delete(key),
        classList: {add: key => classes.add(key), remove: key => classes.delete(key)}
    };
    const context = vm.createContext({window: {}, mainGenBtn: button, uploadedImageName: 'input.png', isGenerating: false});
    vm.runInContext(source('static/modules/ui-kit.js'), context);
    context.UIKit = context.window.UIKit;
    vm.runInContext(declaration(html, 'setLoading') + '\n' + declaration(html, 'updateGenButtonState'), context);
    const original = button.innerHTML;
    context.isGenerating = true;
    context.setLoading(true);
    context.setLoading(true);
    assert.equal(attrs.get('aria-busy'), 'true', name);
    assert.equal(button.innerHTML, original, name + ': preserve icon and text nodes');
    context.updateGenButtonState();
    assert.equal(button.disabled, true, name + ': upload must not unlock a running task');
    context.uploadedImageName = null;
    context.updateGenButtonState();
    context.isGenerating = false;
    context.setLoading(false);
    assert.equal(button.disabled, true, name + ': cleared input stays disabled after completion');
    assert.equal(attrs.has('aria-busy'), false);
    assert.equal(attrs.get('aria-label'), '原始操作');
    assert.equal(button.innerHTML, original);
    context.uploadedImageName = 'next.png';
    context.updateGenButtonState();
    assert.equal(button.disabled, false, name + ': ready for retry');
}

const calls = [];
const context = vm.createContext({UIKit: {
    toast: (msg, opts) => { const el = {close() { calls.push('closed'); }}; calls.push({msg, ...opts}); return el; },
    confirm: opts => { calls.push(opts); return Promise.resolve(false); }
}});
const video = source('static/app/litevideo.html');
vm.runInContext(video.slice(video.indexOf('function showToast(msg, type)'), video.indexOf('// 整条多片段生成时')), context);
context.showToast('成功', 'success');
assert.equal(calls.at(-1).type, 'ok');
const result = context.showConfirmDialog({message: '继续？', okText: '开启并生成', cancelText: '直接生成'});
assert.equal(calls.at(-1).body, '继续？');
assert.equal(calls.at(-1).cancelText, '直接生成');
const wildcard = source('static/setting/wildcard-settings.html');
const start = wildcard.indexOf('    let activeToast;');
vm.runInContext(wildcard.slice(start, wildcard.indexOf('\n    const auth', start)) + '\nglobalThis.notify = toast;', context);
context.notify('第一次', 'success', 1800);
context.notify('第二次', 'error');
assert.equal(calls.at(-2), 'closed', 'replacement closes the preceding notification');
assert.equal(calls.at(-1).type, 'error');
assert.equal(calls.at(-1).timeout, 2200);
result.then(value => { assert.equal(value, false); console.log('Tool feedback: 5 button lifecycles, toast replacement and confirmation mapping passed'); });
