const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
function events(target={}) {
    const listeners=new Map();
    return Object.assign(target, {listeners,
        addEventListener(type,fn){if(!listeners.has(type))listeners.set(type,new Set());listeners.get(type).add(fn);},
        removeEventListener(type,fn){listeners.get(type)?.delete(fn);},
        emit(type,event){for(const fn of [...(listeners.get(type)||[])])fn(event);}
    });
}
const document=events({activeElement:null,body:{}}), window=events({innerWidth:320,innerHeight:240});
const scope=vm.createContext({window,document});
vm.runInContext(fs.readFileSync('static/modules/ui-kit.js','utf8'),scope);
function node(tag='BUTTON') {
    const attrs=new Map();
    return events({tagName:tag,style:{},isConnected:true,tabIndex:0,
        setAttribute:(k,v)=>attrs.set(k,v),getAttribute:k=>attrs.get(k)??null,hasAttribute:k=>attrs.has(k),
        focus(){document.activeElement=this;},getClientRects:()=>[{}],matches:()=>false,
        getBoundingClientRect:()=>({left:280,right:310,top:200,bottom:220}),
        contains(other){return this===other;}
    });
}
function menu() {
    const el=node('DIV'), a=node(), disabled=node(), b=node('DIV');disabled.disabled=true;
    el.offsetWidth=150;el.offsetHeight=120;
    el.querySelectorAll=()=>[a,disabled,b];el.contains=other=>[el,a,disabled,b].includes(other);
    for(const item of [a,disabled,b])item.closest=()=>item;
    b.click=()=>el.emit('click',{target:b});
    return {el,a,b};
}
const trigger=node(), one=menu();
const view=window.UIKit.menuSurface(one.el);
assert.equal(window.UIKit.menuSurface(one.el),view,'same element has one lifecycle');
view.open({x:319,y:239,anchor:true},trigger);
assert.equal(one.el.style.left,'162px');assert.equal(one.el.style.top,'76px','anchor flips above');
assert.equal(document.activeElement,one.a);
assert.equal(trigger.getAttribute('aria-expanded'),'true');
trigger.focus();one.el.emit('transitionend',{target:one.el});
assert.equal(document.activeElement,one.a,'legacy visibility transition restores initial menu focus');
function key(value){const e={key:value,preventDefault(){},stopPropagation(){}};document.emit('keydown',e);}
key('ArrowDown');assert.equal(document.activeElement,one.b,'skip disabled');
key('Home');assert.equal(document.activeElement,one.a);
key('End');assert.equal(document.activeElement,one.b);
key('Escape');assert.equal(view.isOpen,false);assert.equal(document.activeElement,trigger);
assert.equal(document.listeners.get('pointerdown').size,0,'closed menu releases global listener');
view.open({x:-100,y:-20},trigger);assert.equal(one.el.style.left,'8px');assert.equal(one.el.style.top,'8px');
document.emit('pointerdown',{target:trigger});assert(view.isOpen,'trigger is not outside');
const other=menu(), otherView=window.UIKit.menuSurface(other.el);
otherView.open(null,trigger);assert.equal(view.isOpen,false,'only one menu open');
assert.equal(document.listeners.get('keydown').size,1);
document.emit('pointerdown',{target:document.body});assert.equal(otherView.isOpen,false);
otherView.open(null,trigger);key('ArrowDown');key('Enter');assert.equal(otherView.isOpen,false,'div item works by keyboard');
view.open(null,trigger);key('Tab');assert.equal(view.isOpen,false);
view.open(null,trigger);window.emit('resize',{});assert.equal(view.isOpen,false);
view.destroy();view.destroy();otherView.destroy();
assert.equal(document.listeners.get('keydown').size,0);
assert.equal(window.listeners.get('resize').size,0);
view.open(null,trigger);assert.equal(view.isOpen,false,'destroyed instance cannot reopen');
let closed=0;
const custom=menu();const customView=window.UIKit.menuSurface(custom.el,{
    show:on=>custom.el.style.display=on?'block':'none',onClose:()=>{closed++;customView.destroy();}
});
customView.open(null,trigger);customView.close();assert.equal(closed,1,'onClose may dispose safely');
assert.equal(custom.el.style.display,'none');
console.log('Menu lifecycle: bounds, keyboard, focus, exclusivity, close, reinitialization and listener disposal passed');
