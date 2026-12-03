const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

async function main() {
    let submitted = 0, built = 0, fail = false, finishBuild;
    const events = [], records = [], timers = new Map(), states = [];
    let id = 0;
    const context = {window:{UIKit:{toast:(...args)=>events.push(['toast',...args])},
        ComfyOutput:{save:async(url,feature)=>{events.push(['archive',url,feature]);return '/output/saved.png';}},
        GalleryList:{pushNewImage:record=>records.push(record)}},
        document:{createElement:()=>({querySelector:()=>({}),remove(){events.push(['remove']);}}),
            getElementById:()=>({prepend(){events.push(['placeholder']);}})},
        fetch:async(url,options)=>{events.push(['history',JSON.parse(options.body)]);return {ok:true};},
        setTimeout(fn){timers.set(++id,fn);return id;},clearTimeout:id=>timers.delete(id)};
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('static/modules/comfy-tool-runtime.js','utf8'),context);
    const tool = {startProgress:()=>events.push(['start']),updateProgress:e=>events.push(['progress',e]),
        completeProgress:()=>events.push(['complete']),hideProgress:()=>events.push(['hide']),
        submit:async(workflow,options)=>{submitted++;options.onProgress({status:'sampling'});if(fail)throw Error('model offline');return {promptId:'owned-task',imageUrl:'/api/comfyui/view?filename=x.png'};}};
    let ready = false;
    const task = context.window.ComfyTool.imageTask(tool,{ready:()=>ready,placeholder:'processing',feature:'Test',type:'test',
        onState:value=>states.push({...value}),setLoading:value=>events.push(['loading',value]),
        build:async()=>{built++;if(finishBuild===null)await new Promise(resolve=>finishBuild=resolve);return {workflow:{node:{}},record:{prompt:'original'}};}});
    await task.run();assert.equal(built,0);
    ready=true;finishBuild=null;
    const first=task.run();assert.equal(task.busy,true);
    await task.run();assert.equal(built,1,'duplicate clicks cannot submit twice');
    finishBuild();await first;
    assert.equal(submitted,1);assert.equal(task.busy,false);
    assert.equal(records[0].prompt,'original');assert.equal(records[0].images[0],'/output/saved.png');
    assert.equal(events.find(e=>e[0]==='history')[1].timestamp,records[0].timestamp);
    assert(events.find(e=>e[0]==='complete'));
    assert(states.some(state=>state.promptId==='owned-task'));
    fail=true;
    await task.run();assert.equal(timers.size,0,'new task cancels previous completion timeout');
    assert.equal(records.length,1,'failed generation must not add a history record');
    assert(events.some(e=>e[0]==='toast' && e[1]==='model offline'));
    assert.equal(events.at(-1)[0],'loading');assert.equal(events.at(-1)[1],false);
    assert.equal(states.at(-1).promptId,null);
    console.log('Image task: duplicate prevention, progress, result/history archive and failure cleanup passed');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
