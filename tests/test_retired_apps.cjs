const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync('static/index.html', 'utf8');
const start = html.indexOf('        window.FeatureModules = {');
const end = html.indexOf('        FeatureModules.ready =', start);
const context = {window: {}, localStorage: {getItem: () => null}};
vm.runInNewContext(html.slice(start, end), context);
const modules = context.window.FeatureModules;
modules.access = {visitor: false};
for (const id of ['tripo-studio', 'cgstyle', '2dstyle', 'promptgen', 'textmatting', 'yichuwuti']) {
    assert.equal(modules.isOn(id), false, 'retired saved selection must fall back');
    assert(!html.includes(`id="frame-${id}"`));
    assert(!html.includes(`data-module="${id}"`));
}
assert(modules.isOn('kuotu'));
console.log('Retired applications removed; outpainting remains available');
