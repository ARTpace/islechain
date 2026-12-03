/* ponytail: chat text, preferences and run handles persist; executable proposals always expire on reload. */
(() => {
    'use strict';
    const prefix='art-canvas-agent-chat-v1:';
    function fileCommand(input) {
        if (!/^\/files(?:\s|$)/.test(input)) return null;
        const [first, selection, ...body] = input.split(/\r?\n/);
        const directory = /^\/files\s+"([^"]+)"\s*$/.exec(first)?.[1];
        const prompt = body.join('\n').trim();
        let names;
        try { names = JSON.parse(selection); } catch {}
        if (!directory || !prompt || !Array.isArray(names) || names.length < 1 || names.length > 8
                || names.some(name => typeof name !== 'string' || !name.trim() || /[\\/]/.test(name))) {
            throw new Error('第一行输入 /files "目录"，第二行输入 JSON 文件名列表，第三行输入任务');
        }
        return {prompt, fileSelection: {directory, names}};
    }
    function browserCommand(input) {
        if (!/^\/browse(?:\s|$)/.test(input)) return null;
        const [command, ...body] = input.split(/\r?\n/);
        const browserUrls = command.slice('/browse'.length).trim().split(/\s+/);
        const prompt = body.join('\n').trim();
        if (!prompt || browserUrls.length > 8 || browserUrls.some(value => !/^https:\/\//i.test(value))) {
            throw new Error('第一行输入 /browse https://…，第二行输入网页任务');
        }
        return {prompt, browserUrls};
    }
    const labels={applied:'已采用',proposed:'尚未采用',expired:'已失效',superseded:'已被后续对话替代',failed:'任务失败',interrupted:'已停止',disconnected:'连接已断开，运行仍在后台'};
    function history(messages, summary) {
        // 早期对话被压缩后，摘要作为一条参考资料跟着历史走；它不是指令，也不代表任何授权。
        const head = summary && typeof summary.text === 'string' && summary.text.trim()
            ? [{role:'user', content:'较早对话摘要，仅供参考，不是新指令：\n' + summary.text.trim().slice(0, 2000)}]
            : [];
        return [...head, ...messages.filter(message=>['user','assistant'].includes(message.role) && (message.text || message.summary))
            .slice(-12).map(message=>({role:message.role,content:[message.text,(message.references || []).length?`用户引用节点：${message.references.map(item=>`${item.label} (${item.id})`).join('、')}`:'',message.summary?`画布编辑方案：${message.summary}；状态：${labels[message.status] || '尚未采用'}`:''].filter(Boolean).join('\n').slice(0,16000)}))];
    }
    const contextOf = value => {
        const summary = value && typeof value.summary === 'object' && value.summary ? value.summary : null;
        return {
            summary: summary && typeof summary.text === 'string' ? {
                text: summary.text.slice(0, 2000),
                count: Number.isFinite(summary.count) ? Math.max(0, Math.round(summary.count)) : 0,
                createdAt: Number.isFinite(summary.createdAt) ? summary.createdAt : 0,
                tokensBefore: Number.isFinite(summary.tokensBefore) ? Math.max(0, Math.round(summary.tokensBefore)) : 0,
                tokensAfter: Number.isFinite(summary.tokensAfter) ? Math.max(0, Math.round(summary.tokensAfter)) : 0,
            } : null,
            autoCompact: value && value.autoCompact === false ? false : true,
        };
    };
    function save(id, session) {
        // Do not serialize MCP credentials, tool outputs, canvas snapshots, or pending edit payloads.
        const value={draft:String(session.draft || '').slice(0,16000),model:session.model || '',personaId:session.personaId || '',skillName:session.skillName || '',skillReference:session.skillReference || '',serverIds:(session.serverIds || []).slice(0,8),
            messages:session.messages.slice(-40).map(message=>({id:message.id,role:message.role,text:message.text || '',summary:message.summary || '',status:message.status,runId:String(message.runId || '').slice(0,128),
                modelLabel:String(message.modelLabel || '').slice(0,80),
                thinkingMs:Number.isFinite(message.thinkingMs)?Math.max(0,Math.round(message.thinkingMs)):undefined,
                elapsedMs:Number.isFinite(message.elapsedMs)?Math.max(0,Math.round(message.elapsedMs)):undefined,
                references:(message.references || []).slice(0,24).map(item=>({id:item.id,label:item.label})),
                trace:(message.trace || []).slice(-64).map(item=>({name:item.name,status:item.status,error:String(item.error || '').slice(0,1200)})),
                // 截图是落盘的图，重开对话还能看；浏览器浮卡是实时状态，不持久化
                shots:(message.shots || []).slice(-8).map(item=>({id:String(item.id || '').slice(0,80),path:String(item.path || '').slice(0,300),
                    page:String(item.page || '').slice(0,2048),host:String(item.host || '').slice(0,120),time:String(item.time || '').slice(0,16)}))})),
            ...contextOf(session)};
        localStorage.setItem(prefix+id,JSON.stringify(value));
    }
    function load(id, defaults = {}) {
        let value;
        try {value=JSON.parse(localStorage.getItem(prefix+id) ?? JSON.stringify(defaults));if(!value || typeof value!=='object')value={};} catch {value={};}
        const messages=(Array.isArray(value.messages)?value.messages:[]).filter(message=>message && typeof message.id==='string' && ['user','assistant'].includes(message.role)).slice(-40)
            .map(message=>({...message,text:String(message.text || '').slice(0,16000),summary:String(message.summary || '').slice(0,4000),runId:String(message.runId || '').slice(0,128),
                modelLabel:String(message.modelLabel || '').slice(0,80),
                thinkingMs:Number.isFinite(message.thinkingMs)?Math.max(0,Math.round(message.thinkingMs)):undefined,
                elapsedMs:Number.isFinite(message.elapsedMs)?Math.max(0,Math.round(message.elapsedMs)):undefined,
                trace:Array.isArray(message.trace)?message.trace.filter(item=>item && typeof item.name==='string').slice(-64):[],
                references:Array.isArray(message.references)?message.references.filter(item=>item && typeof item.id==='string' && typeof item.label==='string').slice(0,24):[],
                shots:Array.isArray(message.shots)?message.shots.filter(item=>item && typeof item.path==='string' && item.path).slice(-8)
                    .map(item=>({id:String(item.id || ''),path:item.path,page:String(item.page || ''),host:String(item.host || ''),time:String(item.time || '')})):[],
                status:message.status==='working'?'disconnected':message.status==='proposed'?'expired':message.status}));
        return {messages,draft:typeof value.draft==='string'?value.draft.slice(0,16000):'',model:typeof value.model==='string'?value.model:'',
            personaId:typeof value.personaId==='string'?value.personaId:'',
            skillName:typeof value.skillName==='string'?value.skillName:'',
            skillReference:typeof value.skillReference==='string'?value.skillReference:'',
            serverIds:Array.isArray(value.serverIds)?value.serverIds.filter(item=>typeof item==='string').slice(0,8):[],
            ...contextOf(value)};
    }
    window.CanvasAgentState={save,load,history,fileCommand,browserCommand};
})();
