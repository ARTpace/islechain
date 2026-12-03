const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
function element(tag) {
    return {tag, children:[], dataset:{}, style:{}, events:{}, textContent:'', scrollHeight:200, scrollTop:0, clientHeight:200,
        get childNodes(){return this.children;},
        setAttribute(key,value){this[key]=value;}, addEventListener(name,fn){this.events[name]=fn;},
        appendChild(node){this.children.push(node);}, append(...nodes){this.children.push(...nodes);},
        insertBefore(node){this.children.unshift(node);}, remove(){this.removed=true;},
        querySelector(selector){return this.children.find(child => !child.removed && '.'+child.className === selector) || null;}
    };
}
const ctx={window:{},document:{createElement:element,createTextNode:text=>({textContent:text})}};
vm.createContext(ctx);
for (const name of ['chat-media','chat-transcript']) vm.runInContext(fs.readFileSync(`static/modules/${name}.js`,'utf8'),ctx);
let zoomTarget;
const {card,img}=ctx.window.ChatMedia.createImage({src:'/original.png',ratio:'16 / 9',previewSrc:()=>'/thumbnail.png',bindZoom:node=>zoomTarget=node});
assert.equal(card.style.aspectRatio,'16 / 9');
assert.equal(img.src,'/thumbnail.png');
assert.equal(img['data-original-src'],'/original.png');
assert.equal(zoomTarget,img);
img.naturalWidth=600; img.naturalHeight=800; img.events.load();
assert.equal(card.style.aspectRatio,'600 / 800','actual image ratio overrides requested ratio');
const other=ctx.window.ChatMedia.createImage({src:'/second.png'});
assert.equal(other.img.src,'/second.png');
assert.equal(other.card.style.aspectRatio,'1 / 1');
const bubble=element('div');
const paint=ctx.window.ChatTranscript.paintThinking;
paint(bubble,'a\r\n\n\nb  ');
const thinking=bubble.querySelector('.chat-think');
assert.equal(thinking.open,undefined,'thinking starts collapsed');
assert.equal(thinking.querySelector('.chat-think-body').textContent,'a\n\nb');
paint(bubble,'next');
assert.equal(bubble.children.length,1,'streaming updates reuse the existing thinking panel');
paint(bubble,'');
assert.equal(thinking.removed,true);
const thread=element('div');
let users=0, assistants=0, appended=0;
const transcript=ctx.window.ChatTranscript.create({thread,onUser:()=>users++,onAssistant:()=>assistants++,onAppend:()=>appended++});
const user=transcript.addUser('<b>plain text</b>','u1',Date.now(),[{url:'/ref.png'}]);
assert.equal(user.dataset.msgId,'u1');
assert.equal(user.dataset.chatText,'<b>plain text</b>');
assert.equal(user._chatRefs[0].url,'/ref.png');
assert.equal(user.children[0].children[0].children[1].textContent,'<b>plain text</b>');
const assistant=transcript.addAssistant('a1',Date.now());
assert.equal(assistant.className,'chat-asst');
assert.equal(thread.children[1].dataset.msgId,'a1');
assert.equal(users,1); assert.equal(assistants,1); assert.equal(appended,2);
assert.equal(thread.children.length,2);
const secondThread=element('div');
ctx.window.ChatTranscript.create({thread:secondThread}).addUser('another');
assert.equal(secondThread.children.length,1);
assert.equal(thread.children.length,2,'instances must not share message containers');
let rendered, actionPrompt;
const replyBubble=element('div');
const media=element('img'); replyBubble.appendChild(media);
ctx.window.ChatTranscript.paintReply(replyBubble,{reply:'  hello\r\nworld  ',prompt:'image prompt'},{
    render:(host,text)=>{rendered={host,text};},onActions:(_,prompt)=>{actionPrompt=prompt;}
});
assert.equal(rendered.text,'hello\nworld');
assert.equal(rendered.host.className,'chat-reply');
assert.equal(actionPrompt,'image prompt');
assert(replyBubble.children.includes(media),'reply updates must preserve generated media');
const replyNode=rendered.host;
ctx.window.ChatTranscript.paintReply(replyBubble,{reply:'',prompt:''},{render:()=>{}});
assert.equal(replyNode.style.display,'none');
assert.equal(replyBubble.children.length,2,'updates reuse reply DOM');
console.log('Chat presentation: natural image ratio, original URL and thinking updates passed');

