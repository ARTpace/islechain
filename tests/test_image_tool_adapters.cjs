const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const baseline=process.argv[2];
function environment(scale=true) {
    const controls={padLeft:{value:'64'},padRight:{value:'128'},padTop:{value:'0'},padBottom:{value:'32'},
        scaleEnabledToggle:{checked:scale},cutoutTarget:{value:'subject'},maskBlurVal:{textContent:'3'},maskOffsetVal:{textContent:'4'},
        invertOutputBtn:{classList:{contains:()=>false}},refineFgBtn:{classList:{contains:()=>true}}};
    let submitted,adapter;
    const placeholder={remove(){}};
    const context={window:{},tool:{submit:async workflow=>{submitted=JSON.parse(JSON.stringify(workflow));return {promptId:'task',imageUrl:'/view'};}},
        ComfyTool:{imageTask:(tool,options)=>{adapter=options;return {run(){}};}},
        document:{getElementById:id=>controls[id]||{prepend(){}},querySelector:()=>placeholder},
        uploadedImageName:'test-input.png',promptInput:{value:'test prompt'},seedInput:{value:'1234'},sizeInput:{value:'2048'},
        modelSelect:{value:'test-model'},bgSelect:{value:'Alpha'},cutoutTargetModels:new Set(),
        isGenerating:false,currentPromptId:null,UIKit:{toast:message=>{throw Error(message);}},
        startProgress(){},setLoading(){},updateRealProgress(){},completeProgress(){},hideProgress(){},
        createPlaceholder:()=>placeholder,saveToUserOutput:async()=>'/saved.png',GalleryList:{pushNewImage(){}},
        getResult:async()=>true,setTimeout(){},fetch:async url=>({ok:true,json:async()=>url==='/api/image-cutout/workflow'?{workflow:{5:{inputs:{}},8:{inputs:{}}}}:{url:'/saved.png'}})};
    vm.createContext(context);
    vm.runInContext(fs.readFileSync('static/modules/comfy-tool-runtime.js','utf8'),context);
    context.ComfyTool.refinementWorkflow=context.window.ComfyTool.refinementWorkflow;
    return {context,submitted:()=>submitted,adapter:()=>adapter};
}
function config(source,env) {
    const match=source.match(/^        const WORKFLOW_CONFIG = \{[\s\S]*?^        \};/m);assert(match);
    vm.runInContext(match[0],env.context);
}
(async()=>{
    for(const name of ['2dstyle','cgstyle','kuotu','rmbg','textmatting']) for(const scale of name==='kuotu'?[true,false]:[true]) {
        const file='static/app/'+name+'.html',source=fs.readFileSync(file,'utf8'),env=environment(scale);config(source,env);
        const start=source.indexOf('        const imageTask ='),end=source.indexOf('        function handleRender()',start);
        assert(start>=0&&end>start);vm.runInContext(source.slice(start,end),env.context);
        const spec=await env.adapter().build();
        assert.equal(env.adapter().type,name);assert(spec.workflow);assert.equal(env.adapter().ready(),true);
        assert.equal(name==='rmbg'?spec.record.model:spec.record.prompt,name==='rmbg'?'test-model':name==='kuotu'?'移除绿色区域':'test prompt');
        if(baseline) {
            const old=fs.readFileSync(path.join(baseline,file),'utf8'),legacy=environment(scale);config(old,legacy);
            const a=old.indexOf('        async function handleRender()');assert(a>=0);
            const next=/^        (?:async )?function \w+/m.exec(old.slice(a+10));assert(next);
            vm.runInContext(old.slice(a,a+10+next.index),legacy.context);await legacy.context.handleRender();
            assert.deepEqual(JSON.parse(JSON.stringify(spec.workflow)),legacy.submitted(),name+' must preserve exact submitted workflow');
        }
        assert(!source.includes('function createPlaceholder('));assert(!source.includes('async function getResult('));
    }
    console.log('Five image adapters: parameter mapping, scale branches and'+(baseline?' exact pre-migration workflow parity':' workflow construction')+' passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
