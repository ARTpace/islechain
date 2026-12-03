/* 工作台的「撤销」入口：只读列出 AI 最近写过的文件，按文件或按最近一段运行回滚。
 * 接口沿用画布那套 /api/packs/workspace/history + /undo，不新增后端。 */
(() => {
    'use strict';

    if (document.getElementById('quickToolbar')) return;    // 画布已有自己的撤销按钮
    if (!window.ChatShell) return;
    const LIMIT = 20;

    function token() {
        return localStorage.getItem('xy_auth_token') || '';
    }

    async function call(path, options = {}) {
        const headers = {'Content-Type': 'application/json'};
        if (token()) headers.Authorization = 'Bearer ' + token();
        const response = await fetch(path, {...options, headers, credentials: 'same-origin'});
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = data && data.detail;
            throw new Error(typeof detail === 'string' ? detail : '请求失败');
        }
        return data;
    }

    const clock = at => {
        const value = at ? new Date(at) : null;
        if (!value || Number.isNaN(value.getTime())) return '';
        return value.toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'});
    };
    const name = path => String(path || '').split(/[\\/]/).pop() || String(path || '');

    const button = document.createElement('button');
    button.type = 'button';
    button.id = 'chatUndoBtn';
    button.className = 'chat-top-btn chat-icon-btn';
    button.title = '撤销 AI 的文件改动';
    button.setAttribute('aria-label', '撤销 AI 的文件改动');
    button.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        + '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg><span class="chat-undo-count" hidden>0</span>';
    const bubble = button.querySelector('.chat-undo-count');

    const panel = document.createElement('div');
    panel.id = 'chatUndoPanel';
    panel.className = 'chat-undo-panel';
    panel.hidden = true;

    let items = [];
    let busy = false;

    function renderPanel(state = '') {
        const pending = items.filter(item => !item.undone && !item.skipped);
        const rows = pending.length
            ? pending.map(item => `<li class="chat-undo-row" data-path="${escapeAttr(item.path)}" data-run="${escapeAttr(item.run_id)}">
                    <span class="chat-undo-file" title="${escapeAttr(item.path)}">${escapeText(name(item.path))}</span>
                    <span class="chat-undo-meta">${item.existed ? '改动' : '新建'}${item.skipped ? ' · 已跳过' : ''} ${clock(item.at)}</span>
                    <button type="button" class="chat-undo-one" data-undo-one="${escapeAttr(item.path)}">撤销这个</button>
                </li>`).join('')
            : (state ? '' : '<li class="chat-undo-empty">还没有可撤销的文件改动。AI 改过工作区文件后，这里会列出来。</li>');
        panel.innerHTML = `
            <div class="chat-undo-head">
                <strong>撤销文件改动</strong>
                <button type="button" class="chat-undo-close" aria-label="关闭">×</button>
            </div>
            <p class="chat-undo-note">${pending.length ? `最近 ${pending.length} 处 AI 写入；撤销会按备份还原原文件。` : ''}</p>
            <ul class="chat-undo-list">${rows}</ul>
            ${pending.length ? '<button type="button" class="chat-undo-all">回滚最近一次运行的全部改动</button>' : ''}
            <p class="chat-undo-state">${escapeText(state)}</p>`;
        panel.querySelector('.chat-undo-close').onclick = close;
        panel.querySelector('.chat-undo-all')?.addEventListener('click', undoRun);
        panel.querySelectorAll('[data-undo-one]').forEach(node => {
            node.addEventListener('click', () => undoOne(node.dataset.undoOne));
        });
    }

    function escapeText(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }
    function escapeAttr(value) {
        return escapeText(value).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    async function refresh() {
        const data = await call('/api/packs/workspace/history?limit=' + LIMIT);
        items = Array.isArray(data.items) ? data.items : [];
        const pending = items.filter(item => !item.undone && !item.skipped).length;
        bubble.textContent = String(pending);
        bubble.hidden = !pending;
        button.dataset.undoCount = String(pending);
        button.title = pending ? `撤销 AI 的文件改动（${pending} 处待撤销）` : '撤销 AI 的文件改动';
        renderPanel();
    }

    function place() {
        const rect = button.getBoundingClientRect();
        panel.style.top = Math.round(rect.bottom + 8) + 'px';
        panel.style.right = Math.round(Math.max(12, window.innerWidth - rect.right)) + 'px';
    }

    async function open() {
        place();
        panel.hidden = false;
        renderPanel('正在读取最近的写入…');
        try {
            await refresh();
            place();
        } catch (error) {
            renderPanel(error.message);
        }
    }

    function close() {
        panel.hidden = true;
    }

    function confirmUndo(text) {
        const ask = window.StudioConfirm && window.StudioConfirm.ask;
        return ask ? ask(text) : Promise.resolve(window.confirm(text));
    }

    async function undoOne(path) {
        if (busy || !path) return;
        if (!(await confirmUndo(`撤销这个文件的最近一次改动？\n${path}`))) return;
        busy = true;
        renderPanel('正在撤销…');
        try {
            const data = await call('/api/packs/workspace/undo', {method: 'POST', body: JSON.stringify({path})});
            await refresh();
            renderPanel(`已撤销：${(data.undone || []).map(row => name(row.path)).join('、') || '1 处'}`);
        } catch (error) {
            renderPanel('撤销失败：' + error.message);
        } finally {
            busy = false;
        }
    }

    async function undoRun() {
        if (busy) return;
        if (!(await confirmUndo('回滚最近一次运行写过的全部文件？'))) return;
        busy = true;
        renderPanel('正在回滚…');
        try {
            const data = await call('/api/packs/workspace/undo', {method: 'POST', body: JSON.stringify({})});
            await refresh();
            const count = (data.undone || []).length;
            renderPanel(count ? `已回滚 ${count} 处文件改动` : ((data.skipped || [])[0]?.reason || '没有可撤销的改动'));
        } catch (error) {
            renderPanel('撤销失败：' + error.message);
        } finally {
            busy = false;
        }
    }

    button.addEventListener('click', event => {
        event.stopPropagation();
        if (panel.hidden) open(); else close();
    });
    document.addEventListener('click', event => {
        if (panel.hidden) return;
        if (event.target.closest && event.target.closest('dialog.studio-confirm-dialog')) return;  // 确认框里的点击不算点外面
        if (!panel.contains(event.target) && event.target !== button) close();
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !panel.hidden) close();
    });
    window.addEventListener('resize', () => { if (!panel.hidden) place(); }, {passive: true});

    document.body.append(panel);
    if (window.ChatShell && ChatShell.mount(button)) {
        // 首屏静默拿一次数量，之后只在打开、切回前台、对话结束后更新，不做轮询
        refresh().catch(() => {});
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') refresh().catch(() => {});
        });
        window.addEventListener('islechain-turn-finished', () => refresh().catch(() => {}));
    }
})();
