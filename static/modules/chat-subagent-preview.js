/* 子代理会话预览：小队成员（子代理）单步的完整会话抽屉。
   列表接口只给截断文本，这里按需拉 /api/party/run/{run}/step/{step} 取全文；
   运行中的步骤自动轮询，终态停下。查找条复用 ChatNavigator。 */
(() => {
    'use strict';

    const STATUS = {
        pending: '排队中', queued: '排队中', running: '执行中', done: '已完成',
        failed: '失败', skipped: '已跳过', cancelled: '已取消', blocked: '被阻塞',
        partial: '部分完成', waiting: '等待确认', planning: '分工中', review_failed: '未通过验收',
    };
    const ACTIVE = new Set(['pending', 'queued', 'running', 'planning', 'waiting']);
    const POLL_MS = 2500;

    let root = null, panel = null, body = null, head = null, foot = null;
    let nav = null, timer = 0, current = null, lastFocus = null, disposed = false;

    function esc(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, ch => (
            { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
        ));
    }

    function statusText(status) {
        return STATUS[status] || status || '未知';
    }

    function ensure() {
        if (root) return root;
        root = document.createElement('div');
        root.className = 'csp-overlay';
        root.hidden = true;
        root.innerHTML = '<div class="csp-backdrop" data-csp="backdrop"></div>'
            + '<aside class="csp-panel" role="dialog" aria-modal="true" aria-label="子代理会话预览">'
            // 用 div 而不是 header/footer：聊天布局给 body.chat-layout 下的 header 设了 order:3，会把头挤到底部
            + '<div class="csp-head"><div class="csp-title"><span class="csp-avatar" data-csp="avatar"></span>'
            + '<span class="csp-name" data-csp="name"></span><span class="csp-badge" data-csp="badge"></span></div>'
            + '<div class="csp-ops"><button type="button" class="csp-btn" data-csp="copy" title="复制全文">复制</button>'
            + '<button type="button" class="csp-btn" data-csp="find" title="在预览里查找（Ctrl+F）">查找</button>'
            + '<button type="button" class="csp-btn" data-csp="close" title="关闭（Esc）">×</button></div></div>'
            + '<div class="csp-body" data-csp="body"></div>'
            + '<div class="csp-foot" data-csp="foot"></div></aside>';
        document.body.append(root);
        panel = root.querySelector('.csp-panel');
        body = root.querySelector('[data-csp="body"]');
        head = root.querySelector('.csp-head');
        foot = root.querySelector('[data-csp="foot"]');

        root.addEventListener('click', event => {
            const target = event.target.closest('[data-csp]');
            if (!target) return;
            const action = target.dataset.csp;
            if (action === 'backdrop' || action === 'close') close();
            else if (action === 'copy') copyAll();
            else if (action === 'find') { if (nav) nav.open(); }
        });
        document.addEventListener('keydown', onKeydown, true);
        document.addEventListener('keydown', onFindKey, true);
        return root;
    }

    function onFindKey(event) {
        if (!root || root.hidden || !nav) return;
        if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
        if (String(event.key).toLowerCase() !== 'f') return;
        event.preventDefault();
        event.stopPropagation();
        nav.open();
    }

    function onKeydown(event) {
        if (!root || root.hidden) return;
        if (event.key !== 'Escape') return;
        // 查找条开着时，Esc 先收查找条，别把整个抽屉关掉
        if (nav && nav.isOpen()) return;
        event.preventDefault();
        event.stopPropagation();
        close();
    }

    function copyAll() {
        const text = current && current._text;
        if (!text) return;
        navigator.clipboard?.writeText(text).then(() => {
            const button = root?.querySelector('[data-csp="copy"]');
            if (!button) return;
            button.textContent = '已复制';
            setTimeout(() => { button.textContent = '复制'; }, 1200);
        }).catch(() => {});
    }

    function block(label, text, extra) {
        if (!text) return '';
        return '<section class="csp-block"' + (extra || '') + '><h4>' + esc(label) + '</h4>'
            + '<div class="csp-text">' + esc(text) + '</div></section>';
    }

    function render(data) {
        current = data;
        const step = data.step || {};
        const status = step.status || data.run_status || '';
        root.querySelector('[data-csp="avatar"]').textContent = (step.ownerName || step.owner || '?').slice(0, 1);
        root.querySelector('[data-csp="name"]').textContent = step.ownerName || step.owner || '子代理';
        const badge = root.querySelector('[data-csp="badge"]');
        badge.textContent = statusText(status);
        badge.className = 'csp-badge is-' + (ACTIVE.has(status) ? 'active' : status || 'unknown');
        head.title = [data.party_name, step.title].filter(Boolean).join(' · ');

        const parts = [];
        parts.push('<section class="csp-block csp-meta"><h4>这一步</h4>'
            + '<div class="csp-kv"><span>任务</span><b>' + esc(step.title || '未命名步骤') + '</b></div>'
            + '<div class="csp-kv"><span>模型</span><b>' + esc(step.model || '跟随对话模型') + '</b></div>'
            + '<div class="csp-kv"><span>状态</span><b>' + esc(statusText(status)) + '</b></div>'
            + (data.task ? '<div class="csp-kv"><span>总任务</span><b>' + esc(data.task.slice(0, 400)) + '</b></div>' : '')
            + '</section>');
        parts.push(block('分工简报', step.brief));
        parts.push(block('产出', step.result));
        parts.push(block('错误', step.error, ' data-tone="danger"'));
        if (step.approval && step.approval.state) {
            parts.push(block('授权', '状态：' + (step.approval.state || '') + (step.approval.tool ? ' · 工具：' + step.approval.tool : '')));
        }
        const artifacts = step.artifacts || [];
        if (artifacts.length) {
            parts.push('<section class="csp-block csp-artifacts"><h4>产物</h4>' + artifacts.map(item => {
                const label = item.name || item.title || String(item.path || item.url || '产物');
                const href = item.url || item.path || '';
                return href
                    ? '<a href="' + esc(href) + '" target="_blank" rel="noopener">' + esc(label) + '</a>'
                    : '<span>' + esc(label) + '</span>';
            }).join('') + '</section>');
        }
        body.innerHTML = parts.join('');
        body.scrollTop = 0;

        foot.textContent = (ACTIVE.has(status) ? '跟随运行中，每 ' + (POLL_MS / 1000) + ' 秒刷新' : '已结束')
            + (data.summary ? ' · ' + data.summary.slice(0, 120) : '');

        current._text = [step.order || '', step.title || '', step.brief || '', step.result || '', step.error || '']
            .filter(Boolean).join('\n\n');
        if (nav) nav.refresh();
    }

    function schedule(status) {
        clearTimeout(timer);
        if (!ACTIVE.has(status)) return;
        timer = setTimeout(() => { load(true); }, POLL_MS);
    }

    async function fetchStep(runId, stepId) {
        const response = await fetch('/api/party/run/' + encodeURIComponent(runId)
            + '/step/' + encodeURIComponent(stepId), { headers: { 'X-Art-Runtime': '1' } });
        if (!response.ok) {
            const detail = await response.json().catch(() => ({}));
            throw new Error(detail.detail || ('预览加载失败（' + response.status + '）'));
        }
        return response.json();
    }

    async function load(polling) {
        if (!current) return;
        const { runId, stepId } = current;
        try {
            const data = await fetchStep(runId, stepId);
            if (!current || current.runId !== runId || current.stepId !== stepId) return;
            render(Object.assign({ runId, stepId }, data));
            schedule(data.step?.status || data.run_status);
        } catch (error) {
            if (polling) { schedule('running'); return; }
            if (!body) return;
            body.innerHTML = '<section class="csp-block" data-tone="danger"><h4>打不开这一步</h4>'
                + '<div class="csp-text">' + esc(error.message || '预览加载失败') + '</div></section>';
            if (foot) foot.textContent = '可以关掉重开试试';
        }
    }

    function open(options) {
        const opts = options || {};
        if (!opts.runId || !opts.stepId) return false;
        if (disposed) return false;
        ensure();
        lastFocus = document.activeElement;
        current = { runId: String(opts.runId), stepId: String(opts.stepId) };
        root.hidden = false;
        foot.textContent = '加载中…';
        if (opts.data) render(Object.assign({ runId: current.runId, stepId: current.stepId }, opts.data));
        else {
            body.innerHTML = '<section class="csp-block"><div class="csp-text">正在读取这一位的会话…</div></section>';
            load(false);
        }
        if (!nav && window.ChatNavigator) {
            nav = window.ChatNavigator.mount({
                host: body, rows: '.csp-block',
                roleOf: () => 'assistant',
                textOf: el => (el.innerText || el.textContent || ''),
                rail: false, sticky: true,
            });
        }
        panel.focus?.();
        return true;
    }

    function close() {
        clearTimeout(timer);
        if (root) root.hidden = true;
        current = null;
        if (nav) nav.close();
        if (lastFocus && lastFocus.focus) { try { lastFocus.focus(); } catch { /* 焦点元素可能已卸载 */ } }
        lastFocus = null;
    }

    window.ChatSubagentPreview = {
        open, close,
        isOpen: () => Boolean(root && !root.hidden),
        _statusText: statusText,
        dispose() {
            disposed = true;
            clearTimeout(timer);
            document.removeEventListener('keydown', onKeydown, true);
            document.removeEventListener('keydown', onFindKey, true);
            if (nav) { nav.dispose(); nav = null; }
            if (root) root.remove();
            root = null;
        },
    };
})();
