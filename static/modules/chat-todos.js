/* 对话页「待办」卡：接收 SSE 的 todo 事件（core/agent_runtime.py 已经 emit），按会话落 localStorage 并渲染。 */
(() => {
    'use strict';

    const HOST_ID = 'chatTodosHost';
    const KEY = cid => 'xy_chat_todos:' + (cid || 'scratch');
    const STATUS_TEXT = { pending: '待做', in_progress: '进行中', completed: '完成' };
    const state = { cid: '', items: [], open: false, mounted: false, timer: null };
    let host = null;

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    function normalize(items) {
        if (!Array.isArray(items)) return [];
        return items.filter(item => item && typeof item.text === 'string' && item.text.trim()
            && STATUS_TEXT[item.status]).slice(0, 12)
            .map(item => ({ text: item.text.trim().slice(0, 160), status: item.status }));
    }

    function read(cid) {
        try {
            return normalize(JSON.parse(localStorage.getItem(KEY(cid)) || '[]'));
        } catch (error) {
            return [];
        }
    }

    function write(cid, items) {
        try {
            if (items.length) localStorage.setItem(KEY(cid), JSON.stringify(items));
            else localStorage.removeItem(KEY(cid));
        } catch (error) {}
    }

    function shell() {
        if (!host) host = document.getElementById(HOST_ID);
        return host;
    }

    function mount() {
        const node = shell();
        if (!node) return false;
        if (state.mounted && node.firstElementChild) return true;
        node.innerHTML = `
            <section class="ct-card" aria-label="本轮待办">
                <button type="button" class="ct-head" data-ct-toggle aria-expanded="false">
                    <span class="ct-title">待办</span>
                    <span class="ct-count" data-ct-count></span>
                    <svg class="ct-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none"
                         stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
                </button>
                <div class="ct-bar"><i data-ct-bar></i></div>
                <ol class="ct-list" data-ct-list></ol>
                <div class="ct-foot"><button type="button" data-ct-clear>清除已完成</button></div>
            </section>`;
        node.querySelector('[data-ct-toggle]').addEventListener('click', () => {
            state.open = !state.open;
            node.querySelector('[data-ct-toggle]').setAttribute('aria-expanded', String(state.open));
            node.classList.toggle('is-collapsed', !state.open);
        });
        node.querySelector('[data-ct-clear]').addEventListener('click', () => {
            const keep = state.items.filter(item => item.status !== 'completed');
            setItems(state.cid, keep);
        });
        state.mounted = true;
        return true;
    }

    function render() {
        const node = shell();
        if (!node) return;
        const done = state.items.filter(item => item.status === 'completed').length;
        const total = state.items.length;
        node.hidden = !total;
        document.body.classList.toggle('chat-has-todos', !!total);
        if (!total) return;
        if (!mount()) return;
        node.querySelector('[data-ct-count]').textContent = done + '/' + total;
        node.querySelector('[data-ct-bar]').style.width = Math.round(done / total * 100) + '%';
        node.querySelector('[data-ct-list]').innerHTML = state.items.map(item => {
            const mark = item.status === 'completed' ? '✓' : (item.status === 'in_progress' ? '●' : '○');
            return `<li class="ct-item is-${item.status}" title="${STATUS_TEXT[item.status]}">
                <span class="ct-mark" aria-hidden="true">${mark}</span>
                <span class="ct-text">${esc(item.text)}</span>
            </li>`;
        }).join('');
        node.classList.toggle('is-collapsed', !state.open);
    }

    function setItems(cid, items) {
        state.cid = cid || '';
        state.items = normalize(items);
        write(state.cid, state.items);
        render();
    }

    function currentCid() {
        return window.chatCurrentConversationId || state.cid || '';
    }

    /** SSE 的 todo 事件入口 */
    function apply(items) {
        setItems(currentCid(), items);
    }

    /** 切换 / 新建会话时调用，读回该会话的待办 */
    function switchTo(cid) {
        state.cid = cid || '';
        state.items = read(state.cid);
        render();
    }

    function start() {
        if (mount()) {
            switchTo(currentCid());
            return;
        }
        if (state.timer) return;
        let left = 40;
        state.timer = setInterval(() => {
            if (mount()) {
                clearInterval(state.timer);
                state.timer = null;
                switchTo(currentCid());
            } else if (--left <= 0) {
                clearInterval(state.timer);
                state.timer = null;
            }
        }, 500);
    }

    window.ChatTodos = { apply, switchTo, clear: () => setItems(state.cid, []), items: () => state.items.slice() };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once: true});
    else start();
})();
