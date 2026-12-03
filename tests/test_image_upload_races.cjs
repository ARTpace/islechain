const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const pending=[],readers=[],states=[],errors=[],uploaded=[];
const preview={src:'',classList:{add(){}}};
const context={window:{UIKit:{toast:()=>{}}},AbortController,
    FormData:class{append(){}},FileReader:class{constructor(){readers.push(this);}readAsDataURL(){}abort(){this.aborted=true;}},
    fetch:(url,options)=>new Promise(resolve=>pending.push({resolve,signal:options.signal}))};
vm.createContext(context);vm.runInContext(fs.readFileSync('static/modules/upload-zone.js','utf8'),context);
const upload=context.window.UploadZone.createImageUploader({preview,onChange:v=>states.push(v),onUploaded:v=>uploaded.push(v),onError:e=>errors.push(e)});
(async()=>{
    const first=upload({type:'image/png'}),second=upload({type:'image/png'});
    assert(pending[0].signal.aborted);assert(readers[0].aborted);
    pending[1].resolve({ok:true,json:async()=>({files:[{comfy_name:'new.png'}]})});await second;
    readers[1].onload({target:{result:'new-preview'}});
    pending[0].resolve({ok:true,json:async()=>({files:[{comfy_name:'old.png'}]})});await first;
    readers[0].onload({target:{result:'old-preview'}});
    assert.equal(states.at(-1),'new.png');assert.equal(preview.src,'new-preview');assert.deepEqual(uploaded,['new.png']);
    const failed=upload({type:'image/png'});pending[2].resolve({ok:false,status:503});await failed;
    assert.equal(errors.length,1);assert.equal(states.at(-1),null);
    const empty=upload({type:'image/png'});pending[3].resolve({ok:true,json:async()=>({files:[]})});await empty;
    assert.equal(errors.length,2);
    console.log('Shared upload: overlapping requests, late preview, empty response and HTTP failure passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
