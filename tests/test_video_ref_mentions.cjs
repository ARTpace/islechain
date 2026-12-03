const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('static/app/litevideo.html', 'utf8');
function element() {
    const classes = new Set(), events = {};
    return {dataset:{}, style:{}, value:'你好@', selectionStart:3, events, offsetHeight:60,
        classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x),toggle(x,on){on?classes.add(x):classes.delete(x);}},
        addEventListener(name,fn){(events[name] ||= []).push(fn);},
        fire(name,event={}){for(const fn of events[name]||[]) fn(event);},
        getBoundingClientRect:()=>({left:20,top:30,width:300}),querySelectorAll:()=>[],
        contains:()=>false,focus(){this.focused=true;},dispatchEvent(e){this.fire(e.type);},
        setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;}};
}
let inserted = [], deleted = 0;
const range = {startContainer:{},startOffset:3,cloneRange(){return this;},
    getBoundingClientRect:()=>({left:50,top:40,bottom:60}),setStart(){},setEnd(){},
    deleteContents(){deleted++;},insertNode(node){inserted.push(node);},setStartAfter(){},collapse(){}};
const selection = {rangeCount:1,getRangeAt:()=>range,removeAllRanges(){},addRange(){}};
const documentEvents = {};
const context = {window:{innerHeight:800,innerWidth:1000,getSelection:()=>selection},
    document:{addEventListener(name,fn){(documentEvents[name] ||= []).push(fn);},createRange:()=>range,
        createElement:()=>({firstChild:{chip:true}}),createTextNode:text=>({text})},
    Event:class {constructor(type){this.type=type;}},
    collectRefMentions:q=>q==='none'?[]:[{token:'@图1'},{token:'@图2'}],
    renderRefMentionItemsHtml:()=>'<items>',_refArray:()=>[{}],_refToken:()=> '@图1',
    getCaretCoordinates:()=>({left:40,top:10,height:20}),
    _editableTextBefore:()=> '你好@',_editableRangeBeforeCursor:()=>range,_renderPromptChip:()=>'<chip>'};
vm.createContext(context);
vm.runInContext(html.slice(html.indexOf('function bindRefMentionMenu('),html.indexOf('// 悬停 chip')),context);
vm.runInContext(html.slice(html.indexOf('function bindRefMention(textareaEl'),html.indexOf('// ============= Lightbox')),context);
const input=element(), menu=element();
context.bindRefMention(input,menu); context.bindRefMention(input,menu);
assert.equal(input.events.input.length,1,'binding remains idempotent');
input.fire('input'); assert(menu.classList.contains('open'));
assert.equal(menu.style.left,'60px'); assert.equal(menu.style.top,'64px');
function key(value){input.fire('keydown',{key:value,preventDefault(){},stopPropagation(){}});}
key('ArrowDown'); key('Enter');
assert.equal(input.value,'你好@图2 ');assert.equal(input.selectionStart,6);
assert(!menu.classList.contains('open'));
input.value='@';input.selectionStart=1; input.fire('input');key('Escape');
assert(!menu.classList.contains('open'));
input.fire('input'); menu.fire('click',{target:{closest:()=>({dataset:{t:'image',i:'0'}})}});
assert.equal(input.value,'@图1 ');
const editable=element(), richMenu=element();editable.contains=()=>true;
context.bindRefMentionEditable(editable,richMenu);editable.fire('input');
assert(richMenu.classList.contains('open'));assert.equal(richMenu.style.top,'64px');
editable.fire('keydown',{key:'Tab',preventDefault(){},stopPropagation(){}});
assert.equal(deleted,1);assert.equal(inserted[0].chip,true);assert.equal(inserted[1].text,' ');
assert.equal(editable.focused,true);
assert.equal((html.match(/function _initRefLightbox\(/g)||[]).length,1);
console.log('Textarea/rich-text reference insertion, keyboard, click, placement and binding passed');
