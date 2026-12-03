const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
(async()=>{
    const {parts,buildWorkspace}=await import('../scripts/build-workspace.mjs');
    assert.equal(buildWorkspace({check:true}),false,'runtime must match maintained sources');
    for(const name of parts)new vm.Script(fs.readFileSync('static/app/workspace/'+name+'.js','utf8'),{filename:name});
    new vm.Script(fs.readFileSync('static/app/workspace-runtime.js','utf8'));
    new vm.Script(fs.readFileSync('static/app/workspace/chat-controller.js','utf8'));
    const html=fs.readFileSync('static/app/generation-workspace.html','utf8');
    assert(html.indexOf('/static/app/workspace-runtime.js')<html.indexOf('/static/modules/chat-media.js'));
    assert(html.indexOf('/static/modules/chat-session.js')<html.indexOf('/static/app/workspace/chat-controller.js'));
    assert.equal((html.match(/src="\/static\/app\/workspace-runtime.js/g)||[]).length,1);
    assert(!/<script[^>]*src="\/static\/app\/workspace(?:-runtime|\/chat-controller)\.js[^>]*\b(?:async|defer)\b/.test(html),'classic evaluation order must not change');
    assert(html.split('\n').length<600,'entry keeps markup and small bootstraps, not business blocks');
    const boot=html.slice(html.indexOf('    // 协作入口：'),html.lastIndexOf('</script>'));
    let mountOptions;
    const root={ChatPartyPicker:{mount(options){mountOptions=options;root.chatHeaders=()=>options.headers();}}};
    vm.runInNewContext(boot,{window:root,document:{getElementById:()=>({})}});
    assert.equal(JSON.stringify(root.chatHeaders()),'{}','normal mode headers must not call their own installed wrapper');
    const controller = fs.readFileSync('static/app/workspace/chat-controller.js','utf8');
    const sendSource = controller.slice(controller.indexOf('async function sendChat('),
        controller.indexOf('function chatUnavailableError('));
    const userRow = {dataset:{}, querySelector:()=>null};
    const assistantRow = {dataset:{}};
    const errors = [];
    const remembered = [];
    let request;
    const events = [
        {type:'meta', conversation:{id:'chat', messages:[{id:'user', role:'user'}]}},
        {type:'done', conversation:{id:'chat', messages:[{id:'assistant', content:'你好'}]}}
    ];
    const context = {
        textAssistant:false, chatBusy:false, currentEngine:'cloud', conversationId:'', lastChatError:'',
        promptBox:{ value:'你好' }, selectedChatImage:null, selectedChatRegion:null,
        sentReferenceRevision:-1, referenceRevision:0, thread:{querySelectorAll:()=>[]},
        document:{getElementById:()=>null,createElement:()=>({})}, fetch:()=>{},
        ChatComposer:{isDescription:()=>false}, ChatVideo:{wants:()=>false,context:()=>({}),guide:()=>''},
        ChatTasks:{isEdit:()=>false,numberedReferences:()=>null,clone:value=>value,referenceGuide:()=>'',create:()=>({
            controller:new AbortController(), bar:{appendChild(){}}, check(){}, finish(){}
        })},
        ChatParameters:{guide:()=>''},
        ChatAssistant:{guide(_parameters,_refs,region){ assert.equal(region,null); return ''; }},
        window:{ChatSession:{
            createWaitMonitor:()=>({activity(){},stop(){}}),
            request:async options=>{request=options.payload;return {};},
            readEvents:async function*(){yield* events;}
        }},
        conversationLoader:{cancel(){}}, chatReferencePayload:async()=>[], pickSpokenChatImage:()=>null, selectedChatPreset:()=>null,
        resetChatInput(){}, refreshPresetGuide(){}, addUser:()=>userRow, addAssistant:()=>({closest:()=>assistantRow}),
        createChatReplyStream:()=>({stop(){},push(){},finish(){}}), selectChatImage(){},
        loadChatPresetState:async()=>{}, chatParameterContext:()=>({}), chatSystemPrompt:()=>'',
        chatUnavailableReason:()=>'', chatUnavailableError:message=>new Error(message), readChatTarget:()=>({}), chatHeaders:()=>({}),
        invalidateHistory(){}, rememberConversation:id=>remembered.push(id), readImageSpec:()=>null,
        decorateSoloSpeaker:(bubble,id)=>context.window.ChatPartyRun?.decorateSpeaker(bubble,{owner:id}),
        paintAssistant:(_bubble,error)=>errors.push(error)
    };
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.deepEqual(errors, [], 'ordinary solo chat must reach the request before rendering an error');
    assert.equal(request.message, '你好');
    assert.equal(userRow.dataset.msgId, 'user');
    assert.equal(assistantRow.dataset.msgId, 'assistant');
    assert.deepEqual(remembered, ['chat', 'chat']);

    const speakers = [];
    context.window.chatActivePersonaId = 'custom:star';
    context.window.ChatPartyRun = {
        getParty: () => '',
        decorateSpeaker(_bubble, speaker) { speakers.push(speaker.owner); }
    };
    events[0].conversation.persona_id = 'custom:star';
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.equal(request.persona_id, 'custom:star', 'single mode must submit the selected role');
    assert.deepEqual(speakers, ['custom:star', 'custom:star']);
    context.window.chatActivePersonaId = '';
    delete events[0].conversation.persona_id;

    context.promptBox.value = '/plan 给这张图生成视频';
    context.ChatVideo.wants = () => { throw new Error('只读轮次不进入视频分流'); };
    context.window.ChatPartyRun = {getParty: () => ({id:'party'}), send:() => { throw new Error('只读轮次不派工'); }};
    context.readImageSpec = () => { throw new Error('只读轮次不触发出图'); };
    context.window.ChatPartyRun.decorateSpeaker = () => {};
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.deepEqual(errors, []);
    assert.equal(request.tool_mode, 'plan');
    assert.equal(request.message, '/plan 给这张图生成视频');

    context.chatUnavailableReason = () => '模拟渠道不可用';
    context.chatUnavailableError = message => Object.assign(new Error(message), {chatUnavailable:true});
    context.fallBackToDirectImage = () => { throw new Error('只读轮次不得降级出图'); };
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.deepEqual(errors, ['模拟渠道不可用']);

    const index=fs.readFileSync('static/index.html','utf8');
    assert.match(index,/data-module="text-assistant"[^>]*title="文字助手"/);
    assert.match(index,/id="frame-text-assistant"[^>]*\?chat=1&assistant=1/);
    context.textAssistant = true;
    context.assistantPersona = {getValue:()=> 'custom:writer', setValue(){}};
    context.promptBox.value = '帮我生成一张插画';
    context.chatUnavailableReason = () => '';
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.equal(request.tool_mode, 'ask');
    assert.equal(request.persona_id, 'custom:writer');
    context.document.getElementById = id => id === 'assistantToolMode' ? {value:'execute'} : null;
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.equal(request.tool_mode, 'execute');
    assert.deepEqual(errors, ['模拟渠道不可用']);
    context.chatUnavailableReason = () => '文字助手渠道不可用';
    await vm.runInNewContext(sendSource + '\nsendChat()', context);
    assert.deepEqual(errors, ['模拟渠道不可用','文字助手渠道不可用']);
    console.log('workspace source, syntax and load order: passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
