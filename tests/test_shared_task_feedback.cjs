const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const read=p=>fs.readFileSync(p,'utf8');
function element(){const attrs=new Map(),classes=new Set(),listeners=new Set();return {style:{setProperty(k,v){this[k]=v;}},dataset:{},hidden:true,value:'0',min:'0',max:'10',
    classList:{add:v=>classes.add(v),remove:v=>classes.delete(v),contains:v=>classes.has(v)},
    setAttribute:(k,v)=>attrs.set(k,v),getAttribute:k=>attrs.get(k),removeAttribute:k=>attrs.delete(k),
    addEventListener:(type,fn)=>listeners.add(fn),removeEventListener:(type,fn)=>listeners.delete(fn),listeners};}
const ids=Object.fromEntries(['box','fill','pct','label','output'].map(id=>[id,element()]));
const context=vm.createContext({window:{},document:{getElementById:id=>ids[id]}});
vm.runInContext(read('static/modules/comfy-progress.js'),context);vm.runInContext(read('static/modules/ui-kit.js'),context);
for(const visibility of [undefined,'display','hidden']){
 const view=context.window.ComfyProgress.create({container:'box',fill:'fill',percent:'pct',status:'label'},{visibility});
 view.start();assert.equal(ids.fill.style.width,'0%');
 view.paint(150,'运行');assert.equal(ids.pct.textContent,'100%');assert.equal(ids.box.getAttribute('aria-valuenow'),'100');
 view.paint(NaN,'未知');assert.equal(ids.pct.textContent,'—');assert.equal(ids.box.getAttribute('aria-valuenow'),undefined);
 view.paint(-10,'低');assert.equal(ids.fill.style.width,'0%');
 view.fail('失败');assert.equal(ids.box.dataset.state,'error');assert.equal(ids.label.textContent,'失败');
 view.complete('成功');assert.equal(ids.box.dataset.state,'done');assert.equal(ids.pct.textContent,'100%');
 view.hide();if(visibility==='hidden')assert(ids.box.hidden);else if(visibility==='display')assert.equal(ids.box.style.display,'none');
 else assert(!ids.box.classList.contains('active'));
}
const input=element();let calls=0;
const first=context.window.UIKit.range(input,{output:'output',onInput:()=>calls++});
assert.equal(ids.output.textContent,'0');assert.equal(input.style['--p'],'0%');
input.max='0';first.sync();assert.equal(input.style['--p'],'0%','max zero must not become default 100');
input.max='2';input.value='1';first.sync();assert.equal(input.style['--p'],'50%','dynamic model constraints respected');
const second=context.window.UIKit.range(input,{output:'output',format:v=>v.toFixed(2)});
assert.equal(input.listeners.size,1,'rebind replaces old input handler');assert.equal(ids.output.textContent,'1.00');
first.destroy();assert.equal(input.listeners.size,1);second.destroy();assert.equal(input.listeners.size,0);
const tts=read('static/app/tts.html');
const before=tts.indexOf('updateProgress(i, batchCount'),request=tts.indexOf("fetch('/api/tts/generate'",before),after=tts.indexOf('updateProgress(i + 1, batchCount)',request);
assert(before<request&&after>request,'TTS only increments completed count after response');
const three=read('static/app/threeview.js');
assert(three.includes('if (completed) { completeProgress();'),'failure never completes progress');
assert(three.includes('clearTimeout(progressHideTimer)'),'new task cancels preceding hide timer');
const adapterScope=vm.createContext({ComfyProgress:context.window.ComfyProgress,UIKit:{busy(){}},mainGenBtn:{},uploadedImageName:'input',
    TVUI:{currentEngine:()=>({views:['front','side','back']})},currentBranch:1,clearTimeout(){},progressHideTimer:null,currentPromptId:'test'});
const start=three.indexOf('    const inlineProgress ='),end=three.indexOf("    window.addEventListener('DOMContentLoaded'",start);
vm.runInContext(three.slice(start,end),adapterScope);
adapterScope.startProgress();adapterScope.updateInline({status:'sampling',value:1,max:2});
adapterScope.updateInline({status:'executing'});adapterScope.completeProgress();adapterScope.hideProgress();
for(const name of ['tts','litevideo','threeview','rodin3d','gaoqingxiufu','watermark-removal','promptgen']){
 const html=read('static/app/'+name+'.html');
 for(const m of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)){
  if(/\bsrc\s*=|type=["'](?:application\/json|application\/ld\+json|module)/i.test(m[1]))continue;
  new vm.Script(m[2],{filename:name});
 }
}
for(const name of ['gaoqingxiufu','watermark-removal','promptgen']) {
 const html=read('static/app/'+name+'.html'),button=element();button.hasAttribute=k=>button.getAttribute(k)!==undefined;
 button.innerHTML='<svg></svg><span>原操作</span>';
 const env=vm.createContext({window:{},document:{},mainGenBtn:button,uploadedImageName:'input',uploadedImages:['input'],isGenerating:true,
    statusText:{},dotColor:{style:{}}});
 vm.runInContext(read('static/modules/ui-kit.js'),env);env.UIKit=env.window.UIKit;
 vm.runInContext(html.match(/^        function setLoading\([\s\S]*?^        \}/m)[0],env);
 env.setLoading(true);assert(button.disabled);assert.equal(button.innerHTML,'<svg></svg><span>原操作</span>');
 env.uploadedImageName=null;env.uploadedImages=[];env.setLoading(false);assert(button.disabled,'missing input stays disabled');
 env.uploadedImageName='next';env.uploadedImages=['next'];env.setLoading(false);assert.equal(button.disabled,false);
}
console.log('Task feedback: clamping/unknown/error/done, visibility, dynamic ranges, rebind/disposal, TTS counts, threeview state and 7 page syntax passed');
