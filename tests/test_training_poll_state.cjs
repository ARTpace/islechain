const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/modules/training.js','utf8');
const start=source.indexOf('        async function poll(){');
const end=source.indexOf('        async function connect(){',start);
assert(start>=0&&end>start);
const elements=new Map(),requests=[];
const $=id=>{
    if(!elements.has(id))elements.set(id,{textContent:'',hidden:true,checked:false,scrollHeight:0});
    return elements.get(id);
};
const scope=vm.createContext({$,online:true,taskId:'same-id',taskVersion:1,polling:false,offset:0,taskState:'running',
    call:()=>new Promise((resolve,reject)=>requests.push({resolve,reject})),updateButtons(){},notify(){},show(){}});
vm.runInContext(source.slice(start,end),scope);
(async()=>{
    const old=scope.poll();await scope.poll();assert.equal(requests.length,1,'manual and scheduled reads do not overlap');
    scope.taskVersion++; // reconnect can reuse the same task ID
    requests[0].resolve({task:{status:'completed'},logs:['old connection'],next_offset:10});await old;
    assert.equal(scope.taskState,'running');assert.equal(scope.offset,0);assert.equal($('taskLogs').textContent,'');
    const failed=scope.poll();requests[1].reject(new Error('temporary offline'));
    await assert.rejects(failed,/temporary offline/);assert.equal(scope.polling,false);
    const retried=scope.poll();requests[2].resolve({task:{status:'running',progress:0.5},logs:['new'],next_offset:1});await retried;
    assert.equal($('taskLogs').textContent,'new\n');assert.equal(scope.offset,1);assert.equal($('taskProgress').value,0.5);
    const staleFailure=scope.poll();scope.taskVersion++;requests[3].reject(new Error('old error'));await staleFailure;
    assert.equal(scope.polling,false);
    assert.match(source,/window\.PageLifecycle\.poll\(/);
    assert.doesNotMatch(source,/function schedule\(|addEventListener\('visibilitychange'/,'no duplicate local polling lifecycle');
    console.log('training poll state: passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
