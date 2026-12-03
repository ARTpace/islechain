/* 顶栏「更多」收纳（2026-12-03）
   顶栏原来平铺 15 个图标（通知/计划任务/用量/通道/配对/上下文/撤销/插件市场…），窄屏挤成一排、还压到「更多」之外。
   这里把次要入口收进一个弹层：外面只留 生成图 + 更多；按钮元素本身搬进弹层，事件与计数角标全部保留。 */
(() => {
    'use strict';

    const MOVE_IDS = [
        'notifyBtn', 'scheduleBtn', 'usageBtn', 'channelsBtn', 'pairBtn',
        'chatContextBtn', 'chatUndoBtn', 'pluginBtn'
    ];
    const LABELS = {
        notifyBtn: '通知',
        scheduleBtn: '计划任务',
        usageBtn: '用量账本',
        channelsBtn: '通道会话',
        pairBtn: '手机配对',
        chatContextBtn: '上下文',
        chatUndoBtn: '撤销 AI 的文件改动',
        pluginBtn: '插件市场'
    };
    let btn = null;
    let panel = null;
    let open = false;

    function topbar() {
        return document.getElementById('chatTopbar');
    }

    function ensureButton() {
        const bar = topbar();
        if (!bar) return null;
        if (btn && document.body.contains(btn)) return btn;
        btn = document.getElementById('chatTopbarMoreBtn');
        if (!btn) {
            btn = document.createElement('button');
            btn.type = 'button';
            btn.id = 'chatTopbarMoreBtn';
            btn.className = 'chat-top-btn chat-icon-btn';
            btn.title = '更多';
            btn.setAttribute('aria-label', '更多功能');
            btn.setAttribute('aria-haspopup', 'menu');
            btn.setAttribute('aria-expanded', 'false');
            btn.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
                + '<circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg>';
            btn.addEventListener('click', event => {
                event.stopPropagation();
                toggle();
            });
        }
        bar.appendChild(btn);
        return btn;
    }

    function ensurePanel() {
        if (panel && document.body.contains(panel)) return panel;
        panel = document.createElement('div');
        panel.id = 'chatTopbarMorePanel';
        panel.className = 'ctm-panel';
        panel.setAttribute('role', 'menu');
        panel.hidden = true;
        panel.addEventListener('click', event => event.stopPropagation());
        // 挂在顶栏里而不是 body：既有的 #chatTopbar #xxxBtn 选择器、样式与焦点顺序都还能命中
        (topbar() || document.body).appendChild(panel);
        return panel;
    }

    /** 把一个顶栏按钮塞进弹层：外层行负责整行可点与文字标签 */
    function absorb(id) {
        const node = document.getElementById(id);
        if (!node || node.dataset.ctmMoved === '1') return false;
        const host = ensurePanel();
        const row = document.createElement('div');
        row.className = 'ctm-row';
        row.dataset.ctmFor = id;
        row.setAttribute('role', 'menuitem');
        const label = document.createElement('span');
        label.className = 'ctm-label';
        const text = LABELS[id] || node.title || id;
        label.textContent = text;
        node.classList.add('ctm-icon');
        if (/^\d+$/.test((node.innerText || '').trim())) node.classList.add('ctm-text-hidden');
        node.removeAttribute('aria-haspopup');
        row.append(node, label);
        row.addEventListener('click', event => {
            // 图标按钮自己有点击处理器：让它自己来，点行内空白/文字才代为触发
            if (event.target.closest('button')) return;
            close();
            node.click();
        });
        host.appendChild(row);
        node.dataset.ctmMoved = '1';
        syncCounts();
        return true;
    }

    /** 撤销/上下文这类按钮带数字，收进弹层后把数字搬到行尾，别只在图标上露一个角标 */
    function syncCounts() {
        if (!panel) return;
        panel.querySelectorAll('.ctm-row').forEach(row => {
            const node = row.querySelector('button');
            let badge = row.querySelector('.ctm-count');
            const text = (node && node.innerText || '').trim();
            const count = /^\d+$/.test(text) ? text : '';
            if (!count || count === '0') {
                if (badge) badge.remove();
                return;
            }
            if (!badge) {
                badge = document.createElement('span');
                badge.className = 'ctm-count';
                row.appendChild(badge);
            }
            badge.textContent = count;
        });
    }

    function place() {
        if (!btn || !panel) return;
        const rect = btn.getBoundingClientRect();
        panel.style.top = Math.round(rect.bottom + 8) + 'px';
        panel.style.right = Math.round(Math.max(12, window.innerWidth - rect.right)) + 'px';
    }

    function toggle() {
        if (open) close();
        else show();
    }

    function show() {
        if (!panel) return;
        place();
        panel.hidden = false;
        open = true;
        if (btn) btn.setAttribute('aria-expanded', 'true');
    }

    function close() {
        if (!panel) return;
        panel.hidden = true;
        open = false;
        if (btn) btn.setAttribute('aria-expanded', 'false');
    }

    function sweep() {
        if (!topbar()) return;
        ensureButton();
        ensurePanel();
        MOVE_IDS.forEach(absorb);
        syncCounts();
    }

    function start() {
        sweep();
        // 入口脚本都是 defer 后挂的，按钮出现时间不一：观察顶栏变化，出现一个收一个
        const bar = topbar();
        if (bar) {
            new MutationObserver(() => sweep()).observe(bar, { childList: true, subtree: false });
        }
        // 计数角标是脚本异步写的，低频对齐一次
        setInterval(syncCounts, 2500);
        document.addEventListener('click', close);
        document.addEventListener('keydown', event => { if (event.key === 'Escape') close(); });
        window.addEventListener('resize', () => { if (open) place(); });
    }

    window.ChatTopbarMore = { refresh: sweep, close };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
})();
