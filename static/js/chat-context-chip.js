/* 对话上下文入口：与画布侧「上下文环」同一语义，但只读展示工作台会话的轮数与自动压缩摘要。
 * 纯增量模块：不接管发送、不改动对话流程，失败时静默不显示。 */
(() => {
    'use strict';

    if (document.getElementById('quickToolbar')) return;   // 画布页已有自己的环
    if (!document.getElementById('chatTopbar')) return;

    const RING = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">'
        + '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-opacity=".28" stroke-width="2.4"/>'
        + '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"'
        + ' stroke-dasharray="1.2 60" data-ring></circle></svg>';

    let btn = null, menu = null, modal = null, state = null, timer = 0, requestId = 0;

    function api(path) {
        return fetch(path, {credentials: 'same-origin', headers: {'X-Art-MCP': '1'}})
            .then(response => response.ok ? response.json() : null)
            .catch(() => null);
    }

    function counts(conversation) {
        const messages = conversation.messages || [];
        const turns = messages.filter(item => item.role === 'assistant').length;
        const summary = conversation.history_summary || null;
        return {messages: messages.length, turns, compressed: Number(summary && summary.count || 0), summary};
    }

    function paint() {
        if (!btn || !state) return;
        const arc = btn.querySelector('[data-ring]');
        const label = btn.querySelector('[data-count]');
        const ratio = state.compressed ? 1 : Math.min(0.95, state.turns / 40);
        if (arc) arc.setAttribute('stroke-dasharray', (ratio * 56.5).toFixed(1) + ' 60');
        if (label) label.textContent = String(state.turns);
        btn.classList.toggle('is-hot', state.compressed > 0);
        btn.title = `上下文：${state.turns} 轮 / ${state.messages} 条消息`
            + (state.compressed ? ` · 已压缩 ${state.compressed} 轮` : '');
    }

    async function refresh(force) {
        const id = window.chatCurrentConversationId || '';
        if (!id) { state = {messages: 0, turns: 0, compressed: 0, summary: null}; paint(); return; }
        const now = Date.now();
        if (!force && now - (refresh.last || 0) < 1500) return;
        refresh.last = now;
        const ticket = ++requestId;
        const data = await api('/api/conversations/' + encodeURIComponent(id));
        if (ticket !== requestId || !data || !data.conversation) return;
        if ((window.chatCurrentConversationId || '') !== id) return;   // 期间已切换会话
        state = counts(data.conversation);
        paint();
    }

    function closeMenu() {
        if (menu) menu.hidden = true;
        btn?.setAttribute('aria-expanded', 'false');
    }

    function closeModal() {
        if (modal) modal.hidden = true;
    }

    function openSummary() {
        if (!state?.summary?.text) return;
        modal.querySelector('[data-summary]').textContent = state.summary.text;
        modal.hidden = false;
    }

    function buildMenu() {
        menu = document.createElement('div');
        menu.className = 'chat-ctx-menu';
        menu.hidden = true;
        menu.innerHTML = '<div class="chat-ctx-row" data-line></div>'
            + '<div class="chat-ctx-row" data-sub></div>'
            + '<button type="button" class="chat-ctx-item" data-view-summary hidden>查看摘要</button>'
            + '<div class="chat-ctx-note">对话变长时会自动把较早轮次压成摘要，原文仍保留在会话记录里。</div>';
        document.body.append(menu);
        menu.querySelector('[data-view-summary]').onclick = () => { closeMenu(); openSummary(); };
        document.addEventListener('click', event => {
            if (menu.hidden) return;
            if (menu.contains(event.target) || btn.contains(event.target)) return;
            closeMenu();
        });
        document.addEventListener('keydown', event => { if (event.key === 'Escape') { closeMenu(); closeModal(); } });
    }

    function paintMenu() {
        if (!menu) return;
        const line = menu.querySelector('[data-line]');
        const sub = menu.querySelector('[data-sub]');
        const view = menu.querySelector('[data-view-summary]');
        if (!state || !window.chatCurrentConversationId) {
            line.textContent = '当前还没有对话';
            sub.textContent = '发一句之后这里会显示轮数。';
            view.hidden = true;
            return;
        }
        line.textContent = `${state.turns} 轮 · ${state.messages} 条消息`;
        sub.textContent = state.compressed
            ? `较早的 ${state.compressed} 轮已压缩成摘要`
            : '尚未触发压缩';
        view.hidden = !state.summary?.text;
    }

    function buildModal() {
        modal = document.createElement('div');
        modal.className = 'chat-ctx-modal';
        modal.hidden = true;
        modal.innerHTML = '<div class="chat-ctx-card" role="dialog" aria-modal="true" aria-label="较早对话摘要">'
            + '<header><strong>较早对话摘要</strong><button type="button" class="chat-ctx-close" aria-label="关闭">×</button></header>'
            + '<pre data-summary></pre></div>';
        document.body.append(modal);
        modal.querySelector('.chat-ctx-close').onclick = closeModal;
        modal.addEventListener('click', event => { if (event.target === modal) closeModal(); });
    }

    function build() {
        if (document.getElementById('chatContextBtn')) return;
        btn = document.createElement('button');
        btn.id = 'chatContextBtn';
        btn.type = 'button';
        btn.className = 'chat-top-btn chat-icon-btn chat-ctx-btn';
        btn.setAttribute('aria-label', '上下文与压缩');
        btn.setAttribute('aria-haspopup', 'menu');
        btn.setAttribute('aria-expanded', 'false');
        btn.innerHTML = RING + '<span class="chat-ctx-count" data-count>0</span>';
        btn.onclick = async () => {
            const willOpen = menu.hidden;
            closeMenu();
            if (!willOpen) return;
            await refresh(true);
            paintMenu();
            const rect = btn.getBoundingClientRect();
            menu.style.left = Math.max(8, Math.min(window.innerWidth - 248, rect.right - 240)) + 'px';
            menu.style.top = Math.round(rect.bottom + 8) + 'px';
            menu.hidden = false;
            btn.setAttribute('aria-expanded', 'true');
        };
        if (!window.ChatShell || !window.ChatShell.mount(btn)) return;
        buildMenu();
        buildModal();
        refresh(true);
        // 会话切换或新消息落进列表时立刻刷新一次，轮询只做兜底
        const thread = document.getElementById('chatThread');
        if (thread && window.MutationObserver) {
            let queued = 0;
            new MutationObserver(() => {
                if (queued) return;
                queued = setTimeout(() => { queued = 0; refresh(false); }, 1500);
            }).observe(thread, {childList: true});
        }
        // 不做定时轮询：会话接口返回整段对话，长会话轮询会把页面拖慢。
        // 只在消息列表变化、标签页回到前台、以及点开菜单时刷新。
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') refresh(true);
        });
        window.addEventListener('beforeunload', () => clearInterval(timer), {once: true});
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build, {once: true});
    else build();
})();
