const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const read=p=>fs.readFileSync(p,'utf8');
function declaration(source,name){const start=source.indexOf('async function '+name+'(');const end=source.indexOf('\n}',start)+2;assert(start>=0&&end>start);return source.slice(start,end);}
async function testMemorySearch(page) {
 const requests=[], timers=[];
 class Element {
  constructor(){this.children=[];this.nodes=new Map();this.isConnected=true;this.value='';this.classList={add(){},remove(){}};}
  querySelector(key){if(!this.nodes.has(key))this.nodes.set(key,new Element());return this.nodes.get(key);}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=[...items];}
  before(){} focus(){} addEventListener(){} setAttribute(){}
 }
 const container=new Element(), fields={q:new Element(),track:new Element(),scope:new Element()};
 container.firstElementChild=new Element(); container.lastElementChild=new Element();
 container.querySelector('[aria-label="召回预览"]').hidden=true;
 const search=container.querySelector('[role="search"]');
 search.elements={namedItem:key=>fields[key]};
 search.reset=()=>Object.values(fields).forEach(field=>field.value='');
 const context=vm.createContext({URLSearchParams,ICONS:{compass:'<svg></svg>'},roleOpenVersion:0,window:{},document:{createElement:()=>new Element()},
  setTimeout(callback){timers.push(callback);},clearTimeout(){},showToast(message){assert.fail(message);},
  api(url,method='GET',body){return new Promise(resolve=>requests.push({url,method,body,resolve}));}});
 vm.runInContext(read('static/modules/request-control.js'),context);
 context.runLibraryRead=context.window.RequestControl.gate();
 vm.runInContext(declaration(page,'renderMemory'),context);
 const settle=()=>new Promise(resolve=>setImmediate(resolve));
 const loaded=context.renderMemory(container,{id:'custom:memory'});
 await settle(); requests[0].resolve({items:[]}); await loaded;
 fields.q.value='old';search.onsubmit({preventDefault(){}});await settle();
 fields.q.value='new';fields.track.value='work';fields.scope.value='image';fields.scope.onchange();await settle();
 const params=new URL(requests[2].url,'http://test').searchParams;
 assert.deepEqual(Object.fromEntries(params),{q:'new',track:'work',scope:'image',manage:'true',limit:'40'});
 const row={id:'found',text:'matched',track:'work',kind:'param',scope:'image',enabled:false,expired:true};
 requests[2].resolve({items:[row]});await settle();requests[1].resolve({items:[]});await settle();
 const match=container.lastElementChild.children[0];
 assert.equal(match.children[0].textContent,'matched','old result must not replace new matching row');
 assert.equal(match.children[1].textContent,'工作记忆 · 参数 · 图片 · 已过期');
 const actions=match.children.at(-1).children;
 assert.deepEqual(actions.map(button=>button.textContent),['编辑','启用','固定','删除']);
 const update=actions[1].onclick();await settle();
 assert.equal(requests[3].method,'PUT');assert.equal(requests[3].body.enabled,true);
 requests[3].resolve({...row,enabled:true});await settle();requests[4].resolve({items:[{...row,enabled:true}]});await update;
 search.querySelector('.ui-search-clear').onclick();await settle();
 assert.equal(requests[5].url,requests[0].url,'clear restores the unfiltered memory list');
 requests[5].resolve({items:[]});await settle();
 const preview=search.querySelector('[data-memory-preview]');
 const panel=container.querySelector('[aria-label="召回预览"]');
 panel.hidden=true;
 const content=panel.querySelector('.mini-log');
 fields.q.value='sample';fields.scope.value='image';
 preview.onclick();await settle();
 assert.equal(requests[6].method,'GET');
 assert.equal(requests[6].url,'/api/packs/personas/custom%3Amemory/memory/debug?q=sample&scope=image');
 const empty={budget_tokens:400,estimated_tokens:0,text:'',included_ids:[],omitted_ids:[]};
 const data={budget_tokens:1800,estimated_tokens:10,sections:{pinned:empty,profile:empty,work:{...empty,text:'<内容>',included_ids:['x']},timeline:empty},entries:[{id:'a',reason:'budget'}]};
 requests[6].resolve(data);await settle();
 assert.equal(content.children.length,6);
 assert.equal(content.children[3].children[1].textContent,'<内容>');
 assert.equal(content.children[5].children[1].children[0].textContent,'预算不足 · a');
 preview.onclick();preview.onclick();await settle();
 context.roleOpenVersion++;
 requests[7].resolve(data);await settle();
 assert.equal(content.children.length,1,'pending preview from the previous role does not render');
}
(async()=>{
 const page=read('static/app/skill-library.html'),asset=read('static/js/asset-manager.js');
 const requests=new Map(),scope=vm.createContext({window:{},state:{view:'roster'},api:url=>new Promise((resolve,reject)=>requests.set(url,{resolve,reject})),
    viewPersona:data=>data,render(){},showToast(){throw Error('stale error surfaced');}});
 vm.runInContext(read('static/modules/request-control.js'),scope);
 scope.runLibraryRead=scope.window.RequestControl.gate();scope.roleOpenVersion=0;
 vm.runInContext(declaration(page,'openRole'),scope);
 const first=scope.openRole({id:'a'}),last=scope.openRole({id:'b'});await Promise.resolve();await Promise.resolve();
 requests.get('/api/packs/personas/b').resolve({id:'b'});await last;
 requests.get('/api/packs/personas/a').resolve({id:'a'});await first;
 assert.equal(scope.state.selectedId,'b','late persona must not steal selection');
 const cancelled=scope.openRole({id:'c'});await Promise.resolve();await Promise.resolve();scope.roleOpenVersion++;
 requests.get('/api/packs/personas/c').resolve({id:'c'});await cancelled;assert.equal(scope.state.selectedId,'b','navigation invalidates detail opening');
 let key='a',rendered=0;const queue=[];
 const env=vm.createContext({PROMPT_SERVER_PAGE:30,promptRequestVersion:0,promptServerSeq:0,promptServerPool:{key:'a',items:[]},
    promptServerUrl:()=>key,apiJson:()=>new Promise((resolve,reject)=>queue.push({resolve,reject})),
    promptServerKey:()=>key,activePromptLibrary:()=>({}),render:()=>rendered++});
 vm.runInContext(declaration(asset,'fetchPromptServer'),env);
 const a=env.fetchPromptServer('a',0,true);key='b';env.promptServerPool={key:'b',items:[]};const b=env.fetchPromptServer('b',0,true);
 key='a';env.promptServerPool={key:'a',items:[]};const latest=env.fetchPromptServer('a',0,true);
 queue[2].resolve({items:[{id:'latest'}],total:1,has_more:false});await latest;
 queue[0].resolve({items:[{id:'stale'}]});queue[1].reject(Error('stale'));await Promise.all([a,b]);
 assert.equal(env.promptServerPool.items[0].id,'latest','A-B-A selection rejects first A request');
 assert.equal(rendered,1,'stale completions do not redraw or clear current loading');
 new vm.Script(asset);
 for(const m of page.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)){
  if(/\bsrc\s*=|type=["'](?:application\/json|application\/ld\+json|module)/i.test(m[1]))continue;
  new vm.Script(m[2]);
 }
 await testMemorySearch(page);
 console.log('Library requests: persona navigation, prompt and memory search races, actions and page syntax passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
