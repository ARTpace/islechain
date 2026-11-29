const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
function element() {
    return {style:{}, attrs:{}, children:[], events:{}, classList:{add(){},remove(){}},
        setAttribute(k,v){this.attrs[k]=v;},getAttribute(k){return this.attrs[k] || null;},
        appendChild(child){this.children.push(child);}, addEventListener(k,fn){this.events[k]=fn;},
        querySelector(){return null;}};
}
const document = element(); document.head = element();
document.createElement = element; document.getElementById = () => null;
const window = {};
let mutation;
vm.runInNewContext(fs.readFileSync('static/modules/upload-zone.js','utf8'), {
    window, document, MutationObserver: class {constructor(fn){mutation=fn;} observe(){};}
});
const zone=element(),input=element(),preview=element(); input.value='photo.png';
let busy=false, clears=0;
window.UploadZone.bindClear(zone,input,()=>{clears++;preview.attrs.src='';},{preview,isBusy:()=>busy});
const button=zone.children[0];
assert.equal(button.hidden,true);
preview.attrs.src='image.png';mutation();assert.equal(button.hidden,false);
let stopped=false;
const event={preventDefault(){},stopPropagation(){stopped=true;}};
busy=true;button.events.click(event);assert.equal(clears,0);
busy=false;button.events.click(event);
assert.equal(clears,1);assert(stopped);assert.equal(input.value,'');assert.equal(button.hidden,true);
assert(button.innerHTML.includes('<svg'));
console.log('Upload clear: visibility, busy guard, state callback, input reset and SVG passed');

// Bind the actual page initialization block: synchronous busy checks must not hit TDZ.
const html=fs.readFileSync('static/app/kuotu.html','utf8');
const start=html.indexOf('        const uploadZone =');
const end=html.indexOf('        async function handleFileUpload',start);
const declarations=html.slice(html.indexOf('        let uploadedImageName ='),start).match(/let (?:uploadedImageName|isGenerating) = [^;]+;/g).join('\n');
const dom={};
for(const id of ['uploadZone','fileInput','preview','sizeInput','seedInput','scaleEnabledToggle','mainGenBtn'])dom[id]=element();
let bound=false,received=[];
window.UploadZone.bind(dom.uploadZone,dom.fileInput,file=>{received.push(file);});
dom.fileInput.click=()=>{bound=true;};
dom.uploadZone.events.click();assert(bound);
const file={type:'image/png'};
dom.uploadZone.events.drop({preventDefault(){},dataTransfer:{files:[file]}});
document.events.paste({preventDefault(){},clipboardData:{items:[{type:'image/png',getAsFile:()=>file}]}});
dom.fileInput.events.change({target:{files:[file]}});
assert.equal(received.length,3);
vm.runInNewContext(declarations+'\n'+html.slice(start,end),{
 document:{getElementById:id=>dom[id],querySelector:()=>dom.uploadZone},
 OutpaintEditor:{bind:()=>({clear(){}})},UploadZone:{bind:(zone,input,handler,options)=>{assert.equal(options.isBusy(),false);}},
 handleFileUpload(){},updateGenButtonState(){},setStatus(){}
});
console.log('Upload entry points and actual page initialization passed');
