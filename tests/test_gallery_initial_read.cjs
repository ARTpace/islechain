const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/modules/gallery/list.js','utf8');
let resolve,requests=[],rendered=[],timers=[];
const container={innerHTML:'',appendChild(){},querySelector:()=>null,querySelectorAll:()=>[]};
const trigger={classList:{add(){},remove(){}},addEventListener(){},offsetHeight:0};
const scope={window:{GalleryCard:{render:({record})=>rendered.push(record)},GalleryDisplay:{DateGrouping:{getKey:()=> 'today',createSeparator:()=>({}),updateCounts(){},pruneEmpty(){}}}},
    document:{body:{classList:{contains:()=>false}},querySelector:s=>s==='#masonry'?container:s==='#loadMoreTrigger'?trigger:s==='main'?{getBoundingClientRect:()=>({top:0,bottom:500})}:null,querySelectorAll:()=>[]},
    localStorage:{getItem:()=>null},console,IntersectionObserver:class{constructor(fn){this.fn=fn;}observe(){this.fn([{isIntersecting:true}]);}disconnect(){}},
    fetch:url=>{if(url.includes('purge-orphans'))return Promise.resolve({ok:false});requests.push(url);return new Promise(r=>resolve=r);},setTimeout:fn=>timers.push(fn)};
vm.createContext(scope);vm.runInContext(source,scope);
(async()=>{
    const ready=scope.window.GalleryList.init({type:'zimage',container:'#masonry',trigger:'#loadMoreTrigger'});
    assert.equal(requests.length,1);assert.match(requests[0],/page=0&/,'initial read starts at page zero before observer');
    resolve({ok:true,json:async()=>({items:[{timestamp:1,images:['/old.png']}],has_more:false})});
    await ready;
    assert.equal(scope.window.GalleryList.allHistory.length,1);assert.equal(rendered.length,1,'existing history reaches real card renderer');
    timers=[];trigger.offsetHeight=10;trigger.getBoundingClientRect=()=>({top:100,bottom:110});
    const refresh=scope.window.GalleryList.load(0);
    resolve({ok:true,json:async()=>({items:[{timestamp:2,images:['/first.png']}],hasMore:true})});await refresh;
    assert(timers.length>=2,'visible underfilled gallery schedules next page after unlock');
    const jobs=timers;timers=[];jobs.forEach(fn=>fn());
    const delayJobs=timers;timers=[];delayJobs.forEach(fn=>fn());await Promise.resolve();
    assert.match(requests.at(-1),/page=1&/);
    const count=requests.length;await scope.window.GalleryList.load(1);assert.equal(requests.length,count,'pending next page remains locked');
    scope.window.GalleryList.setScope('all');
    resolve({ok:true,json:async()=>({items:[{timestamp:3,images:['/stale.png']}],hasMore:false})});
    for(let i=0;i<8&&requests.length===count;i++)await Promise.resolve();
    assert.equal(requests.length,count+1,'scope change queues latest first page instead of dropping it');
    assert(!requests.at(-1).includes('mine=1'));assert(!rendered.some(x=>x.timestamp===3),'old scope response cannot render');
    resolve({ok:true,json:async()=>({items:[{timestamp:4,images:['/all.png']}],hasMore:false})});
    for(let i=0;i<8;i++)await Promise.resolve();
    assert.equal(scope.window.GalleryList.allHistory[0].timestamp,4);
    for(const file of ['static/app/threeview.js','static/app/angle.html','static/app/watermark-removal.html'])assert(!fs.readFileSync(file,'utf8').includes('GalleryList.load(0)'),file+' delegates initial load');
    console.log('gallery initial history read: passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
