const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('static/app/rmbg.html', 'utf8');
const source = html.slice(html.indexOf('        const uploadImage ='), html.indexOf('        // 高级参数控制'));
const elements = Object.fromEntries(['clearImgBtn','preview','fileInput','statusText','dotColor'].map(id => [id,{style:{},value:'photo.png',src:'',classList:{add(){},remove(){}}}]));
let resolveUpload;
const readers = [];
const context = {
    window:{},
    document:{getElementById:id=>elements[id]}, preview:elements.preview, mainGenBtn:{},
    uploadedImageName:null, isGenerating:false, AbortController, FormData:class {append(){}},
    FileReader:class {constructor(){readers.push(this);} readAsDataURL(){} abort(){}},
    fetch:()=>new Promise(resolve=>{resolveUpload=resolve;}),
    alert:message=>{throw new Error(message);}
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/modules/upload-zone.js','utf8'),context);
context.UploadZone=context.window.UploadZone;
vm.runInContext(source,context);
(async()=>{
    const pending=context.handleFileUpload({type:'image/png'});
    assert.equal(elements.clearImgBtn.style.display,'flex','clear is visible during upload');
    readers[0].onload({target:{result:'data:image/png;base64,test'}});
    context.clearImage({stopPropagation(){}});
    assert.equal(elements.preview.src,'');
    assert.equal(elements.fileInput.value,'');
    readers[0].onload({target:{result:'stale'}});
    resolveUpload({ok:true,json:async()=>({files:[{comfy_name:'stale.png'}]})});
    await pending;
    assert.equal(elements.preview.src,'');
    assert.equal(context.uploadedImageName,null);
    assert.equal(elements.clearImgBtn.style.display,'none');
    assert.equal(elements.statusText.innerText,'已清除');
    assert.equal(context.mainGenBtn.disabled,true);
    const button=html.match(/<button[^>]*id="clearImgBtn"[^>]*>/)[0];
    assert(!button.includes('opacity-0'),'clear is not hover-only');
    const failed = context.handleFileUpload({type:'image/png'});
    resolveUpload({ok:false,status:500});
    await failed;
    assert.equal(context.uploadedImageName,null);
    assert.equal(context.mainGenBtn.disabled,false,'ComfyUI upload failure leaves local cutout available');
    context.clearImage({stopPropagation(){}});
    assert.equal(context.mainGenBtn.disabled,true);
    console.log('RMBG clear: pending upload, stale response/preview and file reset passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
