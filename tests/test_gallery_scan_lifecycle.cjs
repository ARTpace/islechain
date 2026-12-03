const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function environment(lifecycle=true) {
    const timers=new Map(),intervals=new Map(),events={},requests=[],updates=[];let id=0,resolveFetch;
    const Base={storage:{get:()=> 'synthetic-token',set(){throw Error('startup must not write login storage');},remove(){throw Error('startup must not remove login storage');}},
        bus:{emit:(...args)=>updates.push(args)},Test:{suite:(name,tests)=>tests.forEach(([label,check])=>assert(check(),label))}};
    const document={hidden:false,querySelectorAll:()=>[],addEventListener:(n,fn)=>events[n]=fn,removeEventListener:n=>delete events[n]};
    const window={document,GalleryDisplay:{Base},GalleryList:{load:()=>updates.push('load')},addEventListener(){},removeEventListener(){},
        setTimeout:(fn,delay)=>{timers.set(++id,{fn,delay});return id;},clearTimeout:id=>timers.delete(id)};
    const scope=vm.createContext({window,document,GalleryList:window.GalleryList,console:{log(){}},encodeURIComponent,
        setTimeout:window.setTimeout,clearTimeout:window.clearTimeout,
        setInterval:(fn,delay)=>{intervals.set(++id,{fn,delay});return id;},clearInterval:id=>intervals.delete(id),
        fetch:url=>{requests.push(url);return new Promise(resolve=>resolveFetch=resolve);}});
    if(lifecycle)vm.runInContext(fs.readFileSync('static/modules/page-lifecycle.js','utf8'),scope);
    vm.runInContext(fs.readFileSync('static/modules/gallery/auto-scan.js','utf8'),scope);
    return {window,document,events,timers,intervals,requests,updates,scan:window.GalleryDisplay.AutoScan,
        resolve:imported=>resolveFetch({ok:true,json:async()=>({imported})}),
        tick:delay=>{const [key,value]=[...timers].find(([,v])=>v.delay===delay);timers.delete(key);return value.fn();}};
}
(async()=>{
    const e=environment();
    const original=e.scan.scanNewImages;
    e.scan.init({historyType:'test',initialDelay:3,intervalMs:60});
    e.scan.init({historyType:'ignored'});
    assert.equal(e.scan.scanNewImages,original,'startup self-tests do not replace production API');
    assert.equal(e.timers.size,2,'one initial timeout and one shared periodic timeout');
    assert.equal(e.intervals.size,0,'lifecycle consumers do not create setInterval');
    const first=e.tick(3);assert.equal(e.requests.length,1);assert(e.requests[0].includes('type=test'));
    assert.equal(await e.scan.scanNewImages(),null,'manual and automatic scans cannot overlap');
    e.resolve(1);await first;assert.equal(e.updates.length,2);
    e.document.hidden=true;e.events.visibilitychange();assert.equal(e.timers.size,0,'hidden page has no recurring scan wakeups');
    const explicit=e.scan.scanNewImages();e.resolve(0);await explicit;
    assert.equal(e.requests.length,2,'explicit import still works while hidden');
    e.document.hidden=false;e.events.visibilitychange();e.events.visibilitychange();assert.equal(e.timers.size,1);
    const pending=e.tick(60);e.scan.destroy();assert.equal(e.timers.size,0);
    e.scan.init({historyType:'next',initialDelay:3,intervalMs:60});
    const before=e.updates.length;e.resolve(5);await pending;
    assert.equal(e.updates.length,before,'response from destroyed generation cannot refresh a reinitialized gallery');
    const next=e.tick(3);assert(e.requests.at(-1).includes('type=next'));e.resolve(0);await next;
    e.scan.destroy();assert.equal(e.timers.size,0);
    e.events.visibilitychange();assert.equal(e.timers.size,0,'disposed polling cannot restart');
    const fallback=environment(false);fallback.scan.init({initialDelay:3,intervalMs:60});
    assert.equal(fallback.intervals.size,1,'legacy consumers keep compatibility');
    fallback.scan.destroy();assert.equal(fallback.intervals.size,0);assert.equal(fallback.timers.size,0);
    const bundle=fs.readFileSync('static/modules/gallery/bundle.js','utf8');
    const embedded=bundle.split(';/* ---- auto-scan.js ---- */')[1].split(';/* ---- toolbar-extras.js ---- */')[0];
    assert.equal(embedded.trim(),fs.readFileSync('static/modules/gallery/auto-scan.js','utf8').trim());
    console.log('Gallery scan: shared scheduler, hidden/manual behavior, deduplication, stale response, readonly startup, cleanup and bundle passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
