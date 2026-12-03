/* 通道会话页：通道 / 会话 / 正文三栏。数据全走 /api/channels。 */
(() => {
    'use strict';

    const $ = id => document.getElementById(id);
    const state = { channels: [], channel: '', chats: [], chat: '', editing: '' };

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

    const headers = { 'Content-Type': 'application/json', 'X-Art-MCP': '1' };

    async function api(path, options = {}) {
        const res = await fetch(path, { credentials: 'same-origin', headers, ...options });
        let data = null;
        try { data = await res.json(); } catch (error) { data = null; }
        if (!res.ok) throw new Error((data && data.detail) || ('请求失败（HTTP ' + res.status + '）'));
        return data;
    }

    function renderChannels() {
        const host = $('chList');
        $('chCount').textContent = state.channels.length ? state.channels.length + ' 个' : '';
        if (!state.channels.length) {
            host.innerHTML = '<p class="empty">还没有通道。点右上角「新增通道」，填一个 Telegram bot token。</p>';
            return;
        }
        host.innerHTML = state.channels.map(item => {
            const dot = item.last_error ? 'err' : (item.enabled ? 'on' : '');
            const stats = item.stats || {};
            return '<div class="chan' + (item.id === state.channel ? ' is-on' : '') + '" data-id="' + esc(item.id) + '">'
                + '<div class="top"><span class="dot ' + dot + '"></span><span class="name">' + esc(item.name || item.kind) + '</span></div>'
                + '<div class="meta"><span>' + esc(item.kind) + ' · ' + esc(item.token_hint || '无 token') + '</span>'
                + '<span>收 ' + (stats.received || 0) + ' 发 ' + (stats.sent || 0) + '</span>'
                + '<span>' + (item.chats || 0) + ' 会话</span></div>'
                + (item.last_error ? '<div class="err-line">' + esc(item.last_error) + '</div>' : '')
                + '<div class="ops"><button type="button" class="tiny" data-op="poll">立即拉取</button>'
                + '<button type="button" class="tiny" data-op="probe">验 token</button>'
                + '<button type="button" class="tiny" data-op="edit">编辑</button>'
                + '<button type="button" class="tiny danger" data-op="delete">删除</button></div></div>';
        }).join('');
    }

    function renderChats() {
        const host = $('chatList');
        $('chatCount').textContent = state.chats.length ? state.chats.length + ' 个' : '';
        if (!state.channel) {
            host.innerHTML = '<p class="empty">选一个通道看它的会话</p>';
            return;
        }
        if (!state.chats.length) {
            host.innerHTML = '<p class="empty">这个通道还没有会话。有人给机器人发消息、或点「立即拉取」后才会出现。</p>';
            return;
        }
        host.innerHTML = state.chats.map(item => {
            return '<div class="chat-item' + (item.chat_id === state.chat ? ' is-on' : '') + '" data-chat="' + esc(item.chat_id) + '">'
                + '<div class="title">' + esc(item.title) + '</div>'
                + '<div class="preview">' + (item.last_role === 'assistant' ? '我：' : '对方：') + esc(item.last_text || '（空）') + '</div>'
                + '<div class="when">' + esc(item.last_at || '') + ' · ' + (item.count || 0) + ' 条</div></div>';
        }).join('');
    }

    function renderThread(messages) {
        const body = $('threadBody');
        if (!messages.length) {
            body.innerHTML = '<p class="empty">这个会话还没有消息。</p>';
            return;
        }
        body.innerHTML = messages.map(item => {
            const role = item.role === 'assistant' ? 'assistant' : 'user';
            return '<div class="bubble ' + role + '"><div class="who">'
                + (role === 'assistant' ? '我' : esc(item.name || '对方')) + '</div>'
                + '<div class="text">' + esc(item.text) + '</div>'
                + '<div class="at">' + esc(item.at || '') + '</div></div>';
        }).join('');
        body.scrollTop = body.scrollHeight;
    }

    async function loadChannels() {
        const data = await api('/api/channels');
        state.channels = data.channels || [];
        if (state.channel && !state.channels.some(item => item.id === state.channel)) state.channel = '';
        if (!state.channel && state.channels.length) state.channel = state.channels[0].id;
        renderChannels();
        $('chScope').textContent = state.channels.length
            ? (state.channels.filter(item => item.enabled).length + ' 个启用 · 共 ' + state.channels.length + ' 个')
            : '还没有通道';
        if (state.channel) await loadChats(); else { state.chats = []; renderChats(); }
    }

    async function loadChats() {
        if (!state.channel) return;
        const data = await api('/api/channels/' + encodeURIComponent(state.channel) + '/chats');
        state.chats = data.chats || [];
        if (state.chat && !state.chats.some(item => item.chat_id === state.chat)) state.chat = '';
        renderChats();
        if (state.chat) await loadThread(); else renderThread([]);
    }

    async function loadThread() {
        if (!state.channel || !state.chat) return;
        const data = await api('/api/channels/' + encodeURIComponent(state.channel) + '/chats/' + encodeURIComponent(state.chat));
        const title = (state.chats.find(item => item.chat_id === state.chat) || {}).title || state.chat;
        $('threadTitle').textContent = title;
        $('threadReload').hidden = false;
        $('sendForm').hidden = false;
        renderThread(data.messages || []);
    }

    function selectChannel(id) {
        state.channel = id;
        state.chat = '';
        renderChannels();
        loadChats().catch(showError);
    }

    function selectChat(id) {
        state.chat = id;
        renderChats();
        loadThread().catch(showError);
    }

    function showError(error) {
        $('chScope').textContent = error.message || '出错了';
    }

    function openForm(channel) {
        state.editing = channel ? channel.id : '';
        $('chFormTitle').textContent = channel ? '编辑通道' : '新增通道';
        $('chKind').value = channel ? channel.kind : 'telegram';
        $('chName').value = channel ? channel.name : '';
        $('chToken').value = '';
        $('chEnabled').checked = channel ? !!channel.enabled : true;
        $('chAutoReply').checked = channel ? !!channel.auto_reply : false;
        $('chPersona').value = channel ? channel.persona_id : '';
        $('chToken').placeholder = channel && channel.has_token
            ? '已保存 ' + (channel.token_hint || '') + '，留空表示不改'
            : '123456:ABC-DEF…';
        $('chTokenHint').hidden = !channel;
        $('chTokenHint').textContent = 'token 不会回显，只能整串替换。';
        $('chErr').hidden = true;
        $('chDialog').showModal();
    }

    async function saveChannel() {
        const payload = {
            id: state.editing,
            kind: $('chKind').value,
            name: $('chName').value.trim(),
            token: $('chToken').value.trim(),
            enabled: $('chEnabled').checked,
            auto_reply: $('chAutoReply').checked,
            persona_id: $('chPersona').value.trim(),
        };
        try {
            const data = await api('/api/channels', { method: 'POST', body: JSON.stringify(payload) });
            state.channel = data.channel.id;
            $('chDialog').close();
            await loadChannels();
            await loadChats();
        } catch (error) {
            $('chErr').hidden = false;
            $('chErr').textContent = error.message;
        }
    }

    async function pollChannel(id) {
        $('chScope').textContent = '正在拉取…';
        try {
            const data = await api('/api/channels/' + encodeURIComponent(id) + '/poll', { method: 'POST', body: '{}' });
            $('chScope').textContent = '拉到 ' + (data.received || 0) + ' 条新消息'
                + (data.auto_reply ? '（自动回复已开）' : '');
        } catch (error) {
            $('chScope').textContent = error.message;
        }
        await loadChannels();
    }

    async function probeChannel(id) {
        $('chScope').textContent = '正在验 token…';
        try {
            const data = await api('/api/channels/' + encodeURIComponent(id) + '/probe', { method: 'POST', body: '{}' });
            $('chScope').textContent = 'token 可用 · @' + (data.username || data.name || '未知机器人');
        } catch (error) {
            $('chScope').textContent = error.message;
        }
        await loadChannels();
    }

    async function removeChannel(id) {
        if (!window.confirm('删除这个通道？本地会话记录会一起清掉。')) return;
        try {
            await api('/api/channels/' + encodeURIComponent(id), { method: 'DELETE' });
            if (state.channel === id) { state.channel = ''; state.chat = ''; }
            await loadChannels();
            renderThread([]);
            $('sendForm').hidden = true;
        } catch (error) {
            showError(error);
        }
    }

    async function sendMessage(event) {
        event.preventDefault();
        const text = $('sendText').value.trim();
        if (!text || !state.channel || !state.chat) return;
        const btn = $('sendBtn');
        btn.disabled = true;
        try {
            await api('/api/channels/' + encodeURIComponent(state.channel) + '/chats/'
                + encodeURIComponent(state.chat) + '/send', { method: 'POST', body: JSON.stringify({ text }) });
            $('sendText').value = '';
            await loadThread();
        } catch (error) {
            $('threadTitle').textContent = error.message;
        } finally {
            btn.disabled = false;
        }
    }

    $('chList').addEventListener('click', event => {
        const card = event.target.closest('.chan');
        if (!card) return;
        const id = card.dataset.id;
        const op = event.target.closest('button[data-op]');
        if (!op) { selectChannel(id); return; }
        const channel = state.channels.find(item => item.id === id);
        if (op.dataset.op === 'poll') pollChannel(id);
        if (op.dataset.op === 'probe') probeChannel(id);
        if (op.dataset.op === 'edit') openForm(channel);
        if (op.dataset.op === 'delete') removeChannel(id);
    });
    $('chatList').addEventListener('click', event => {
        const item = event.target.closest('.chat-item');
        if (item) selectChat(item.dataset.chat);
    });
    $('chNewBtn').addEventListener('click', () => openForm(null));
    $('chCancel').addEventListener('click', () => $('chDialog').close());
    $('chForm').addEventListener('submit', event => { event.preventDefault(); saveChannel(); });
    $('threadReload').addEventListener('click', () => loadThread().catch(showError));
    $('sendForm').addEventListener('submit', sendMessage);
    $('sendText').addEventListener('keydown', event => {
        if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); sendMessage(event); }
    });

    loadChannels().catch(error => {
        $('chScope').textContent = error.message;
        $('chList').innerHTML = '<p class="err">' + esc(error.message) + '</p>';
    });

    window.ChannelsPage = { state, reload: () => loadChannels() };
})();
