const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const read = file => fs.readFileSync(file, 'utf8');
const timers = new Map();
let timerId = 0;
const context = vm.createContext({window:{}, setTimeout: fn => { timers.set(++timerId, fn); return timerId; }, clearTimeout: id => timers.delete(id)});
vm.runInContext(read('static/modules/lora-active-bar.js'), context);
const classes = () => { const values = new Set(); return {add:v=>values.add(v), remove:v=>values.delete(v), has:v=>values.has(v)}; };
function root() {
    const listeners = new Map(), badge = {classList:classes()};
    const card = {dataset:{loraIndex:'0'}, classList:classes(), querySelector:()=>badge};
    return {innerHTML:'', listeners, badge, card,
        addEventListener:(type,fn)=>{assert(!listeners.has(type), 'no duplicate bindings');listeners.set(type,fn);},
        removeEventListener:(type,fn)=>{assert.equal(listeners.get(type),fn);listeners.delete(type);},
        querySelector:()=>card, contains:()=>true};
}
const a = root(), b = root(), edits = [];
const opts = {preview:item=>item.preview, onStrength:(...args)=>edits.push(args), onRemove:i=>edits.push(['remove',i]), onToggle:i=>edits.push(['toggle',i])};
const view = context.window.LoraActiveBar.create(a, opts);
view.render([{name:'folder/<test>".safetensors',strength:0,disabled:true,preview:'/x?a=1&b=2'}]);
assert(a.innerHTML.includes('value="0.00"'), 'zero strength remains zero');
assert(a.innerHTML.includes('&lt;test&gt;&quot;'), 'names escaped');
assert(a.innerHTML.includes('/x?a=1&amp;b=2'), 'preview escaped');
assert(a.innerHTML.includes('aria-pressed="false"'));
assert(!a.innerHTML.includes('onclick='), 'no per-card inline handlers');
const slider = {value:'1.25', matches:s=>s==='.lac-slider', closest:()=>a.card};
a.listeners.get('input')({target:slider});
assert.deepEqual(edits.at(-1), [0,1.25]);
assert.equal(a.badge.textContent,'1.25');
assert(a.card.classList.has('lac-dragging'));
a.listeners.get('change')({target:slider});
assert.equal(timers.size,1);
const other = context.window.LoraActiveBar.create(b, opts);
other.render([{name:'other',strength:0.5}]);
assert.equal(timers.size,1,'instances have independent timers');
view.render([{name:'replacement'}]);
assert.equal(timers.size,0,'rerender clears stale timers before indices change');
const click = action => a.listeners.get('click')({target:{closest:()=>({dataset:{loraAction:action},closest:()=>a.card})}});
click('toggle'); click('remove');
assert.deepEqual(edits.slice(-2),[['toggle',0],['remove',0]]);
const fresh = context.window.LoraActiveBar.create(a, opts);
view.destroy(); // Disposing a replaced handle must not destroy the new instance.
assert.equal(a.listeners.size,7,'reinitialization replaces old listeners');
fresh.render([]); assert.equal(a.innerHTML,'');
fresh.destroy(); assert.equal(a.listeners.size,0);
other.destroy();

const focusedRoot = root();
let restored = 0;
const focusButton = {dataset:{loraAction:'toggle'}, closest:()=>focusedRoot.card, focus:()=>restored++};
focusedRoot.ownerDocument = {activeElement:focusButton};
focusedRoot.card.querySelector = () => focusButton;
const focusView = context.window.LoraActiveBar.create(focusedRoot, opts);
focusView.render([{name:'focus'}]);
assert.equal(restored,1,'rerender restores focus to the corresponding action');
focusedRoot.hasAttribute=()=>false;
focusedRoot.setAttribute=(key,value)=>{assert.equal(key,'tabindex');assert.equal(value,'-1');};
focusedRoot.focus=()=>restored++;
focusView.render([]);
assert.equal(restored,2,'empty list provides a focus destination');
focusView.destroy();

// Execute the actual page adapters: state/persistence must remain with each owner.
let config, saved=0, renders=0, draft=0, selected;
const elements = Object.fromEntries(['loraActiveBar','loraEmpty','loraStack','refLoraCount','refCount'].map(id=>[id,{style:{}}]));
const scope = vm.createContext({window:{}, document:{getElementById:id=>elements[id]},
    LoraActiveBar:{create:(root,options)=>{config=options;return {render:()=>renders++};}},
    loraState:{active:[{name:'test',strength:0}],loraMap:{}}, saveLoraConfig:()=>saved++,
    currentLoras:[{name:'video',strength:0.8}],refImages:[{}],refVideos:[],refAudios:[],
    selectedSegId:'segment-1',getSegment:()=>selected, scheduleSaveDraft:()=>draft++,
    syncLorasToSegment:()=>{},loraVideoAdd:()=>{},updateLoraSwitcherVisibility:()=>{}});
const workspace=require('./helpers/workspace-source.cjs').readWorkspace();
const start=workspace.indexOf('            var loraActiveView;');
vm.runInContext(workspace.slice(start,workspace.indexOf('            // 初始化时渲染一次',start))+'\nglobalThis.renderLoraActiveBar=window.renderLoraActiveBar;',scope);
scope.window.renderLoraActiveBar(); config.onStrength(0,0);
assert.equal(scope.loraState.active[0].strength,0);assert.equal(saved,1);
config.onToggle(0);assert.equal(scope.loraState.active[0].disabled,true);
config.onRemove(0);assert.equal(scope.loraState.active.length,0);
assert.equal(elements.loraActiveBar.style.display,'none');
const video=read('static/app/litevideo.html');
const vstart=video.indexOf('var loraActiveView;');
scope.loraActiveView=undefined; // Different documents do not share the workspace view instance.
vm.runInContext(video.slice(vstart,video.indexOf('// ============= LTX LoRA 注入',vstart)),scope);
selected={};scope.renderLoraActiveBar();config.onStrength(0,1.5);
assert.equal(selected.loras[0].strength,1.5);assert.equal(draft,1);
assert.equal(elements.refCount.textContent,2);
config.onRemove(0);assert.equal(scope.currentLoras.length,0);assert.equal(selected.loras.length,0);
assert.equal(elements.loraStack.style.display,'none');assert.equal(draft,2);
assert(renders>0);
console.log('LoRA cards: zero strength, escaping, actions, isolated lifecycle and both page persistence adapters passed');
