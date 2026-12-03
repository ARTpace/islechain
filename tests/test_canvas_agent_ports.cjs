const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/js/canvas-agent.js','utf8').replace(/\r\n/g,'\n');
const host={classList:{toggle(){}},querySelectorAll:()=>[],scrollTop:0,scrollHeight:0,clientHeight:0};
const context={host,window:{},document:{getElementById:id=>id==='board'?{getBoundingClientRect:()=>({left:0,top:0,width:1000,height:800})}:null},
 selected:new Set(), nodes:[{id:'a',type:'extension',x:0,y:0},{id:'b',type:'extension',x:500,y:0,outputText:'stale',extensionPortOutputs:{old:1}}],
 connections:[{id:'edge',from:'a',to:'b',bindings:[{source:'old',target:'old'}]}],canvas:{id:'canvas'},undoStack:[],
 escapeHtml:s=>s.replaceAll('<','&lt;'),canConnectNodes:()=>true,canConnect:()=>true,screenToWorld:()=>({x:0,y:0}),
 pushUndo(){context.undoStack.push(JSON.parse(JSON.stringify({nodes:context.nodes,connections:context.connections})));},
 uid:()=> 'new-edge',render(){},scheduleSave(){},fitAllNodesViewport(){}};
const expose=`snapshot,fingerprint,apply,restoreSucceededRun,failureState,approvalCard,changePreview,enabledTextPlugins,openPluginMenu,clearBudgetInputs,run,prepare(value){candidate=value;sourceCanvas=canvas.id;base=fingerprint();panel={querySelector:()=>host};},prepareRun(elements){panel={querySelector:selector=>elements[selector.match(/"([^"]+)"/)[1]]};chatCanvasId=canvas.id;chat={messages:[],serverIds:[]};models=[{provider:'test',model:'model'}];},setChat(value){chat=value;},setApproval(value){approval=value;},state(){return {candidate,candidateMessageId,sourceCanvas,base,chat,approval};},`;
context.canvasHistory={snapshot:()=>context.undoStack.slice(),restore:stack=>{context.undoStack=stack.slice();}};vm.createContext(context);vm.runInContext(source.replace('        open, canvasLoaded:loadChat, canvasId:()=>chatCanvasId,', expose+'\n        open, canvasLoaded:loadChat, canvasId:()=>chatCanvasId,').replace('open:sidebar.open,','...sidebar,'),context);
const api=context.window.CanvasAgent;
(async()=>{
 const pluginDefinitions=[
  {typeId:'format',version:'1.0.0',title:'Format',execution:{kind:'host.text'}},
  {typeId:'format',version:'2.0.0',title:'Format',execution:{kind:'host.text'}},
  {typeId:'pipeline',version:'1.0.0',title:'Pipeline',execution:{kind:'host.pipeline'}},
  {typeId:'worker',version:'1.0.0',title:'Worker',execution:{kind:'worker.python'}},
 ];
 const plugins=api.enabledTextPlugins({definitions:pluginDefinitions,hashes:{'format@2.0.0':'x','pipeline@1.0.0':'y','worker@1.0.0':'z'}});
 assert.deepEqual(Array.from(plugins, plugin=>plugin.key),['format@2.0.0','pipeline@1.0.0']);
 assert.match(source,/pluginTools=delegation\?\[\]:\[\.\.\.selectedPlugins\]/);
 api.prepare(null);
 let menu, surface;
 const catalog={definitions:pluginDefinitions,hashes:{'format@2.0.0':'x','pipeline@1.0.0':'y'}};
 context.window.CanvasNodeCatalog={load:async()=>catalog};
 context.window.UIKit={menuSurface:(_menu, options)=>{
  assert.equal(options.closeOnSelect,false);
  surface={isOpen:false,open(){this.isOpen=true;},close(){this.isOpen=false;},destroy(){this.close();}};
  return surface;
 }};
 context.document.body={append(node){menu=node;}};
 context.document.createElement=()=>({children:[],style:{},classList:{toggle(){}},append(child){this.children.push(child);},setAttribute(key,value){this[key]=value;},remove(){}});
 host.getBoundingClientRect=()=>({left:0,bottom:10});host.setAttribute=()=>{};host.isConnected=true;
 await api.openPluginMenu();
 assert.equal(surface.isOpen,true);
 const [heading, formatter, pipeline]=menu.children;
 assert.match(formatter.textContent,/2\.0\.0/);
 formatter.onclick();pipeline.onclick();
 assert.equal(heading.textContent,'已启用的文本插件 · 2/8');
 assert.equal(host.textContent,'插件 · 2');
 await api.openPluginMenu();
 assert.equal(surface.isOpen,false);
 delete catalog.hashes['format@2.0.0'];
 await api.openPluginMenu();
 assert.equal(host.textContent,'插件 · 1');
 assert.equal(menu.children.length,2);
 assert.equal(menu.children[1]['aria-checked'],'true');
 pluginDefinitions[2].contributions={card:{title:'流水线用法',body:'格式化文本'}};
 const previews=[];
 context.window.CanvasComfyBuilds={openPluginPreview:async(key,hash,isCurrent)=>{
  previews.push({key,hash,current:isCurrent()});
 }};
 await api.openPluginMenu();
 await api.openPluginMenu();
 assert.equal(menu.children.at(-2).textContent,'插件卡片');
 assert.equal(menu.children.at(-1).textContent,'流水线用法 · 1.0.0');
 await menu.children.at(-1).onclick();
 assert.deepEqual(previews,[{key:'pipeline@1.0.0',hash:'y',current:true}]);
 assert.equal(surface.isOpen,false);
 assert.equal(host.textContent,'插件 · 1','opening the card preserves the existing tool selection');
 pluginDefinitions[2].contributions.page={title:'流水线说明',body:'页面内容'};
 context.window.CanvasComfyBuilds.pluginPageLink=(definition,hash,className,label)=>({definition,hash,className,textContent:label});
 await api.openPluginMenu();
 assert.equal(menu.children.at(-2).textContent,'插件页面');
 assert.equal(menu.children.at(-1).textContent,'流水线说明 · 1.0.0');
 assert.equal(menu.children.at(-1).hash,'y');
 menu.children.at(-1).onclick();
 assert.equal(surface.isOpen,false);
 const snap=api.snapshot();snap.connections[0].bindings[0].source='mutated';assert.equal(context.connections[0].bindings[0].source,'old','snapshot must not share bindings');
 const bindings=[{source:'original',target:'photo'},{source:'mask',target:'alpha',index:0}];
 api.prepare({summary:'映射',nodes:[],connections:[{from:'a',to:'b',bindings}]});
 assert(api.changePreview().includes('mask[0]'));const before=api.fingerprint();context.connections[0].bindings[0].source='changed';assert.notEqual(api.fingerprint(),before);
 await assert.rejects(api.apply(),/画布已发生变化/);
 api.prepare({summary:'映射',nodes:[],connections:[{from:'a',to:'b',bindings}]});await api.apply();
 assert.equal(context.connections.length,1);assert.deepEqual(JSON.parse(JSON.stringify(context.connections[0].bindings)),bindings);
 assert.equal(context.connections[0].id,'edge');assert.equal(context.nodes[1].extensionPortOutputs,undefined);
 bindings[0].source='mutated';assert.equal(context.connections[0].bindings[0].source,'original');
 assert.equal(context.undoStack[0].connections[0].bindings[0].source,'changed');
 context.connections=[];api.prepare({summary:'新连线',nodes:[],connections:[{from:'a',to:'b',bindings:[{source:'mask',target:'alpha'}]}]});await api.apply();assert.equal(context.connections[0].bindings[0].source,'mask');
 context.nodes[1].running=true;api.prepare({summary:'运行保护',nodes:[],connections:[{from:'a',to:'b',bindings:[{source:'other',target:'alpha'}]}]});await assert.rejects(api.apply(),/正在运行/);assert.equal(context.connections[0].bindings[0].source,'mask');
 const longParameters='x'.repeat(5000)+'-approval-tail';api.setApproval({name:'Tool',risk:'mutating',parameters:{prompt:'保留提示词',details:longParameters}});
 const approvalHtml=api.approvalCard();assert(approvalHtml.includes('查看完整参数'));assert(approvalHtml.includes('-approval-tail'),'approval parameters must not be sliced');
 const failure=(error,extra={})=>api.failureState(error,{responseReceived:true,streamReadError:false,incompleteStream:false,requestStop:{requested:false,failed:false},...extra});
 assert.equal(failure(new TypeError('断流'),{streamReadError:true}).status,'disconnected');
 assert.equal(failure(new Error('EOF'),{incompleteStream:true}).status,'disconnected');
 assert.equal(failure(new TypeError(' fetch failed '),{responseReceived:false}).status,'failed');
 assert.equal(failure(new Error('服务端错误')).status,'failed');
 assert.equal(failure(new DOMException('停止','AbortError'),{requestStop:{requested:true,failed:false}}).status,'interrupted');
 assert.equal(failure(new DOMException('停止','AbortError'),{requestStop:{requested:true,failed:true}}).status,'disconnected');
 assert.equal(failure(new DOMException('切换画布','AbortError')).status,'disconnected');
 const proposal={summary:'恢复方案',nodes:[],updates:[],connections:[]};
 const successful=(value=proposal,extra={})=>({status:'succeeded',target:{canvas_id:'canvas'},canvas_matches:true,report:{text:'后台完成',trace:[{name:'fixture.tool',status:'completed'}],proposal:value},...extra});
 const restored={id:'restored',role:'assistant',status:'disconnected',text:'',trace:[]};
 api.setChat({messages:[restored]});assert.equal(api.restoreSucceededRun(restored,successful(null),api.fingerprint()),true);
 assert.equal(restored.status,'completed');assert.equal(restored.text,'后台完成');assert.equal(restored.trace[0].name,'fixture.tool');
 api.setChat({messages:[restored]});assert.equal(api.restoreSucceededRun(restored,successful(),api.fingerprint()),true);
 assert.equal(restored.status,'proposed');assert.equal(api.state().candidate,proposal);assert.equal(api.state().candidateMessageId,restored.id);assert.equal(api.state().base,api.fingerprint());
 const checkedFingerprint=api.fingerprint();context.nodes[0].x+=1;api.setChat({messages:[restored]});
 api.restoreSucceededRun(restored,successful(),checkedFingerprint);assert.equal(restored.status,'expired');assert.equal(api.state().candidate,null,'a changed canvas must not adopt the recovered proposal');
 api.setChat({messages:[restored,{id:'later',role:'user',text:'后续'}]});api.restoreSucceededRun(restored,successful(),api.fingerprint());assert.equal(restored.status,'superseded');
 api.setChat({messages:[restored]});api.restoreSucceededRun(restored,successful(proposal,{canvas_matches:false}),api.fingerprint());assert.equal(restored.status,'expired');
 api.restoreSucceededRun(restored,successful(proposal,{target:{canvas_id:'other'}}),api.fingerprint());assert.equal(restored.status,'expired');
 api.restoreSucceededRun(restored,successful({nodes:{},connections:[]}),api.fingerprint());assert.equal(restored.status,'completed');
 api.restoreSucceededRun(restored,successful(),api.fingerprint());assert.equal(restored.status,'proposed');context.nodes[0].x+=1;await assert.rejects(api.apply(),/画布已发生变化/);
 const inputs=Object.fromEntries(['prompt','tool-mode','enable-web','budget-tokens','budget-amount','budget-currency','references','messages','notice','run','stop'].map(id=>[id,{...host,style:{},dataset:{},value:''}]));
 inputs['tool-mode'].value='execute';
 context.window.CanvasAgentState={fileCommand:()=>null,browserCommand:()=>null,history:()=>[],save(){}};
 let id=0;
 Object.assign(context,{clearTimeout,setTimeout:()=>0,AbortController,TextDecoder,crypto:{randomUUID:()=>`id-${++id}`}});
 const requests=[];
 context.fetch=async(url,options)=>{
  assert.equal(url,'/api/mcp/agent');
  requests.push(JSON.parse(options.body));
  return {ok:true,headers:new Headers(),body:{getReader:()=>({read:async()=>({done:true,value:new TextEncoder().encode('{"type":"result","text":"完成"}\n')})})}};
 };
 api.prepareRun(inputs);
 inputs.prompt.value='预算留空';await api.run();
 assert.equal(Object.hasOwn(requests[0],'maxTokens'),false);
 assert.equal(Object.hasOwn(requests[0],'maxCost'),false);
 inputs.prompt.value='填写预算';inputs['budget-tokens'].value='2000';inputs['budget-amount'].value='0.025';inputs['budget-currency'].value='cny';
 await api.run();
 assert.equal(requests[1].maxTokens,2000);
 assert.deepEqual(requests[1].maxCost,{amount:'0.025',currency:'CNY'});
 inputs.prompt.value='费用超出允许值';inputs['budget-amount'].value='1000000000.000000001';
 await assert.rejects(api.run(),/费用上限/);
 assert.equal(requests.length,2);
 assert.equal(inputs.prompt.value,'费用超出允许值');
 api.clearBudgetInputs();assert.equal(inputs['budget-amount'].value,'');
 console.log('CANVAS_AGENT_PORTS_OK');
})().catch(error=>{console.error(error);process.exitCode=1;});
