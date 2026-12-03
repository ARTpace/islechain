/* 手机端：配对码换设备令牌 → 简版对话（会话列表 / 正文 / 发送，SSE 逐字）。 */
(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const state = { token: '', device: '', conversation: '', persona: '', sending: false };

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

    function readToken() {
        try { return localStorage.getItem('xy_device_token') || ''; } catch (error) { return ''; }
    }

    function saveToken(token, name) {
        state.token = token;
        state.device = name || '';
        try {
            localStorage.setItem('xy_device_token', token);
            localStorage.setItem('xy_device_name', state.device);
        } catch (error) { /* 隐私模式忽略 */ }
        // 顺手写成 cookie：这样图片、插件这些走同源校验的接口也能直接用
        document.cookie = 'xy_auth_token=' + encodeURIComponent(token) + '; path=/; SameSite=Lax; max-age=2592000';
    }

    function dropToken() {
        state.token = '';
        state.conversation = '';
        try {
            localStorage.removeItem('xy_device_token');
            localStorage.removeItem('xy_device_name');
        } catch (error) { /* ignore */ }
        document.cookie = 'xy_auth_token=; path=/; max-age=0';
    }

    async function api(path, options = {}) {
        const res = await fetch(path, { credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, ...options });
        let data = null;
        try { data = await res.json(); } catch (error) { data = null; }
        if (!res.ok) throw new Error((data && data.detail) || ('请求失败（HTTP ' + res.status + '）'));
        return data;
    }

    // —— 视图切换 ——
    function showPair() {
        $('pairView').hidden = false;
        $('chatView').hidden = true;
        $('pairCodeInput').focus();
    }

    function showChat() {
        $('pairView').hidden = true;
        $('chatView').hidden = false;
        $('deviceLabel').textContent = state.device ? '· ' + state.device : '';
        if (!state.conversation) {
            $('thread').innerHTML = '<p class="empty">说点什么开始，或点左上角挑一个之前的对话。</p>';
        }
    }

    // —— 配对 ——
    async function submitPair(event) {
        event.preventDefault();
        const code = $('pairCodeInput').value.trim();
        const name = $('pairNameInput').value.trim();
        const error = $('pairError');
        error.hidden = true;
        if (!/^\d{6}$/.test(code)) {
            error.textContent = '配对码是 6 位数字';
            error.hidden = false;
            return;
        }
        const btn = $('pairSubmit');
        btn.disabled = true;
        try {
            const data = await api('/api/devices/pair', { method: 'POST', body: JSON.stringify({ code, name }) });
            saveToken(data.token, (data.device || {}).name || name);
            showChat();
            loadConversations();
        } catch (err) {
            error.textContent = err.message;
            error.hidden = false;
        } finally {
            btn.disabled = false;
        }
    }

    // —— 会话 ——
    function renderThread(messages) {
        const host = $('thread');
        if (!messages.length) {
            host.innerHTML = '<p class="empty">说点什么开始。</p>';
            return;
        }
        host.innerHTML = messages.map(item => {
            const role = item.role === 'user' ? 'user' : 'assistant';
            return '<div class="bubble ' + role + '">' + esc(item.content || '') + '</div>';
        }).join('');
        host.scrollTop = host.scrollHeight;
    }

    async function openConversation(id) {
        state.conversation = id || '';
        closeDrawer();
        if (!id) {
            if ($('personaPick')) $('personaPick').value = state.persona || '';
            renderThread([]);
            return;
        }
        try {
            const data = await api('/api/conversations/' + encodeURIComponent(id));
            const rows = (data.conversation && data.conversation.messages) || data.messages || [];
            renderThread(rows);
        } catch (error) {
            $('thread').innerHTML = '<p class="err">' + esc(error.message) + '</p>';
        }
    }

    /** 角色选择只对「新对话」生效：老对话已绑定角色，换人会让历史和人设打架。 */
    async function loadPersonas() {
        const pick = $('personaPick');
        if (!pick) return;
        try {
            const data = await api('/api/packs/personas');
            const rows = (data.personas || []).filter(item => item.id);
            pick.innerHTML = '<option value="">默认角色</option>' + rows.map(item =>
                '<option value="' + esc(item.id) + '">' + esc(item.name || item.id) + '</option>').join('');
            pick.value = state.persona || '';
        } catch (error) { /* 拉不到就保留默认角色，不挡对话 */ }
    }

    async function loadConversations() {
        try {
            const data = await api('/api/conversations?limit=20');
            const rows = data.conversations || [];
            $('convList').innerHTML = rows.length ? rows.map(item => {
                return '<button type="button" class="conv' + (item.id === state.conversation ? ' is-on' : '') +
                    '" data-conv="' + esc(item.id) + '"><b>' + esc(item.title || '对话') +
                    '</b><span>' + esc(item.updated_at || item.created_at || '') + '</span></button>';
            }).join('') : '<p class="empty">还没有对话。</p>';
        } catch (error) {
            $('convList').innerHTML = '<p class="empty">' + esc(error.message) + '</p>';
        }
    }

    function openDrawer() {
        $('convDrawer').hidden = false;
        loadConversations();
    }

    function closeDrawer() { $('convDrawer').hidden = true; }

    // —— 发送（SSE 逐字） ——
    async function send(event) {
        event.preventDefault();
        const input = $('promptInput');
        const text = input.value.trim();
        if (!text || state.sending) return;
        state.sending = true;
        $('sendBtn').disabled = true;
        input.value = '';
        input.style.height = 'auto';
        const thread = $('thread');
        if (!thread.querySelector('.bubble')) thread.innerHTML = '';
        const mine = document.createElement('div');
        mine.className = 'bubble user';
        mine.textContent = text;
        thread.append(mine);
        const reply = document.createElement('div');
        reply.className = 'bubble assistant pending';
        thread.append(reply);
        thread.scrollTop = thread.scrollHeight;

        try {
            const res = await fetch('/api/chat/stream?token=' + encodeURIComponent(state.token), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    conversation_id: state.conversation, message: text, mode: 'chat', use_tools: false,
                    persona_id: state.conversation ? '' : (state.persona || '')
                })
            });
            if (!res.ok) {
                let detail = '发送失败';
                try { detail = (await res.json()).detail || detail; } catch (error) { }
                throw new Error(typeof detail === 'string' ? detail : '发送失败');
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const parts = buffer.split('\n\n');
                buffer = parts.pop() || '';
                for (const chunk of parts) {
                    const line = chunk.split('\n').find(item => item.startsWith('data:'));
                    if (!line) continue;
                    let payload = null;
                    try { payload = JSON.parse(line.slice(5).trim()); } catch (error) { continue; }
                    if (payload.type === 'meta' && payload.conversation) {
                        state.conversation = payload.conversation.id || state.conversation;
                    } else if (payload.type === 'delta' && payload.delta) {
                        reply.classList.remove('pending');
                        reply.textContent += payload.delta;
                        thread.scrollTop = thread.scrollHeight;
                    } else if (payload.type === 'done' && payload.conversation) {
                        state.conversation = payload.conversation.id || state.conversation;
                    } else if (payload.type === 'error') {
                        throw new Error(payload.detail || '对话失败');
                    }
                }
            }
            reply.classList.remove('pending');
            if (!reply.textContent.trim()) reply.textContent = '（没有内容）';
        } catch (error) {
            reply.classList.remove('pending');
            reply.classList.add('err');
            reply.textContent = error.message || '发送失败';
        } finally {
            state.sending = false;
            $('sendBtn').disabled = false;
        }
    }

    $('pairForm').addEventListener('submit', submitPair);
    $('convBtn').addEventListener('click', openDrawer);
    $('drawerClose').addEventListener('click', closeDrawer);
    $('newChatBtn').addEventListener('click', () => openConversation(''));
    $('composer').addEventListener('submit', send);
    if ($('personaPick')) {
        $('personaPick').addEventListener('change', event => { state.persona = event.target.value || ''; });
    }
    $('convList').addEventListener('click', event => {
        const item = event.target.closest('.conv');
        if (item) openConversation(item.dataset.conv);
    });
    $('promptInput').addEventListener('input', event => {
        const box = event.target;
        box.style.height = 'auto';
        box.style.height = Math.min(120, box.scrollHeight) + 'px';
    });

    // —— 启动 ——
    const saved = readToken();
    if (saved) {
        state.token = saved;
        state.device = (() => { try { return localStorage.getItem('xy_device_name') || ''; } catch (error) { return ''; } })();
        showChat();
        loadPersonas();
        loadConversations();
    } else {
        showPair();
    }

    window.MobileApp = { state, showPair, showChat, openConversation, loadConversations, loadPersonas };
})();
