const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/generation-dashboard.js', 'utf8');
function extract(name, next) {
    const start = source.indexOf('    async function ' + name + '(');
    const end = source.indexOf(next, start);
    assert(start >= 0 && end > start);
    return source.slice(start, end);
}
const elements = new Map();
const $ = id => {
    if (!elements.has(id)) elements.set(id, {textContent:'old', disabled:false, replaceChildren(){this.textContent='';}});
    return elements.get(id);
};
const requests = [], renders = [], busy = [], downloads = [], revoked = [];
const scope = vm.createContext({$, controller:null, current:{old:true}, AbortController,
    params:()=>new URLSearchParams(),
    fetch:()=>new Promise((resolve,reject)=>requests.push({resolve,reject})),
    render:data=>renders.push(data),
    UIKit:{busy:(el,on)=>{el.disabled=on;busy.push(on);}},
    document:{createElement:()=>({click(){downloads.push(this.download);}})},
    URL:{createObjectURL:()=> 'blob:test', revokeObjectURL:url=>revoked.push(url)},
    setTimeout:fn=>fn()
});
vm.runInContext(extract('load', '    async function exportCsv'), scope);
    vm.runInContext(extract('exportCsv', '    const usageTools'), scope);
const response = (data,ok=true)=>({ok,json:async()=>data,blob:async()=>({})});
(async()=>{
    const first=scope.load(), second=scope.load();
    requests[0].resolve(response({old:true}));await first;
    assert.equal(renders.length,0,'abort alone cannot prevent a completed stale response');
    assert.equal($('refresh').disabled,true,'old finally must not unlock latest request');
    requests[1].resolve(response({latest:true}));await second;
    assert.equal(renders.length,1);assert.equal(renders[0].latest,true);
    assert.equal($('refresh').disabled,false);
    const third=scope.load(), fourth=scope.load();
    requests[2].reject(new Error('obsolete'));await third;
    assert.equal($('message').textContent,'正在读取…','stale error must not replace current status');
    requests[3].resolve(response({detail:'读取失败'},false));await fourth;
    for(const id of ['metrics','records','trend','models','users','total','paging','updated'])assert.equal($(id).textContent,'',id+' must not retain stale data after failure');
    assert.equal(scope.current,null);assert.equal($('next').disabled,true);
    assert.match($('message').textContent,/刷新重试/);
    vm.runInContext(fs.readFileSync('static/modules/request-control.js','utf8'),vm.createContext({window:scope}));
    const run=scope.RequestControl.gate();
    const exp=run('csv',scope.exportCsv), duplicate=run('csv',scope.exportCsv);
    await Promise.resolve();assert.equal(requests.length,5);assert.equal($('export').disabled,true);
    requests[4].resolve(response({}));await Promise.all([exp,duplicate]);
    assert.deepEqual(downloads,['生成数据.csv']);assert.deepEqual(revoked,['blob:test']);
    assert.equal($('export').disabled,false);
    const failed=run('csv',scope.exportCsv);await Promise.resolve();
    requests[5].reject(new Error('导出失败'));await failed;
    assert.equal($('export').disabled,false);assert.equal($('message').textContent,'导出失败');
    const usageScope = vm.createContext({$, fetch: scope.fetch, esc: value => String(value).replaceAll('<', '&lt;')});
    vm.runInContext(source.slice(source.indexOf('    const usageTools ='), source.indexOf('    const runStatus =')), usageScope);
    const usage = usageScope.loadUsage();
    requests[6].resolve(response({totals:{requests:1,total_tokens:12,requests_with_tokens:1,requests_with_cost:1,cost_by_currency:{USD:'0.03'}},
        records:[{at:'2026-12-01T12:00:00Z', tool:'image_generate', model:'<model>', total_tokens:12, cost:'0.03', currency:'USD'}]}));
    await usage;
    assert.match($('agent-usage-summary').textContent, /0.03 USD/);
    assert.match($('agent-usage-records').innerHTML, /&lt;model>/);
    assert.equal($('agent-usage-table').hidden,false);
    const blocked = usageScope.loadUsage();
    requests[7].resolve({ok:false,status:403});await blocked;
    assert.match($('agent-usage-summary').textContent, /本机/);
    assert.equal($('agent-usage-table').hidden,true);

    const dashboard = new Map();
    const agentRequests = [], sources = [], timers = new Map();
    let timerId = 0, lifecycle;
    const node = id => {
        if (!dashboard.has(id)) dashboard.set(id, {
            value:'', hidden:false, innerHTML:'', options:[{text:'全部'}],
            addEventListener(type, callback) { this[type] = callback; },
            replaceChildren() { this.innerHTML = ''; },
            insertAdjacentHTML(_, html) { this.innerHTML += html; },
        });
        return dashboard.get(id);
    };
    class EventSource {
        constructor(url) { this.url = url; sources.push(this); }
        close() { this.closed = true; }
    }
    const app = {EventSource, PageLifecycle:{register(hook){lifecycle=hook;hook.activate();},poll(){}}};
    vm.runInNewContext(source, {
        window:app, AbortController, URLSearchParams, RequestControl:scope.RequestControl,
        UIKit:{busy(){}}, document:{getElementById:node, querySelectorAll:()=>[]},
        fetch: (url, options) => {
            if (url.startsWith('/api/generation-data')) return Promise.resolve(response({detail:'测试范围'},false));
            if (url.startsWith('/api/agent/runs/usage')) return Promise.resolve(response({totals:{requests:0}}));
            return new Promise(resolve => agentRequests.push({url, signal:options.signal, resolve}));
        },
        setTimeout:callback => { timers.set(++timerId,callback); return timerId; },
        clearTimeout:id=>timers.delete(id),
    });
    const settle = () => new Promise(resolve => setImmediate(resolve));
    const runs = [{run_id:'run-a',entry:'canvas-agent',status:'running',created_at:30},
        {run_id:'run-b',entry:'<entry>',status:'succeeded',created_at:20},
        {run_id:'party-a',entry:'party',status:'queued',created_at:10}];
    assert.equal(agentRequests[0].url, '/api/agent/runs?limit=10&include_party=true');
    agentRequests[0].resolve(response({runs}));await settle();
    assert.match(node('agent-runs-records').innerHTML,/查看时间线/);
    assert.match(node('agent-runs-records').innerHTML,/&lt;entry&gt;/);
    assert.match(node('agent-runs-records').innerHTML,/小队派工/);
    const open = id => node('agent-runs-records').click({target:{closest:()=>({dataset:{agentRun:id}})}});
    open('run-a');open('run-b');
    assert(agentRequests[1].signal.aborted);
    assert.equal(agentRequests[2].url,'/api/agent/runs/run-b/events?after=0&limit=100');
    agentRequests[1].resolve(response({events:[{type:'stale',cursor:1}]}));
    agentRequests[2].resolve(response({events:[{type:'tool_call_finished',tool_name:'<name>',status:'confirmed',cursor:7,
        payload:{arguments:{secret:'never render'}}}]}));
    await settle();
    assert.match(node('agent-run-timeline-records').innerHTML,/工具调用结束.*\r?\n.*&lt;name&gt;/);
    assert.doesNotMatch(node('agent-run-timeline-records').innerHTML,/stale|never render/);
    assert.equal(node('agent-run-timeline').hidden,false);
    sources[0].onmessage({data:JSON.stringify({source:'run',type:'run_updated'})});
    sources[0].onmessage({data:JSON.stringify({source:'run',type:'run_updated'})});
    assert.equal(timers.size,1);
    const refreshTimeline = timers.values().next().value;
    timers.clear();refreshTimeline();
    assert.equal(agentRequests[4].url,'/api/agent/runs/run-b/events?after=7&limit=100');
    lifecycle.deactivate();
    assert(sources[0].closed);
    assert(agentRequests[3].signal.aborted && agentRequests[4].signal.aborted);
    agentRequests[3].resolve(response({runs:[]}));
    agentRequests[4].resolve(response({events:[{type:'after-dispose',cursor:8}]}));await settle();
    assert.doesNotMatch(node('agent-run-timeline-records').innerHTML,/after-dispose/);
    lifecycle.activate();
    agentRequests[5].resolve(response({runs}));
    await settle();
    open('party-a');
    const partyRequest = agentRequests.at(-1);
    assert.equal(partyRequest.url,'/api/agent/runs/party-a/events?after=0&limit=100&source=party');
    partyRequest.resolve(response({events:[{type:'party_step',name:'第一次状态',cursor:2}]}));
    await settle();
    node('agent-run-more').onclick();
    assert.equal(agentRequests.at(-1).url,partyRequest.url);
    agentRequests.at(-1).resolve(response({events:[{type:'party_step',name:'更新后的状态',cursor:2}]}));
    await settle();
    assert.match(node('agent-run-timeline-records').innerHTML,/更新后的状态/);
    assert.doesNotMatch(node('agent-run-timeline-records').innerHTML,/第一次状态/);
    lifecycle.deactivate();
    new vm.Script(source);
    console.log('dashboard request state: passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
