const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const scope=vm.createContext({window:{}});
vm.runInContext(fs.readFileSync('static/modules/request-control.js','utf8'),scope);
vm.runInContext(fs.readFileSync('static/modules/settings-cards.js','utf8'),scope);
const kit=scope.window.SettingsCards;
(async()=>{
 for(const prefix of ['mcp','cli']){
  const html=kit.tile({prefix,id:'a"<',name:'<name>',mark:'&',enabled:false,status:'off',meta:'<span>专属内容</span>',endpoint:'"url',hint:'停用'});
  assert(html.includes(prefix+'-tile is-off'));assert(html.includes('&lt;name&gt;'));assert(html.includes('data-toggle="a&quot;&lt;"'));
  assert(html.includes('<button type="button" class="sk-switch'));assert(html.includes('aria-checked="false"'));assert(html.includes('专属内容'));
 }
 let handler,opened=[];const root={addEventListener:(n,fn)=>handler=fn,removeEventListener:(n,fn)=>assert.equal(fn,handler)};
 const cleanup=kit.bindNavigation(root,id=>opened.push(id));
 let prevented=false;
 handler({key:' ',target:{closest:s=>s==='[data-open]'?{dataset:{open:'a'}}:null},preventDefault:()=>prevented=true});
 assert(prevented);assert.deepEqual(opened,['a']);
 handler({key:'Enter',target:{closest:()=>({})},preventDefault(){throw Error('native switch must keep its key behavior');}});
 assert.equal(opened.length,1);cleanup();
 let focused=false;kit.focusCard({querySelectorAll:()=>[{dataset:{open:'a'},focus:()=>focused=true}]},'a');assert(focused);
 const run=kit.gate();let calls=0,resolve;
 const first=run('refresh',()=>{calls++;return new Promise(r=>resolve=r);});
 assert.equal(first,run('refresh',()=>{throw Error('duplicate');}));
 await Promise.resolve();assert.equal(calls,1);resolve('ok');assert.equal(await first,'ok');
 await assert.rejects(run('refresh',()=>Promise.reject(Error('failed'))));
 assert.equal(await run('refresh',()=>42),42,'failed operations release the gate');
 for(const name of ['mcp','cli']){
  const source=fs.readFileSync('static/js/'+name+'-settings.js','utf8');new vm.Script(source);
  assert(source.includes('SettingsCards.tile('));assert(source.includes('SettingsCards.bindNavigation(document, showDetail)'));
 }
 console.log('Settings cards: both skins, escaping, independent switch keyboard, request sharing, retry and adapter syntax passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
