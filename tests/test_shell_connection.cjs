const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('static/index.html', 'utf8');
const timers = new Map(), intervals = new Map(), events = {}, sockets = [];
let id = 0, now = 0, polls = 0, failConstruction = false;
class Socket {
    constructor() {
        if (failConstruction) throw Error('unavailable');
        this.readyState = 0; this.sent = []; sockets.push(this);
    }
    close() { this.readyState = 3; this.onclose?.(); }
    send(value) { this.sent.push(value); }
    open() { this.readyState = 1; this.onopen(); }
}
const online = {}, forwarded = [];
const ctx = {window:{location:{host:'localhost'},addEventListener:(name,fn)=>events[name]=fn},
    location:{protocol:'http:'}, CID:'test', WebSocket:Socket, Date:{now:()=>now},
    document:{hidden:false,addEventListener:(name,fn)=>events[name]=fn,getElementById:()=>online,
        querySelector:()=>({contentWindow:{postMessage:data=>forwarded.push(data)}})},
    syncStatus:()=>polls++,setTimeout:(fn,delay)=>{timers.set(++id,{fn,delay});return id;},
    clearTimeout:id=>timers.delete(id),setInterval:(fn,delay)=>{intervals.set(++id,{fn,delay});return id;},
    clearInterval:id=>intervals.delete(id)};
vm.createContext(ctx);
vm.runInContext(html.slice(html.indexOf('        const host = window.location.host;'),html.indexOf('        // --- 夜间模式 ---')),ctx);
function retry() { const [key,timer]=timers.entries().next().value;timers.delete(key);timer.fn();return timer.delay; }
assert.equal(sockets.length,1);
sockets[0].open(); assert.equal(polls,1);
sockets[0].onmessage({data:'broken json'});
sockets[0].onmessage({data:'null'});
sockets[0].onmessage({data:'{"type":"stats","online_count":2}'});
assert.equal(online.innerText,2);
sockets[0].close(); sockets[0].onclose();
assert.equal(timers.size,1,'duplicate closes schedule one retry');
assert.equal(retry(),1000);
sockets[1].close(); assert.equal(retry(),2000,'failed retries back off');
sockets[2].open(); sockets[2].onmessage({data:'{"type":"pong"}'});
sockets[2].onmessage({data:'{"type":"cloud_status","status":"SUCCEED"}'});
assert.equal(forwarded.length,1);
let delivered=0;
ctx.window.StudioStats.subscribe(()=>{throw Error('broken tool');});
const unsubscribe=ctx.window.StudioStats.subscribe(()=>delivered++);
sockets[2].onmessage({data:'{"type":"new_image","data":{"type":"2dstyle"}}'});
assert.equal(delivered,1,'one tool cannot interrupt other realtime subscribers');
unsubscribe();
sockets[2].onmessage({data:'{"type":"new_image","data":{"type":"2dstyle"}}'});
assert.equal(delivered,1,'unloaded tools no longer receive events');
events.online(); assert.deepEqual(sockets[2].sent,['ping']);
now=46000; events.visibilitychange();
assert.equal(sockets.length,4,'silent stale connections recover');
const old=sockets[2]; old.onclose();
assert.equal(timers.size,0,'old socket cannot disrupt replacement');
sockets[3].open(); sockets[3].onmessage({data:'{"type":"pong"}'});
sockets[3].close(); assert.equal(retry(),1000,'healthy response resets backoff');
events.pagehide(); assert.equal(timers.size,0);
const count=sockets.length; events.online(); assert.equal(sockets.length,count);
events.pageshow({persisted:true}); assert.equal(sockets.length,count+1);
sockets.at(-1).close(); failConstruction=true; retry();
assert.equal(timers.size,1,'constructor failure also retries');
events.pagehide(); assert.equal(timers.size,0);
console.log('Reconnect, backoff, heartbeat, stale socket, malformed message and page cleanup passed');
