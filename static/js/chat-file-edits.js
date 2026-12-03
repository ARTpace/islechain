/* 这一轮改过哪些文件：贴在回答下面，带 +N -M、撤销、查看变更。
 * 数据来自对话流里的 file_edits 事件（run_id 就是这一轮的快照运行段），
 * 撤销和变更都走既有的 /api/packs/workspace/* 接口，不另开写文件的通道。 */
(() => {
    'use strict';

    const ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/></svg>';
    const UNDO_ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>';

    const escapeText = value => String(value ?? '').replace(/[&<>]/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[ch]));
    const escapeAttr = value => escapeText(value).replace(/"/g, '&quot;');
    const token = () => localStorage.getItem('xy_auth_token') || '';
    const baseName = path => String(path || '').split(/[\\/]/).pop() || String(path || '');

    function headers() {
        const value = {'Content-Type': 'application/json'};
        if (token()) value.Authorization = 'Bearer ' + token();
        return value;
    }

    function toast(message, type) {
        if (typeof window.toast === 'function') return window.toast(message, type ? {type} : undefined);
        if (window.UIKit && typeof window.UIKit.toast === 'function') return window.UIKit.toast(message, {type: type || 'info'});
        console.log('[ChatFileEdits]', message);
    }

    function normalize(item) {
        return {
            path: String(item.path || ''),
            existed: !!item.existed,
            undone: !!item.undone,
            skipped: item.skipped || '',
            steps: Math.max(1, Number(item.steps || 1)),
            added: Number(item.added || 0),
            removed: Number(item.removed || 0),
            hunks: Array.isArray(item.hunks) ? item.hunks : [],
            binary: !!item.binary,
            truncated: !!item.truncated,
        };
    }

    function statsHtml(item) {
        if (item.undone) return '<span class="fel-undone">已撤销</span>';
        if (item.binary) return '<span class="fel-note">二进制文件</span>';
        if (item.truncated) return '<span class="fel-note">改动较大</span>';
        if (!item.added && !item.removed) return '<span class="fel-note">内容未变</span>';
        return (item.added ? '<span class="fel-add">+' + item.added + '</span>' : '')
            + (item.removed ? '<span class="fel-del">-' + item.removed + '</span>' : '');
    }

    function diffHtml(item) {
        if (item.binary) return '<div class="fel-diff"><div class="fel-diff-empty">二进制文件，没有逐行对比</div></div>';
        if (!item.hunks.length) {
            return '<div class="fel-diff"><div class="fel-diff-empty">'
                + (item.truncated ? '改动太大，只给统计' : '内容没有变化') + '</div></div>';
        }
        const hunks = item.hunks.map(hunk => {
            const lines = (hunk.lines || []).map(line => {
                const kind = line.kind === '+' ? 'add' : line.kind === '-' ? 'del' : 'ctx';
                return '<div class="fel-line fel-' + kind + '"><span class="fel-sign">' + escapeText(line.kind)
                    + '</span><span class="fel-code">' + escapeText(line.text) + '</span></div>';
            }).join('');
            return '<div class="fel-hunk"><div class="fel-hunk-head">' + escapeText(hunk.header || '') + '</div>' + lines + '</div>';
        }).join('');
        return '<div class="fel-diff"><div class="fel-diff-head"><span class="fel-diff-path">'
            + escapeText(item.path) + '</span><button type="button" class="fel-diff-close" data-fel-act="close">收起</button></div>'
            + hunks + '</div>';
    }

    function render(card, state) {
        const items = state.items || [];
        const multi = items.length > 1;
        const rows = items.map(item => {
            const opened = state.open === item.path;
            return '<div class="fel-row' + (item.undone ? ' is-undone' : '') + '" data-path="' + escapeAttr(item.path) + '">'
                + '<span class="fel-icon" aria-hidden="true">' + ICON + '</span>'
                + '<div class="fel-main">'
                + '<div class="fel-title"><span class="fel-lead">已编辑</span>'
                + '<b class="fel-name" title="' + escapeAttr(item.path) + '">' + escapeText(baseName(item.path)) + '</b></div>'
                + '<div class="fel-stat">' + statsHtml(item) + (item.skipped ? '<span class="fel-note">' + escapeText(item.skipped) + '</span>' : '') + '</div>'
                + '</div>'
                + '<div class="fel-actions">'
                + '<button type="button" class="fel-btn" data-fel-act="undo"' + (item.undone ? ' disabled' : '') + '>撤销 ' + UNDO_ICON + '</button>'
                + '<button type="button" class="fel-btn fel-btn-primary" data-fel-act="diff"' + (opened ? ' aria-expanded="true"' : '') + '>查看变更</button>'
                + '</div></div>'
                + (opened ? diffHtml(item) : '');
        }).join('');
        const head = multi
            ? '<div class="fel-more"><span>这一轮改了 ' + items.length + ' 个文件</span>'
                + '<button type="button" class="fel-btn fel-btn-quiet" data-fel-act="undo-all">全部撤销</button></div>'
            : '';
        card.innerHTML = head + rows;
    }

    async function request(path, options) {
        const response = await fetch(path, {...options, headers: headers(), credentials: 'same-origin'});
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = data && data.detail;
            throw new Error(typeof detail === 'string' ? detail : '请求失败');
        }
        return data;
    }

    async function undo(card, state, path) {
        if (state.busy) return;
        const item = path ? state.items.find(row => row.path === path) : null;
        state.busy = true;
        card.classList.add('is-busy');
        try {
            await request('/api/packs/workspace/undo', {
                method: 'POST',
                body: JSON.stringify({path: path || null, steps: item ? item.steps : undefined, run_id: state.runId || null})
            });
            if (item) item.undone = true;
            else state.items.forEach(row => { row.undone = true; });
            state.open = '';
            render(card, state);
            toast(path ? '已撤销 ' + baseName(path) : '已撤销这一轮的文件改动', 'success');
        } catch (error) {
            toast(error.message || '撤销失败', 'error');
        } finally {
            state.busy = false;
            card.classList.remove('is-busy');
        }
    }

    function bind(card) {
        card.addEventListener('click', event => {
            const button = event.target.closest('[data-fel-act]');
            if (!button) return;
            const state = card._fel;
            if (!state) return;
            const action = button.dataset.felAct;
            const row = button.closest('.fel-row');
            const path = row ? row.dataset.path : '';
            if (action === 'diff') {
                state.open = state.open === path ? '' : path;
                render(card, state);
                return;
            }
            if (action === 'close') {
                state.open = '';
                render(card, state);
                return;
            }
            if (action === 'undo') undo(card, state, path);
            if (action === 'undo-all') undo(card, state, '');
        });
    }

    async function refresh(card, state) {
        if (!state.runId) return;
        try {
            const fresh = await request('/api/packs/workspace/turn?run_id=' + encodeURIComponent(state.runId), {method: 'GET'});
            if (!fresh || !Array.isArray(fresh.items) || !fresh.items.length) return;
            if (state.busy) return;
            state.items = fresh.items.map(normalize);
            if (state.open && !state.items.some(item => item.path === state.open)) state.open = '';
            render(card, state);
        } catch (error) {
            /* 快照过期或被清理：保留消息里的那一份，不打扰用户 */
        }
    }

    function attach(row, data) {
        if (!row || !data || !Array.isArray(data.items) || !data.items.length) return null;
        const stack = row.querySelector('.chat-stack') || row;
        let card = stack.querySelector(':scope > .chat-file-edits');
        if (!card) {
            card = document.createElement('div');
            card.className = 'chat-file-edits';
            const foot = stack.querySelector(':scope > .chat-asst-foot');
            if (foot) stack.insertBefore(card, foot);
            else stack.appendChild(card);
            bind(card);
        }
        card._fel = {runId: data.run_id || '', items: data.items.map(normalize), open: '', busy: false};
        render(card, card._fel);
        refresh(card, card._fel);
        return card;
    }

    window.ChatFileEdits = {attach};
})();
