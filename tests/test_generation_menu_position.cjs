const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const code=fs.readFileSync('static/modules/generation-menu-position.js','utf8');
for(const scale of [0.58,0.8,1,1.4]) {
    const viewport={width:1280,height:800,offsetLeft:0,offsetTop:0,addEventListener(){}};
    const body={offsetWidth:1280/scale,getBoundingClientRect:()=>({width:1280,left:7,top:11})};
    const window={visualViewport:viewport,addEventListener(){}};
    const context=vm.createContext({window,document:{body,addEventListener(){}},Map,
        getComputedStyle:()=>({transform:`scale(${scale})`})});
    vm.runInContext(code,context);
    let rect={left:100,right:268,top:60,bottom:104};
    const anchor={isConnected:true,getBoundingClientRect:()=>rect};
    const menu={isConnected:true,style:{},getClientRects:()=>[1],
        getBoundingClientRect(){return {height:Math.min(480,parseFloat(this.style.maxHeight))*scale};}};
    window.GenerationMenuPosition.place(menu,anchor,{width:320});
    assert(Math.abs((parseFloat(menu.style.left)*scale+7)-100)<0.01,'model left aligns after UI scale conversion');
    assert(Math.abs((parseFloat(menu.style.top)*scale+11)-112)<0.01,'model opens below its button');
    viewport.width=768;viewport.height=600;
    rect={left:600,right:750,top:500,bottom:544};
    window.GenerationMenuPosition.place(menu,anchor,{width:520,preferAbove:true,align:'end'});
    const left=parseFloat(menu.style.left)*scale+7;
    const top=parseFloat(menu.style.top)*scale+11;
    const width=parseFloat(menu.style.width)*scale;
    const height=menu.getBoundingClientRect().height;
    assert(left>=12 && left+width<=756.01,'resized menu stays within horizontal bounds');
    assert(top>=12 && top+height<=492.01,'menu fits above the moved button');
}
console.log('Generation menus: scaled coordinate conversion, anchor alignment and resized viewport bounds passed');

// Closed menus must stop participating in every subsequent body mutation.
{
    const frames=[], observed=new Set();let mutation, watching=false, writes=0;
    class MutationObserver {
        constructor(fn){mutation=fn;}
        observe(){watching=true;}
        disconnect(){watching=false;}
    }
    class ResizeObserver {
        observe(el){observed.add(el);}
        unobserve(el){observed.delete(el);}
    }
    const winEvents={};
    const window={innerWidth:1280,innerHeight:800,MutationObserver,ResizeObserver,addEventListener:(n,fn)=>winEvents[n]=fn};
    const body={getBoundingClientRect:()=>({left:0,top:0,width:1280})};
    const context=vm.createContext({window,document:{body,addEventListener(){}},MutationObserver,ResizeObserver,
        requestAnimationFrame:fn=>frames.push(fn),getComputedStyle:()=>({transform:'none'})});
    vm.runInContext(code,context);
    const anchor={isConnected:true,getBoundingClientRect:()=>({left:20,right:100,top:50,bottom:80})};
    const menu=()=>({isConnected:true,hidden:false,style:new Proxy({},{set(o,k,v){writes++;o[k]=v;return true;}}),
        getClientRects:()=>[1],offsetWidth:200,offsetHeight:150,getBoundingClientRect:()=>({height:150}),contains:()=>false});
    const first=menu(),second=menu();
    window.GenerationMenuPosition.place(first,anchor,{width:200});
    window.GenerationMenuPosition.place(second,anchor,{width:200});
    assert(watching);assert.equal(observed.size,1);
    mutation([{type:'attributes',attributeName:'style',target:first}]);
    assert.equal(frames.length,0,'placement writes do not trigger an observer loop');
    first.hidden=true;
    mutation([{type:'attributes',attributeName:'hidden',target:first}]);
    frames.shift()();
    assert.equal(observed.size,1,'shared anchor remains observed for another open menu');
    second.isConnected=false;
    mutation([{type:'childList',target:body}]);frames.shift()();
    assert.equal(observed.size,0,'last detached menu releases anchor observer');
    assert.equal(watching,false,'no open menus means no whole-body observer');
    const before=writes;winEvents.resize();assert.equal(frames.length,0);assert.equal(writes,before);
    first.hidden=false;window.GenerationMenuPosition.place(first,anchor,{width:200});
    assert(watching);assert.equal(observed.size,1,'reopening resumes tracking');
    first.classList={contains:n=>n==='anima-ctrl-menu'};
    mutation([{type:'attributes',attributeName:'class',target:first}]);frames.shift()();
    assert.equal(watching,false,'CSS transition closing also releases tracking');
    const styled=menu();let displayed=true;
    styled.getClientRects=()=>displayed?[1]:[];
    window.GenerationMenuPosition.place(styled,anchor,{width:200});
    displayed=false;
    mutation([{type:'attributes',attributeName:'style',target:styled}]);frames.shift()();
    assert.equal(watching,false,'display:none is a close signal, not a placement write');
    console.log('Menu observers: no style feedback loop, shared anchors, closed/detached release and reopen passed');
}
