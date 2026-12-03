const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('static/index.html', 'utf8');
const sent = [], loads = [];
const frame = {dataset: {}, contentDocument: {}, classList: {add() {}}, getAttribute: () => 'loaded',
    contentWindow: {postMessage: message => sent.push(message)}, addEventListener: (type, callback) => loads.push(callback)};
let theme = 'dark', token = 'test';
const context = {
    window: {StudioTheme: {get: () => theme}}, AuthManager: {getAuthToken: () => token},
    document: {getElementById: id => id === 'frame-asset-manager' ? frame : null, querySelectorAll: () => []},
    switchUI() {}, closeAssetFlyout() {}, encodeURIComponent
};
vm.createContext(context);
vm.runInContext(html.slice(html.indexOf('        const frameThemeState'), html.indexOf('        function broadcastTheme')), context);
context.syncThemeToFrame(frame); context.syncThemeToFrame(frame);
assert.equal(sent.length, 2, 'cached tool receives appearance only once');
theme = 'light'; context.syncThemeToFrame(frame);
assert.equal(sent.length, 3, 'changed theme is delivered');
frame.contentDocument = {}; context.syncThemeToFrame(frame);
assert.equal(sent.length, 5, 'reloaded document receives theme and look');
context.syncAuthToFrame(frame); context.syncAuthToFrame(frame);
assert.equal(sent.length, 6);
token = 'changed'; context.syncAuthToFrame(frame);
assert.equal(sent.length, 7, 'credential changes must still propagate');
vm.runInContext(html.slice(html.indexOf('        function switchAssetTab('), html.indexOf('        // 人设库：')), context);
context.switchAssetTab(null, 'prompts');
context.switchAssetTab(null, 'workflows');
context.switchAssetTab(null, 'canvas-assets');
assert.equal(loads.length, 1, 'rapid navigation binds one load callback');
sent.length = 0; loads[0]();
assert.equal(sent.length, 1);
assert.equal(sent[0].tab, 'canvas-assets', 'only latest requested view survives load');
loads[0]();
assert.equal(sent[1].tab, 'canvas-assets', 'later reload retains selection');

const asset = fs.readFileSync('static/js/asset-manager.js', 'utf8');
let renders = 0;
const state = {ASSET_TABS: ['prompts', 'workflows', 'canvas-assets'], activeTab: 'prompts', promptContentKind: '',
    assetLibraries: () => [{id: 'default'}], root: {childElementCount: 1},
    assetDialogId: '', promptDialogId: '', promptCreateMode: false, promptEditMode: false, pendingBatchDelete: '',
    render: () => renders++};
for (const key of ['selectedAssetIds','selectedWorkflowIds','selectedPromptIds','selectedLocalIds','selectedLocalUploadIds','selectedCanvasAssetIds']) state[key] = new Set();
vm.createContext(state);
vm.runInContext(asset.slice(asset.indexOf('function applyAssetTab('), asset.indexOf('// 提示词库「素材」')), state);
state.applyAssetTab('prompts');
assert.equal(renders, 0, 'current view must not rebuild');
state.applyAssetTab('workflows'); state.applyAssetTab('workflows');
assert.equal(renders, 1);
state.applyAssetTab('assets');
assert.equal(renders, 2);
assert.equal(state.promptContentKind, 'media:default');
state.applyAssetTab('prompts');
assert.equal(renders, 3, 'different content within same tab still switches');
console.log('Cached theme/auth, rapid navigation, reload and view render checks passed');
