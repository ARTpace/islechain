const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function setup(){
    const requests=[],rendered=[],timers=[],errors=[],observers=[];
    const containers={first:{innerHTML:'',appendChild(){},querySelector:()=>null,querySelectorAll:()=>[]},second:{innerHTML:'',appendChild(){},querySelector:()=>null,querySelectorAll:()=>[]}};
    const trigger={classList:{add(){},remove(){}},addEventListener(){throw Error('pagination must have only one click owner');},offsetHeight:0};
    const config={_data:{},set(value){this._data=value;}},subscriptions=new Set();
    const root={GalleryCard:{render:({container,record})=>rendered.push({container,record})},GalleryDisplay:{Config:config,Base:{bus:{on(name,fn){subscriptions.add(fn);return()=>subscriptions.delete(fn);}}},DateGrouping:{getKey:()=> 'today',createSeparator:()=>({}),updateCounts(){},pruneEmpty(){}}},addEventListener(){}};
    root.parent=root;
    const scope=vm.createContext({window:root,document:{body:{classList:{contains:name=>scope.filter&&name==='fav-mode'}},querySelector:s=>s==='#loadMoreTrigger'?trigger:s==='#second'?containers.second:s==='#masonry'?containers.first:null,querySelectorAll:()=>[]},localStorage:{getItem:()=>null},
        console:{error:e=>errors.push(e)},IntersectionObserver:class{constructor(fn){this.fn=fn;observers.push(this);}observe(){this.fn([{isIntersecting:true}]);}disconnect(){this.disconnected=true;}},
        fetch:url=>{if(url.includes('purge-orphans'))return Promise.resolve({ok:false});return new Promise((resolve,reject)=>requests.push({url,resolve,reject}));},setTimeout:fn=>timers.push(fn),filter:false});
    vm.runInContext(fs.readFileSync('static/modules/gallery/list.js','utf8'),scope);
    scope.GalleryList=root.GalleryList;
    vm.runInContext(fs.readFileSync('static/modules/gallery/display.js','utf8'),scope);
    const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
    const tick=async()=>{const jobs=timers.splice(0);jobs.forEach(fn=>fn());await flush();};
    const answer=async(index,items,hasMore=false)=>{requests[index].resolve({ok:true,json:async()=>({items,hasMore})});await flush();};
    return {root,scope,requests,rendered,timers,errors,observers,containers,trigger,tick,flush,answer,subscriptions};
}
const rec=(timestamp,url)=>({timestamp,images:[url]});
(async()=>{
    let env=setup();
    env.root.GalleryDisplay.init({historyType:'zimage',autoScan:false});
    assert.equal(env.requests.length,1,'real display must invoke real list first read');
    env.scope.filter=true;env.requests[0].reject(new Error('offline'));await env.flush();
    await env.tick();assert.equal(env.requests.length,1,'filter does not spin retries after failure');
    assert.match(env.trigger.innerText,/重试/);
    env.trigger.onclick();assert.equal(env.requests.length,2);assert.match(env.requests[1].url,/page=0&/,'first-page retry must not skip to page one');
    await env.answer(1,[rec(1,'/first.png')],true);
    env.scope.filter=false;env.timers.splice(0);
    env.trigger.onclick();await env.tick();assert.match(env.requests[2].url,/page=1&/);
    env.requests[2].reject(new Error('page failed'));await env.flush();await env.tick();
    assert.equal(env.requests.length,3);
    env.trigger.onclick();await env.tick();assert.match(env.requests[3].url,/page=1&/,'pagination retry keeps failed page');
    await env.answer(3,[rec(1,'/different.png'),rec(9,'/newer.png'),rec(9,'/newer.png'),rec(1,'/first.png')]);
    assert.deepEqual(env.rendered.map(x=>x.record.images[0]),['/first.png','/different.png','/newer.png'],'same timestamp and late newer items render exactly once');
    env=setup();
    env.root.GalleryDisplay.init({historyType:'old',autoScan:false});
    env.root.GalleryDisplay.init({historyType:'new',masonrySelector:'#second',autoScan:false});
    assert(env.observers[0].disconnected);
    assert.equal(env.subscriptions.size,2,'reinit replaces filter subscriptions instead of accumulating');
    await env.answer(0,[rec(1,'/old.png')]);
    assert.equal(env.rendered.length,0,'old init response cannot render into new container');
    assert.equal(env.requests.length,2);assert.match(env.requests[1].url,/type=new/);
    await env.answer(1,[rec(2,'/new.png')]);
    assert.equal(env.rendered[0].container,env.containers.second);
    assert.equal(env.rendered[0].record.images[0],'/new.png');
    const bad=env.root.GalleryList.load(0);
    env.requests[2].resolve({ok:true,json:async()=>({error:'not a history response'})});await bad;
    assert.match(env.trigger.innerText,/失败/,'malformed success cannot pretend to be an empty gallery');
    console.log('gallery real display/list integration: passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
