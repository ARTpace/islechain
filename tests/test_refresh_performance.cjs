const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const index = fs.readFileSync('static/index.html', 'utf8');
const page = require('./helpers/workspace-source.cjs').readWorkspace();
let requests=0, finish;
const monitor={classList:{add(){},remove(){}},style:{}};
const ctx={document:{hidden:false,getElementById:id=>id==='stage-error-retry'?null:monitor}, CID:'client', AbortSignal,
    fetch:()=>{requests++;return new Promise(resolve=>{finish=()=>resolve({ok:true,json:async()=>({})});});}};
vm.createContext(ctx);
vm.runInContext(index.slice(index.indexOf('        let queueStatusPending'),index.indexOf('        const host = window.location.host;')),ctx);
const nodes={};
const cloud={_cloudProviderId:'web', _cloudModel:'selected', _cloudModels:[],
    _cloudProviders:[{id:'web',image_models:['selected'],model_capabilities:{selected:{generation_params:{status:'ready'}}}}],
    cloudProtocol:()=> 'webai2api', document:{getElementById:id=>nodes[id]||null},
    cloudBuildModelMenu(){},updateUnifiedModelLabel(){},renderUnifiedModelMenu(){},refreshCloudResMenu(){},
    fetch:()=>{throw new Error('已有参数时不应查询网关');}};
vm.createContext(cloud);
vm.runInContext(page.slice(page.indexOf('        async function cloudRefreshModels()'),page.indexOf('        function applyCloudProviders(')),cloud);
(async()=>{
    const first=ctx.syncStatus();
    await ctx.syncStatus();
    assert.equal(requests,1,'慢请求期间不得堆积轮询');
    finish();await first;
    ctx.document.hidden=true;
    await ctx.syncStatus();assert.equal(requests,1,'后台暂停轮询');
    ctx.document.hidden=false;
    const next=ctx.syncStatus();assert.equal(requests,2,'完成后可继续轮询');
    finish();await next;
    const originalFetch=ctx.fetch;
    const failureBox={hidden:true}, failureText={};
    ctx.document.getElementById=id=>id==='stage-error'?failureBox:id==='stage-error-reason-text'?failureText:monitor;
    ctx.fetch=async()=>({ok:false,status:503,statusText:'Unavailable',json:async()=>({})});
    await ctx.syncStatus();await ctx.syncStatus();await ctx.syncStatus();
    assert.equal(failureBox.hidden,false,'HTTP errors must not masquerade as healthy responses');
    assert.match(failureText.textContent,/503/);
    ctx.fetch=async()=>({ok:true,json:async()=>({})});
    await ctx.syncStatus();
    assert.equal(failureBox.hidden,true,'successful recovery clears error state');
    ctx.fetch=originalFetch;
    await cloud.cloudRefreshModels();
    assert.equal(cloud._cloudModels[0],'selected');
    // 缺失参数时仍查询；生图预检不受显示缓存影响。
    cloud._cloudProviders[0].model_capabilities={};
    let fetched=false;
    cloud.fetch=async()=>{fetched=true;return {ok:false};};
    await cloud.cloudRefreshModels();
    assert(fetched);
    console.log('刷新性能：轮询防重叠、后台暂停、已保存参数即时展示及缺失参数回源通过');
})().catch(error=>{console.error(error);process.exitCode=1;});
