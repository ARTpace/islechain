const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const read=p=>fs.readFileSync(p,'utf8');
const comfy=read('static/setting/comfyui-settings.html'), api=read('static/setting/api-settings.html');
function extract(source,name){const start=source.indexOf('        async function '+name+'(');const end=source.indexOf('\n        }',start)+10;assert(start>=0&&end>start);return source.slice(start,end);}
function response(data,ok=true){return {ok,json:async()=>data};}
(async()=>{
 const pending=new Map(),statuses=[];let renders=0;
 const scope=vm.createContext({selectedName:'',currentWorkflow:null,currentConfig:null,workflowRequestVersion:0,workflowLoading:false,workflowRunning:false,
    fetch:url=>new Promise(resolve=>pending.set(url,resolve)),renderList(){},setStatus:s=>statuses.push(s),tr:s=>s,console:{error(){}},
    defaultMiniCards:()=>({}),defaultMiniTestNodes:()=>[],previewImageUrls:{},previewValues:{},miniCards:{},isBuiltin:false,
    renderEditor:()=>renders++,renderPreview(){},setTimeout(){},URL:{revokeObjectURL(){}},graphFit(){}});
 vm.runInContext(extract(comfy,'selectWorkflow'),scope);
 const first=scope.selectWorkflow('a.json'),second=scope.selectWorkflow('b.json');
 pending.get('/api/workflows/b.json')(response({workflow:{id:'b'},config:{fields:[]}}));await second;
 assert.equal(scope.currentWorkflow.id,'b');assert.equal(scope.workflowLoading,false);
 pending.get('/api/workflows/a.json')(response({workflow:{id:'a'},config:{fields:[]}}));await first;
 assert.equal(scope.currentWorkflow.id,'b');assert.equal(renders,1,'stale workflow cannot replace current editor');
 const failed=scope.selectWorkflow('bad.json');assert.equal(scope.currentConfig,null,'loading cannot save preceding workflow under a new name');
 pending.get('/api/workflows/bad.json')(response({},false));await failed;
 assert.equal(scope.currentWorkflow,null);assert.equal(scope.workflowLoading,false);assert.equal(statuses.at(-1),'comfy.openFailed');
 let runResolve,submits=0,busy=[];
 Object.assign(scope,{selectedName:'b.json',currentConfig:{fields:[]},workflowLoading:false,workflowRunning:false,workspaceMode:'form',previewValues:{},runResult:null,
    document:{getElementById:()=>({})},UIKit:{busy:(el,value)=>busy.push(value),toast:()=>{throw Error('stale error must not notify current view');}},
    renderWorkspaceView(){},fetch:()=>{submits++;return new Promise(resolve=>runResolve=resolve);}});
 vm.runInContext(extract(comfy,'onRun'),scope);
 const run=scope.onRun();await scope.onRun();assert.equal(submits,1,'running workflow cannot submit twice');
 scope.workflowRequestVersion++;scope.selectedName='c.json';runResolve(response({images:['old.png']}));await run;
 assert.equal(scope.runResult,null);assert.equal(scope.workflowRunning,false);assert.deepEqual(busy,[true,false]);

 // Synthetic providers only; no real credentials or network.
 for(const name of ['performProbeAsync','performTestConnection','performFetchModels']){
  let current={id:'a'},finish;const effects=[];
  const env=vm.createContext({provider:()=>current,baseInput:{value:'https://example.invalid'},keyInput:{value:'synthetic'},
    document:{getElementById:()=>({})},UIKit:{busy(){},toast:()=>effects.push('toast')},syncEditor(){},showVerifyResult:()=>effects.push('feedback'),setStatus:()=>effects.push('status'),tr:s=>s,
    protocolInput:{value:'unchanged',dispatchEvent:()=>effects.push('protocol')},fetch:()=>new Promise(resolve=>finish=resolve)});
  vm.runInContext('function providerRequestIsCurrent(item,url,key){return provider()===item&&baseInput.value.trim()===url&&keyInput.value.trim()===key;}\n'+extract(api,name),env);
  const work=env[name]();const count=effects.length;current={id:'b'};
  finish(response({ok:true,all:['old'],total:1,message:'test',raw:{}}));await work;
  assert.equal(effects.length,count,name+': old result must not modify new provider view');
  assert.equal(env.protocolInput.value,'unchanged');
 }
 for(const source of [api,comfy])for(const m of source.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)){
  if(/\bsrc\s*=|type=["'](?:application\/json|application\/ld\+json|module)/i.test(m[1]))continue;
  new vm.Script(m[2]);
 }
 console.log('Settings request races: latest workflow wins, HTTP failure, stale test result, duplicate run, three provider actions and page syntax passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