async function verifyPartyReconnect() {
    const storage = new Map();
    const requests = [];
    const timers = [];
    const notices = [];
    const scheduledAt = Date.now() + 3600000;
    const queued = {id:'run-1',status:'queued',not_before:scheduledAt,steps:[]};
    function createPage(stream = [queued, queued]) {
        const window = {
            UIKit: {toast: (text, type) => notices.push({text, type})},
            sessionStorage: {
                getItem:key=>storage.get(key), setItem:(key,value)=>storage.set(key,value),
                removeItem:key=>storage.delete(key)
            },
            ChatSession: {async *readEvents() {
                yield {type:'meta',runId:stream[0].id,run:stream[0]};
                for (const run of stream.slice(1)) yield {type:'message',id:'assistant',run};
            }}
        };
        const node = tag => Object.assign(element(tag), {
            isConnected:true, insertAdjacentHTML(){}, closest(){return this;}, querySelectorAll(){return [];},
            querySelector(selector) {
                return this.children.find(child => !child.removed && child.className?.split(' ').includes(selector.slice(1))) || null;
            }
        });
        const responses = [];
        vm.runInNewContext(fs.readFileSync('static/modules/chat-party-run.js','utf8'), {
            window, AbortController, crypto:require('node:crypto').webcrypto, TextEncoder,
            document:{createElement:node,getElementById:()=>null},
            setTimeout:(fn,delay)=>timers.push({fn,delay}), clearTimeout(){},
            fetch: async (url, init) => {
                requests.push({url, body:init.body && JSON.parse(init.body)});
                const respond = responses.shift();
                return respond();
            }
        });
        window.ChatPartyRun.setParty('team','team');
        const card = node('div');
        const request = {owner:'alice',text:'/派工 task',conversationId:()=>'',addUser:()=>node('div'),addAssistant:()=>card};
        return {send:()=>window.ChatPartyRun.send(request),card,responses};
    }
    const page = createPage();
    page.responses.push(() => { throw new Error('connection lost'); });
    await page.send();
    const firstId = requests[0].body.request_id;
    assert.equal(page.card.children[0].querySelector('.party-submit-error').children[0].textContent,'找回任务');

    const restoredPage = createPage();
    restoredPage.responses.push(() => ({ok:true}));
    await restoredPage.send();
    assert.equal(requests[1].body.request_id,firstId,'reload reuses the unacknowledged request ID');
    assert.equal(storage.size,0,'acknowledgement clears the pending ID');
    assert.equal(timers[0].delay,60000,'far-future tasks refresh at a lower rate');

    restoredPage.responses.push(() => { throw new Error('connection lost'); });
    await timers.shift().fn();
    assert.equal(timers[0].delay,60000,'a transient polling error schedules another refresh');
    restoredPage.responses.push(() => ({ok:true,status:200,json:async()=>({...queued,status:'cancelled'})}));
    await timers.shift().fn();
    const status = restoredPage.card.children[0].querySelector('.party-run-state');
    assert.equal(status.children[0].textContent,'已取消');
    assert.equal(timers.length,0,'terminal state stops polling');
    assert.deepEqual(notices, []);

    const running = {...queued, status:'running'};
    const done = {...running, status:'done'};
    const live = createPage([running, done, done]);
    live.responses.push(() => ({ok:true}));
    await live.send();
    assert.deepEqual(notices, [{text:'小队任务已完成', type:'ok'}]);

    const restoredDone = createPage([done, done]);
    restoredDone.responses.push(() => ({ok:true}));
    await restoredDone.send();
    assert.equal(notices.length, 1, 'an already completed run stays silent when recovered');

    const background = createPage([running, running]);
    background.responses.push(() => ({ok:true}));
    await background.send();
    background.responses.push(() => ({ok:true, status:200, json:async()=>done}));
    await timers.shift().fn();
    assert.equal(notices.length, 2, 'completion noticed by polling uses the same toast');
}
verifyPartyReconnect().then(() => console.log('Party dispatch: request recovery and polling backoff passed'))
    .catch(error => { console.error(error); process.exitCode = 1; });
