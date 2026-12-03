/* 对话上下文入口：顶栏一个环 + 输入区一条细状态，点开是「上下文分析」面板。
 * 版式参考 billion-context 的 `/acp`：发出去多少 / 会话累计多少 / 构成条形图 /
 * 下次自动压缩还差多少 / 摘要块账本（最近一块可展开）。
 * 数据来自 GET /api/conversations/{id}/context，压缩 POST .../context/compact，
 * 展开 POST .../context/decompress。 */
(() => {
    'use strict';

    if (document.getElementById('quickToolbar')) return;   // 画布页已有自己的环
    if (!document.getElementById('chatTopbar')) return;

    const RING = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">'
        + '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-opacity=".28" stroke-width="2.4"/>'
        + '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"'
        + ' stroke-dasharray="56.5 60" data-ring transform="rotate(-90 12 12)"></circle></svg>';
    const ARC = 56.5;
    const BREAKDOWN = [
        ['system', '系统提示'],
        ['summary', '摘要'],
        ['media', '附件与图片'],
        ['text', '对话文本'],
    ];

    let btn = null, menu = null, modal = null, mini = null, state = null, requestId = 0, busy = false;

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

    function percentOf() {
        return state ? Math.max(0, Math.min(100, Number(state.percent || 0))) : 0;
    }

    function paint() {
        if (!btn) return;
        const arc = btn.querySelector('[data-ring]');
        const label = btn.querySelector('[data-count]');
        const percent = percentOf();
        if (arc) arc.setAttribute('stroke-dasharray', (ARC * percent / 100).toFixed(1) + ' 60');
        if (label) label.textContent = state ? String(Math.round(percent)) : '0';
        btn.classList.toggle('is-warm', percent >= 70 && percent < 85);
        btn.classList.toggle('is-hot', percent >= 85);
        btn.classList.toggle('is-busy', busy);
        btn.title = state
            ? `上下文：已发 ${state.tokens.toLocaleString('zh-CN')} / ${state.window.toLocaleString('zh-CN')} tokens（${percent}%）`
                + (state.blocks && state.blocks.length ? ` · ${state.blocks.length} 个摘要块` : '')
            : '上下文与压缩';
        paintMini();
        if (menu && !menu.hidden) paintMenu();
    }

    function paintMini() {
        if (!mini) return;
        if (!state || !window.chatCurrentConversationId) {
            mini.hidden = true;
            return;
        }
        mini.hidden = false;
        mini.classList.toggle('is-warm', percentOf() >= 70 && percentOf() < 85);
        mini.classList.toggle('is-hot', percentOf() >= 85);
        const text = mini.querySelector('[data-mini-text]');
        if (text) text.textContent = `上下文 ${Math.round(percentOf())}% · ${k(state.tokens)} / ${k(state.window)}`;
        mini.title = '上下文分析：构成、摘要块、立即压缩';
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

    async function decompress(blockId) {
        const id = window.chatCurrentConversationId || '';
        if (!id || busy) return false;
        busy = true;
        paint();
        closeMenu();
        try {
            const data = await api('/api/conversations/' + encodeURIComponent(id) + '/context/decompress',
                {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Art-MCP': '1'},
                 body: JSON.stringify({block_id: blockId || ''})});
            await refresh(true);
            toast('已展开，原文回到上下文', 'success');
            return data;
        } catch (error) {
            toast(error.message || '展开失败', 'error');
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
            + '<div class="chat-ctx-row" data-session></div>'
            + '<div class="chat-ctx-section">构成（本次发送）</div>'
            + '<ul class="chat-ctx-break">'
            + BREAKDOWN.map(([key, label]) => '<li data-key="' + key + '"><span>' + label + '</span>'
                + '<i><b data-fill></b></i><em data-value>0</em></li>').join('')
            + '</ul>'
            + '<div class="chat-ctx-row" data-nudge></div>'
            + '<div class="chat-ctx-section" data-blockhead>摘要块</div>'
            + '<ul class="chat-ctx-blocks" data-blocks></ul>'
            + '<div class="chat-ctx-actions">'
            + '<button type="button" class="chat-ctx-item" data-compact>立即压缩</button>'
            + '<button type="button" class="chat-ctx-item" data-view-summary hidden>查看摘要</button>'
            + '</div>'
            + '<div class="chat-ctx-note">超过窗口 85% 会自动压缩较早轮次；手动压缩同样只留摘要，原文仍在会话记录里。</div>';
        document.body.append(menu);
        menu.querySelector('[data-view-summary]').onclick = () => { closeMenu(); openSummary(); };
        menu.querySelector('[data-compact]').onclick = () => compact();
        menu.addEventListener('click', event => {
            const expand = event.target.closest('[data-expand]');
            if (expand) {
                event.preventDefault();
                decompress(expand.dataset.expand || '');
            }
        });
        document.addEventListener('click', event => {
            if (menu.hidden) return;
            if (menu.contains(event.target) || btn.contains(event.target)
                || (mini && mini.contains(event.target))) return;
            closeMenu();
        });
        document.addEventListener('keydown', event => { if (event.key === 'Escape') { closeMenu(); closeModal(); } });
    }

    function paintMenu() {
        if (!menu) return;
        const percent = menu.querySelector('[data-percent]');
        const cap = menu.querySelector('[data-cap]');
        const bar = menu.querySelector('[data-bar]');
        const session = menu.querySelector('[data-session]');
        const nudge = menu.querySelector('[data-nudge]');
        const head = menu.querySelector('[data-blockhead]');
        const blocks = menu.querySelector('[data-blocks]');
        const view = menu.querySelector('[data-view-summary]');
        const compactBtn = menu.querySelector('[data-compact]');
        if (!state || !window.chatCurrentConversationId) {
            percent.textContent = '0%';
            cap.textContent = '当前还没有对话';
            if (bar) bar.style.width = '0%';
            session.textContent = '发一句之后这里会显示 token 占用。';
            nudge.textContent = '';
            head.textContent = '摘要块';
            blocks.innerHTML = '';
            menu.querySelectorAll('[data-key]').forEach(row => {
                row.querySelector('[data-fill]').style.width = '0%';
                row.querySelector('[data-value]').textContent = '0';
            });
            view.hidden = true;
            compactBtn.disabled = true;
            return;
        }
        percent.textContent = Math.round(state.percent) + '%';
        cap.textContent = `已发 ${k(state.tokens)} / ${k(state.window)}`;
        if (bar) {
            bar.style.width = Math.max(2, Math.min(100, state.percent)) + '%';
            bar.dataset.level = state.percent >= 85 ? 'hot' : state.percent >= 70 ? 'warm' : 'ok';
        }
        const total = state.session || {tokens: state.tokens, turns: state.turns, messages: state.messages};
        session.textContent = `会话累计 ${k(total.tokens)} · ${state.turns} 轮 · ${state.messages} 条（含已压原文）`;
        (state.breakdown || []).forEach(item => {
            const row = menu.querySelector('[data-key="' + item.key + '"]');
            if (!row) return;
            row.querySelector('[data-fill]').style.width = Math.max(0, Math.min(100, item.percent)) + '%';
            row.querySelector('[data-value]').textContent = `${k(item.tokens)} · ${Math.round(item.percent)}%`;
        });
        const gate = state.nudge || {};
        nudge.textContent = gate.ready
            ? `已到自动压缩线（${k(state.compact_at)}），下一轮会压缩`
            : `下次自动压缩还差 ${k(gate.remaining)}（线在 ${k(state.compact_at)}）`;
        const list = state.blocks || [];
        const compressed = list.reduce((sum, item) => sum + Number(item.tokens || 0), 0);
        const folded = list.length ? Number((state.summary && state.summary.chars) || 0) : 0;
        head.textContent = list.length
            ? `摘要块 ${list.length} 个 · ${k(compressed)} → ${folded} 字`
            : '摘要块 · 还没压缩过';
        blocks.innerHTML = list.map(item => '<li>'
            + '<span class="chat-ctx-bid">b' + String(item.id).replace(/^b/, '') + '</span>'
            + `<span class="chat-ctx-bsize">${k(item.tokens)} → ${item.chars} 字</span>`
            + `<span class="chat-ctx-btopic">${(item.topic || '较早对话').replace(/[<>&]/g, '')}</span>`
            + (item.latest
                ? '<button type="button" class="chat-ctx-bexpand" data-expand="' + item.id + '"'
                  + (busy ? ' disabled' : '') + '>展开</button>'
                : '<span class="chat-ctx-bfold">已折叠</span>')
            + '</li>').join('');
        view.hidden = !state.summary?.text;
        compactBtn.disabled = busy;
        compactBtn.textContent = busy ? '处理中…' : '立即压缩';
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

    function openMenu(anchor) {
        if (!menu) return;
        const rect = (anchor || btn).getBoundingClientRect();
        const width = 288;
        menu.style.left = Math.max(8, Math.min(window.innerWidth - width - 8, rect.right - width)) + 'px';
        const above = rect.top > 420;
        menu.style.top = above ? '' : Math.round(rect.bottom + 8) + 'px';
        menu.style.bottom = above ? Math.round(window.innerHeight - rect.top + 8) + 'px' : '';
        menu.hidden = false;
        btn.setAttribute('aria-expanded', 'true');
    }

    function buildMini() {
        if (document.querySelector('.chat-ctx-mini')) return;
        const dock = document.getElementById('composerDock');
        const composer = document.getElementById('generationComposer');
        if (!dock || !composer) return;
        mini = document.createElement('button');
        mini.type = 'button';
        mini.className = 'chat-ctx-mini';
        mini.hidden = true;
        mini.innerHTML = '<span data-mini-dot></span><span data-mini-text></span>';
        dock.insertBefore(mini, composer);
        mini.onclick = async event => {
            event.stopPropagation();
            if (!menu.hidden) return closeMenu();
            await refresh(true);
            paintMenu();
            openMenu(mini);
        };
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
            openMenu(btn);
        };
        if (!window.ChatShell || !window.ChatShell.mount(btn)) return;
        buildMenu();
        buildModal();
        buildMini();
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
        decompress,
        stats: () => state,
        percent: () => (state ? state.percent : 0),
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build, {once: true});
    else build();
})();
