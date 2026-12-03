const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const requests=[];
let reject=false,workflowLoaded='';
const context={window:{},document:{},URLSearchParams,JSON,Map,
    comfyWorkflows:[{name:'custom/old.json'}],comfyWorkflowCache:{},
    fetch:async(url,options)=>{
        requests.push({url,body:options?.body?JSON.parse(options.body):null});
        if(url.startsWith('/api/mcp/'))return {ok:!reject,json:async()=>reject?{detail:'未通过测试'}:{workflowName:'custom/ai-test.json',params:{steps:12,prompt:'商品图'},title:'商品处理',nodeDefinition:{typeId:'comfy.test',version:'1.0.0',title:'商品处理',execution:{kind:'comfy.workflow',workflowName:'custom/ai-test.json'}}}};
        return {ok:true,json:async()=>({workflows:[{name:'custom/ai-test.json',title:'商品处理'}]})};
    },
    ensureComfyWorkflow:async name=>(workflowLoaded=name,{config:{fields:[{id:'steps',default:12}]}})
};
vm.createContext(context);vm.runInContext(fs.readFileSync('static/js/canvas-comfy-builds.js','utf8')
    .replace('window.CanvasComfyBuilds={mount,','window.CanvasComfyBuilds={contributedCards,mount,'),context);
context.window.CanvasNodeCatalog={load:async()=>({hashes:{'comfy.test@1.0.0':'tested-hash'}})};
(async()=>{
    const api=context.window.CanvasComfyBuilds,fields={comfyBuildId:'build-1',comfyRevision:'revision-1'};
    const dialogs=[],mounted=[],alerts=[];
    context.alert=message=>alerts.push(message);
    context.document.getElementById=id=>id==='workflowTransferModal' ? {classList:{contains:()=>true}} : null;
    context.document.body={append(dialog){dialogs.push(dialog);}};
    context.document.createElement=tag=>({tag,style:{},children:[],
        append(...nodes){this.children.push(...nodes);},
        addEventListener(name,fn){this[name+'Event']=fn;},
        showModal(){this.open=true;},close(){this.open=false;this.closeEvent?.();},remove(){this.removed=true;},
    });
    const card={title:'A < B',body:'第一行\n第二行'};
    const cards=api.contributedCards({definitions:[
        {typeId:'plugin',version:'1.0.0',contributions:{card}},
        {typeId:'plugin',version:'2.0.0',contributions:{card}},
    ],hashes:{'plugin@2.0.0':'enabled'}});
    assert.equal(cards.length,1);
    assert.equal(cards[0].children[0].children[0].textContent,'A < B');
    assert.equal(cards[0].children[0].children[1].textContent,'plugin@2.0.0');
    assert.equal(cards[0].children[1].textContent,card.body);
    const [pageCard]=api.contributedCards({definitions:[
        {typeId:'page',version:'1.0.0',contributions:{page:{title:'插件用法',body:'说明'}}},
    ],hashes:{'page@1.0.0':'page-hash'}});
    const pageLink=pageCard.children.at(-1).children[0];
    assert.equal(pageLink.tag,'a');
    assert.equal(pageLink.href,'/api/mcp/node-plugin/page/1.0.0/page?definition_hash=page-hash');
    assert.equal(pageLink.target,'_blank');
    assert.equal(pageLink.rel,'noopener noreferrer');

    const plugin={typeId:'form',version:'1.0.0',title:'表单',fields:[{id:'mode',default:'first'}],
        contributions:{card},ui:{kind:'isolated.form',html:'<section></section>',css:'',height:160}};
    const installed={definitions:[plugin],hashes:{'form@1.0.0':'installed-hash'}};
    const [formCard]=api.contributedCards(installed);
    const formButton=formCard.children.at(-1).children[0];
    assert.equal(formButton.textContent,'查看表单');
    context.window.CanvasNodeCatalog.load=async()=>installed;
    context.window.CanvasPluginUI={mount(...args){mounted.push(args);return {tag:'iframe'};}};
    await formButton.onclick();
    assert.equal(dialogs.length,1);
    assert.equal(dialogs[0].open,true);
    assert.deepEqual(dialogs[0].children.map(node=>node.tag),['article','iframe','button']);
    assert.equal(dialogs[0].children[0].children[1].textContent,card.body);
    assert.equal(mounted[0][0],plugin);
    assert.equal(mounted[0][1].mode,'first');
    assert.equal(mounted[0].length,3,'preview does not register an execution callback');
    await dialogs[0].children.at(-1).onclick();
    assert.equal(dialogs[0].removed,true);
    context.window.CanvasNodeCatalog.load=async()=>({...installed,hashes:{}});
    await formButton.onclick();
    assert.equal(alerts.length,1);
    assert.match(alerts[0],/不可用/);
    assert.equal(dialogs.length,1,'a version disabled since listing cannot be opened');
    const [workerCard]=api.contributedCards({...installed,definitions:[{...plugin,ui:{kind:'isolated.worker'}}]});
    assert.equal(workerCard.children.length,2,'worker plugin cards do not offer the form preview');
    context.window.CanvasNodeCatalog.load=async()=>({...installed,definitions:[{...plugin,ui:{kind:'isolated.worker'}}]});
    await api.openPluginPreview('form@1.0.0','installed-hash',()=>true);
    assert.deepEqual(dialogs[1].children.map(node=>node.tag),['article','button']);
    assert.equal(mounted.length,1);
    await api.openPluginPreview('form@1.0.0','installed-hash',()=>false);
    assert.equal(dialogs.length,2,'closing the source panel prevents a late preview dialog');
    context.window.CanvasNodeCatalog.load=async()=>({hashes:{'comfy.test@1.0.0':'tested-hash'}});
    const artifact=await api.prepare(fields,'canvas-1');
    assert.equal(requests[0].body.canvasId,'canvas-1','publication is scoped to the original canvas');
    assert.equal(requests[0].body.revision,'revision-1');assert.equal(workflowLoaded,'custom/ai-test.json');
    const node={type:'comfy',mode:'text',comfyParams:{old:5}};api.configure(node,artifact,fields);
    assert.equal(node.mode,'custom','reuse native custom workflow mode');
    assert.equal(node.comfyWorkflow,'custom/ai-test.json');assert.equal(node.comfyParams.steps,12);
    assert.equal(node.comfyParams.old,undefined,'parameters come from the tested revision');
    assert.equal(node.comfyBuildId,'build-1');
    const saved=JSON.parse(JSON.stringify(node));assert.equal(saved.comfyRevision,'revision-1');
    assert.equal(saved.comfyNodeDefinition.title,'商品处理');
    assert.equal(saved.comfyDefinitionHash,'tested-hash');
    const second={type:'comfy'};api.configure(second,artifact,fields);second.comfyParams.steps=25;
    second.comfyNodeDefinition.title='本地变动';
    assert.equal(node.comfyParams.steps,12,'instances do not share parameters');
    assert.equal(node.comfyNodeDefinition.title,'商品处理','instances do not share definition objects');
    reject=true;const count=requests.length;
    await assert.rejects(api.prepare(fields,'canvas-1'),/未通过测试/);
    assert.equal(requests.length,count+1,'failed publication never refreshes or silently adopts another workflow');
    console.log('CANVAS_COMFY_BUILDS_OK');
})().catch(error=>{console.error(error);process.exitCode=1;});
