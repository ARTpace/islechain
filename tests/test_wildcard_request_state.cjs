const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('static/setting/wildcard-settings.html','utf8');
function extract(name){
    const pattern=new RegExp('^    (?:async )?function '+name+'\\(','m');
    const start=html.search(pattern);assert(start>=0,name);
    const rest=html.slice(start),end=rest.indexOf('\n    }');assert(end>=0);
    return rest.slice(0,end+6);
}
function setup(){
    const nodes=new Map(),requests=[],messages=[];
    const $=id=>{if(!nodes.has(id))nodes.set(id,{value:'',textContent:'',disabled:false,focus(){},setSelectionRange(){}});return nodes.get(id);};
    const scope=vm.createContext({$,window:{},editorVersion:0,editorLoading:false,saving:false,editing:null,allTypes:[],selected:new Set(),
        UIKit:{busy:(el,on)=>el.disabled=on},toast:msg=>messages.push(msg),renderList(){},builtinSet:()=>new Set(),escapeHtml:s=>s,
        api:(method,path,body)=>new Promise((resolve,reject)=>requests.push({method,path,body,resolve,reject}))});
    vm.runInContext(fs.readFileSync('static/modules/request-control.js','utf8'),scope);
    scope.runRead=scope.window.RequestControl.gate();
    scope.runAction=scope.window.RequestControl.gate();
    for(const name of ['loadList','performLoadList','clearEditor','openEditor','save','roll','performRoll','validate','performValidate'])vm.runInContext(extract(name),scope);
    return {scope,$,requests,messages};
}
(async()=>{
    let {scope,$,requests,messages}=setup();
    const a=scope.openEditor('a'),b=scope.openEditor('b');await Promise.resolve();
    requests[1].resolve({text:'B',count:1});await b;
    requests[0].resolve({text:'A',count:1});await a;
    assert.equal($('wcText').value,'B');assert.equal(scope.editing,'b');
    const old=scope.openEditor('a');await Promise.resolve();scope.clearEditor();
    requests[2].resolve({text:'old',count:1});await old;
    assert.equal($('wcText').value,'');assert.equal(scope.editing,null);
    const failure=scope.openEditor('a');await Promise.resolve();scope.clearEditor();requests[3].reject(new Error('old'));await failure;
    assert.equal(messages.length,0,'obsolete open failure stays silent');
    const list=scope.loadList(),duplicate=scope.loadList();await Promise.resolve();
    assert.equal(requests.length,5,'list reads share in-flight request');
    requests[4].resolve({builtin:{a:1}});await Promise.all([list,duplicate]);assert.equal($('btnReload').disabled,false);
    ({scope,$,requests,messages}=setup());
    $('wcName').value='a';$('wcText').value='first';
    const save=scope.save(false);await scope.save(false);
    assert.equal(requests.length,1,'button and keyboard cannot submit duplicate writes');
    assert.equal($('btnSave').disabled,true);
    scope.clearEditor();$('wcName').value='new';$('wcText').value='unsaved';
    requests[0].resolve({name:'a',count:1});await Promise.resolve();await Promise.resolve();
    // Saving refreshes the catalog, without replacing a new editor draft.
    for(let i=0;i<5&&requests.length<2;i++)await Promise.resolve();
    assert.equal(requests[1].method,'GET');requests[1].resolve({imported:{a:1}});await save;
    assert.equal($('wcName').value,'new');assert.equal($('wcText').value,'unsaved');assert.equal(scope.editing,null);
    assert.equal($('btnSave').disabled,false);assert.equal($('btnSaveNew').disabled,false);
    const failed=scope.save(false);requests[2].reject(Object.assign(new Error('forbidden'),{status:403}));await failed;
    assert.equal(requests.length,3,'non-404 update failure must not create a new type');assert.equal(scope.saving,false);
    ({scope,$,requests,messages}=setup());
    scope.selected.add('a');const roll=scope.roll(),again=scope.roll();await Promise.resolve();
    assert.equal(requests.length,1);scope.selected.clear();requests[0].resolve({combined:'old'});await Promise.all([roll,again]);
    assert.equal($('resultBox').textContent,'');assert.equal($('btnRoll').disabled,false);
    $('validateInput').value='old';const validation=scope.validate(),same=scope.validate();await Promise.resolve();
    assert.equal(requests.length,3,'duplicate validation shares both parallel reads');$('validateInput').value='new';
    requests[1].resolve({warnings:[]});requests[2].resolve({resolved:'obsolete'});await Promise.all([validation,same]);
    assert.equal($('validateBox').textContent,'');assert.equal($('btnValidate').disabled,false);
    for(const m of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi))if(!/\bsrc\s*=/.test(m[1]))new vm.Script(m[2]);
    console.log('wildcard request state: passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
