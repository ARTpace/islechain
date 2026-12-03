const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
function setup() {
    const elements = [], opener = {focus(){this.focused=true;}};
    const document = {activeElement:opener,body:{appendChild(el){el.parentNode=this;},removeChild(el){el.parentNode=null;}},
        createElement(tag){const el={tag,style:{},children:[],events:{},value:'',appendChild(x){this.children.push(x);},
            addEventListener(name,fn){this.events[name]=fn;},focus(){this.focused=true;},select(){this.selected=true;},showModal(){this.open=true;},close(){this.open=false;}};elements.push(el);return el;}};
    const context = {window:{},document};vm.createContext(context);
    vm.runInContext(fs.readFileSync('static/modules/text-dialog.js','utf8'),context);
    return {ask:context.window.StudioTextDialog.ask,elements,opener};
}
(async()=>{
    for(const result of ['', '  kept  ', '你好']) {
        const {ask,elements,opener}=setup();const done=ask({value:'old',maxlength:64});
        const input=elements.find(e=>e.tag==='input'),ok=elements.filter(e=>e.tag==='button')[1];
        assert(input.focused&&input.selected);assert.equal(input.maxLength,64);
        input.value=result;ok.events.click();assert.equal(await done,result);assert(opener.focused);
    }
    for(const action of ['cancel','escape','backdrop','enter']) {
        const {ask,elements}=setup();const done=ask({value:'unchanged'},{dialog:'su-ask-dialog'});
        const input=elements.find(e=>e.tag==='input'),dialog=elements[0];assert.equal(dialog.className,'su-ask-dialog');
        if(action==='cancel')dialog.events.cancel({preventDefault(){}});
        if(action==='escape'||action==='enter')input.events.keydown({key:action==='enter'?'Enter':'Escape',preventDefault(){}});
        if(action==='backdrop')dialog.events.click({target:dialog});
        assert.equal(await done,action==='enter'?'unchanged':null);assert.equal(dialog.parentNode,null);
    }
    for(const path of ['static/app/tts.html','static/app/skill-library.html','static/setting/api-settings.html','static/setting/comfyui-settings.html']) {
        const source=fs.readFileSync(path,'utf8');assert(source.indexOf('text-dialog.js')<source.indexOf('StudioTextDialog.ask'));
        assert(!source.includes('function askText('));
    }
    console.log('Shared dialog: exact/empty input, Enter, Escape, backdrop, focus and custom styling passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
