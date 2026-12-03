/* 对话上下文入口：一个环显示「已用 token / 模型窗口」，点开能看细账、手动压缩、看摘要。
 * 数字来自 GET /api/conversations/{id}/context（后端按 token 估算），
 * 压缩走 POST .../context/compact，和自动压缩共用同一份 history_summary。 */
(() => {
    'use strict';

    if (document.getElementById('quickToolbar')) return;   // 画布页已有自己的环
    if (!document.getElementById('chatTopbar')) return;

    const RING = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">'
        + '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-opacity=".28" stroke-width="2.4"/>'
        + '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"'
        + ' stroke-dasharray="56.5 60" data-ring transform="rotate(-90 12 12)"></circle></svg>';

    const ARC = 56.5;
    let btn = null, menu = null, modal = null, state = null, requestId = 0, busy = false;

    function api(path, options) {
        return fetch(path, {...(options || {}), credentials: 'same-origin', headers: {'X-Art-MCP': '1'}})
            .then(async response => {
                const data = await response.json().catch(() => ({}));
                if (!response.ok) {
                    const detail = data && data.detail;
                    throw new Error(typeof detail === 'string' ? detail : '请求失败');
                }
                return data;
            });
    }

    function toast(message, type) {
        if (typeof window.toast === 'function') return window.toast(message, type ? {type} : undefined);
        if (window.UIKit && typeof window.UIKit.toast === 'function') return window.UIKit.toast(message, {type: type || 'info'});
        console.log('[ChatContext]', message);
    }

    function k(value) {
        const number = Number(value || 0);
        if (number >= 1000000) return (number / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
        if (number >= 1000) return (number / 1000).toFixed(1).replace(/\.0$/, '') + 'k';
        return String(Math.round(number));
    }

    function paint() {
        if (!btn) return;
        const arc = btn.querySelector('[data-ring]');
        const label = btn.querySelector('[data-count]');
        const percent = state ? Math.max(0, Math.min(100, Number(state.percent || 0))) : 0;
        if (arc) arc.setAttribute('stroke-dasharray', (ARC * percent / 100).toFixed(1) + ' 60');
        if (label) label.textContent = state ? String(Math.round(percent)) : '0';
        btn.classList.toggle('is-warm', percent >= 70 && percent < 85);
        btn.classList.toggle('is-hot', percent >= 85);
        btn.classList.toggle('is-busy', busy);
        btn.title = state
            ? `上下文：${state.tokens.toLocaleString('zh-CN')} / ${state.window.toLocaleString('zh-CN')} tokens（${percent}%）`
                + (state.summary && state.summary.count ? ` · 已压缩 ${state.summary.count} 条` : '')
            : '上下文与压缩';
        if (menu && !menu.hidden) paintMenu();
    }

    async function refresh(force) {
        const id = window.chatCurrentConversationId || '';
        if (!id) {
            state = null;
            paint();
            return;
        }
        const now = Date.now();
        if (!force && now - (refresh.last || 0) < 1200) return;
        refresh.last = now;
        const ticket = ++requestId;
        const chars = Number(window.chatContextSystemChars || 0);
        try {
            const data = await api('/api/conversations/' + encodeURIComponent(id) + '/context'
                + '?system_chars=' + encodeURIComponent(chars));
            if (ticket !== requestId) return;
            if ((window.chatCurrentConversationId || '') !== id) return;   // 期间已切换会话
            state = data;
        } catch (error) {
            state = null;
        }
        paint();
    }

    async function compact() {
        const id = window.chatCurrentConversationId || '';
        if (!id || busy) return false;
        busy = true;
        paint();
        closeMenu();
        try {
            const data = await api('/api/conversations/' + encodeURIComponent(id) + '/context/compact',
                {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Art-MCP': '1'}, body: JSON.stringify({})});
            await refresh(true);
            toast(`已把较早的 ${data.compacted} 条压成摘要`, 'success');
            return true;
        } catch (error) {
            toast(error.message || '压缩失败', 'error');
            return false;
        } finally {
            busy = false;
            paint();
        }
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
        menu.innerHTML = '<div class="chat-ctx-head"><span data-percent>0%</span><span data-cap>0 / 0</span></div>'
            + '<div class="chat-ctx-bar"><i data-bar></i></div>'
            + '<div class="chat-ctx-row" data-line></div>'
            + '<div class="chat-ctx-row" data-sub></div>'
            + '<div class="chat-ctx-actions">'
            + '<button type="button" class="chat-ctx-item" data-compact>立即压缩</button>'
            + '<button type="button" class="chat-ctx-item" data-view-summary hidden>查看摘要</button>'
            + '</div>'
            + '<div class="chat-ctx-note">超过窗口 85% 会自动压缩较早轮次；手动压缩同样只留摘要，原文仍在会话记录里。</div>';
        document.body.append(menu);
        menu.querySelector('[data-view-summary]').onclick = () => { closeMenu(); openSummary(); };
        menu.querySelector('[data-compact]').onclick = () => compact();
        document.addEventListener('click', event => {
            if (menu.hidden) return;
            if (menu.contains(event.target) || btn.contains(event.target)) return;
            closeMenu();
        });
        document.addEventListener('keydown', event => { if (event.key === 'Escape') { closeMenu(); closeModal(); } });
    }

    function paintMenu() {
        if (!menu) return;
        const percent = menu.querySelector('[data-percent]');
        const cap = menu.querySelector('[data-cap]');
        const bar = menu.querySelector('[data-bar]');
        const line = menu.querySelector('[data-line]');
        const sub = menu.querySelector('[data-sub]');
        const view = menu.querySelector('[data-view-summary]');
        const compactBtn = menu.querySelector('[data-compact]');
        if (!state || !window.chatCurrentConversationId) {
            percent.textContent = '0%';
            cap.textContent = '当前还没有对话';
            if (bar) bar.style.width = '0%';
            line.textContent = '发一句之后这里会显示 token 占用。';
            sub.textContent = '';
            view.hidden = true;
            compactBtn.disabled = true;
            return;
        }
        percent.textContent = Math.round(state.percent) + '%';
        cap.textContent = `${k(state.tokens)} / ${k(state.window)} tokens`;
        if (bar) {
            bar.style.width = Math.max(2, Math.min(100, state.percent)) + '%';
            bar.dataset.level = state.percent >= 85 ? 'hot' : state.percent >= 70 ? 'warm' : 'ok';
        }
        line.textContent = `${state.turns} 轮 · ${state.messages} 条消息`;
        sub.textContent = state.summary && state.summary.count
            ? `较早的 ${state.summary.count} 条已压成 ${state.summary.chars} 字摘要`
            : `还没压缩过；到 ${k(state.compact_at)} tokens 自动压缩`;
        view.hidden = !state.summary?.text;
        compactBtn.disabled = busy;
        compactBtn.textContent = busy ? '压缩中…' : '立即压缩';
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
            menu.style.left = Math.max(8, Math.min(window.innerWidth - 268, rect.right - 260)) + 'px';
            menu.style.top = Math.round(rect.bottom + 8) + 'px';
            menu.hidden = false;
            btn.setAttribute('aria-expanded', 'true');
        };
        if (!window.ChatShell || !window.ChatShell.mount(btn)) return;
        buildMenu();
        buildModal();
        paint();
        refresh(true);
        // 会话切换或新消息落进列表时立刻刷新一次；接口只算统计，比拉整段会话便宜
        const thread = document.getElementById('chatThread');
        if (thread && window.MutationObserver) {
            let queued = 0;
            new MutationObserver(() => {
                if (queued) return;
                queued = setTimeout(() => { queued = 0; refresh(false); }, 1200);
            }).observe(thread, {childList: true});
        }
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') refresh(true);
        });
        // 一轮对话结束后紧接着刷新：此时会话刚存好，数字最准
        document.addEventListener('xy:chat-done', () => refresh(true));
    }

    window.ChatContext = {
        refresh: () => refresh(true),
        compact,
        stats: () => state,
        percent: () => (state ? state.percent : 0),
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build, {once: true});
    else build();
})();
