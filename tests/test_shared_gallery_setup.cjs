const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source=fs.readFileSync('static/modules/gallery/display.js','utf8');
const events={},listeners=new Set(),records=[];
let loads=0,initializations=0,configuration,subscribes=0,unsubscribes=0;
const list={init(){initializations++;loads++;},load(){loads++;},pushNewImage:record=>records.push(record)};
const window={GalleryDisplay:{Config:{set:value=>configuration=value}},GalleryList:list,
    parent:{StudioStats:{subscribe(fn){subscribes++;listeners.add(fn);return()=>{unsubscribes++;listeners.delete(fn);};}}},
    addEventListener:(name,fn)=>events[name]=fn};
const context={window,GalleryList:list};vm.createContext(context);vm.runInContext(source,context);
window.GalleryDisplay.init({historyType:'2dstyle',liveImages:true});
assert.equal(initializations,1);assert.equal(loads,1,'one owner for initial loading');
assert.equal(configuration.type,'2dstyle');assert.equal(configuration.features.favorite,true);
assert.equal(configuration.features.download,true);assert.equal(configuration.features.delete,true);
for(const listener of listeners){listener({type:'new_image',data:{type:'cgstyle'}});listener({type:'new_image',data:{type:'2dstyle'}});}
assert.equal(records.length,1);
window.GalleryDisplay.init({historyType:'cgstyle',liveImages:true});
assert.equal(subscribes,2);assert.equal(unsubscribes,1,'reinitialization releases previous subscription');
events.pagehide({persisted:true});assert.equal(listeners.size,1);
events.pagehide({persisted:false});assert.equal(listeners.size,0);
const sockets=[],timers=new Map();let timerId=0;
context.location={protocol:'http:',host:'localhost'};
context.setTimeout=fn=>{timers.set(++timerId,fn);return timerId;};
context.clearTimeout=id=>timers.delete(id);
context.WebSocket=class{constructor(){sockets.push(this);}close(){this.onclose?.();}};
window.parent=window;
window.GalleryDisplay.init({historyType:'standalone',liveImages:true});
assert.equal(sockets.length,1,'independent tools retain their own live connection');
sockets[0].onmessage({data:'invalid'});
sockets[0].onmessage({data:'{"type":"new_image","data":{"type":"standalone"}}'});
assert.equal(records.length,2);
sockets[0].onclose();assert.equal(timers.size,1);
const [timerIdValue,reconnect]=timers.entries().next().value;timers.delete(timerIdValue);reconnect();
assert.equal(sockets.length,2,'independent live connections reconnect');
events.pagehide({persisted:false});assert.equal(timers.size,0,'unload cannot schedule another connection');
for(const name of ['2dstyle','cgstyle','kuotu','rmbg','textmatting','gaoqingxiufu','promptgen','watermark-removal','angle','yichuwuti']) {
    const html=fs.readFileSync('static/app/'+name+'.html','utf8');
    assert(!html.includes('window.GALLERY_CONFIG ='),name+' must not re-declare shared gallery defaults');
    if(['2dstyle','cgstyle','kuotu','rmbg','gaoqingxiufu','watermark-removal'].includes(name)) {
        assert.match(html,/liveImages: true/);
        assert(!html.includes("msg.type === 'new_image'"),name+' shares realtime handling');
    }
}
for(const [name,next] of [['display.js','timeline.js'],['list.js','card.js']]) {
    const bundled=fs.readFileSync('static/modules/gallery/bundle.js','utf8').split(';/* ---- '+name+' ---- */')[1].split(';/* ---- '+next+' ---- */')[0].trim();
    assert.equal(bundled.replace(/\r\n/g,'\n'),fs.readFileSync('static/modules/gallery/'+name,'utf8').trim().replace(/\r\n/g,'\n'));
}
console.log('Gallery defaults, single initialization, shared realtime filtering, cleanup and bundle sync passed');
