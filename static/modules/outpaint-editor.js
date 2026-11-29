/* Reusable image-boundary editor; does not upload or submit tasks. */
window.OutpaintEditor = {bind(root) {
const $=id=>root.getElementById(id);
const padding={left:0,right:0,top:0,bottom:0};
let zoom=1,drag=null,widthOriginal=1200,heightOriginal=900;
const ids={left:"padLeft",right:"padRight",top:"padTop",bottom:"padBottom"};
const field=key=>$(ids[key]);
function layout(fit=true){
 const width=widthOriginal+padding.left+padding.right,height=heightOriginal+padding.top+padding.bottom;
 if(fit)zoom=Math.min(($('stage').clientWidth-64)/width,($('stage').clientHeight-64)/height)*0.85;
 Object.assign($('bounds').style,{position:'absolute',width:width*zoom+'px',height:height*zoom+'px',left:(drag?drag.originX-padding.left*zoom:Math.max(32,($('stage').clientWidth-width*zoom)/2))+'px',top:(drag?drag.originY-padding.top*zoom:Math.max(32,($('stage').clientHeight-height*zoom)/2))+'px'});
 Object.assign($('preview').style,{left:padding.left*zoom+'px',top:padding.top*zoom+'px',width:widthOriginal*zoom+'px',height:heightOriginal*zoom+'px'});
 for(const key in padding)field(key).value=padding[key];
 $('dimensions').value=width+' × '+height+' px';
}
for(const key in padding)field(key).addEventListener('change',()=>{padding[key]=Math.max(0,Math.min(2048,Math.round(Number(field(key).value)||0)));layout();});
$('reset').onclick=()=>{for(const key in padding)padding[key]=0;layout();};
root.querySelectorAll('[data-direction]').forEach(handle=>{
 handle.addEventListener('pointerdown',e=>{if(e.button!==0)return;e.preventDefault();drag={id:e.pointerId,x:e.clientX,y:e.clientY,padding:{...padding},originX:$('bounds').offsetLeft+padding.left*zoom,originY:$('bounds').offsetTop+padding.top*zoom,zoom,direction:handle.dataset.direction};handle.setPointerCapture(e.pointerId);});
 handle.addEventListener('pointermove',e=>{if(!drag||e.pointerId!==drag.id)return;const dx=(e.clientX-drag.x)/drag.zoom,dy=(e.clientY-drag.y)/drag.zoom;
 for(const [side,dir,delta] of [['left','w',-dx],['right','e',dx],['top','n',-dy],['bottom','s',dy]])if(drag.direction.includes(dir))padding[side]=Math.max(0,Math.min(2048,Math.round(drag.padding[side]+delta)));
 layout(false);});
 const end=()=>{if(!drag)return;drag=null;layout();};
 handle.addEventListener('pointerup',end);handle.addEventListener('pointercancel',end);handle.addEventListener('lostpointercapture',end);
 handle.addEventListener('keydown',e=>{
 const axis={ArrowLeft:['w','e',-1],ArrowRight:['w','e',1],ArrowUp:['n','s',-1],ArrowDown:['n','s',1]}[e.key];
 if(!axis)return;e.preventDefault();
 for(const [side,dir] of [['left','w'],['right','e'],['top','n'],['bottom','s']]){
  if(handle.dataset.direction.includes(dir)&&axis.slice(0,2).includes(dir))padding[side]=Math.max(0,Math.min(2048,padding[side]+axis[2]*(dir===axis[0]?-1:1)*(e.shiftKey?64:8)));
 }
 layout();
 });
});

const loaded=()=>{
 widthOriginal=$('preview').naturalWidth||1200;heightOriginal=$('preview').naturalHeight||900;
 $('bounds').hidden=false;$('uploadZone').classList.add('has-image');$('reset').hidden=false;layout();
};
$('preview').addEventListener('load',loaded);
new ResizeObserver(()=>{if(!drag && !$('bounds').hidden)layout();}).observe($('stage'));
const clear=()=>{$('bounds').hidden=true;$('uploadZone').classList.remove('has-image');$('reset').hidden=true;$('dimensions').value='';};
clear();
return {clear};
}};
