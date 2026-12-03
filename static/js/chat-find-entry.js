/* 对话生图页接入共用的 AI 对话模块：会话内查找（Ctrl+F / 顶栏放大镜）。
   时间线沿用 chat-outline 的轮次轨道，这里不重复挂刻度。 */
(() => {
    'use strict';
    if (window.__chatFindEntry) return;
    window.__chatFindEntry = true;

    const ROWS = '.chat-row';
    let nav = null;
    let thread = null;

    function textOf(row) {
        const parts = [...row.querySelectorAll('.chat-reply, .chat-user')]
            .map(node => node.innerText || node.textContent || '');
        return parts.join('\n').trim();
    }

    function addButton() {
        const topbar = document.getElementById('chatTopbar');
        if (!topbar || topbar.querySelector('[data-chat-find]')) return;
        const host = topbar.querySelector('.chat-history-control') || topbar;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'chat-top-btn chat-icon-btn';
        button.dataset.chatFind = 'toggle';
        button.title = '查找对话（Ctrl+F）';
        button.setAttribute('aria-label', '查找对话');
        button.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"'
            + ' stroke-linecap="round" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.4"/><path d="m15.6 15.6 4 4"/></svg>';
        button.addEventListener('click', () => { if (nav) nav.open(); });
        host.append(button);
    }

    function attach(target) {
        if (!target || target === thread) return;
        nav?.dispose();
        thread = target;
        nav = window.ChatNavigator ? window.ChatNavigator.mount({
            host: target,
            rows: ROWS,
            roleOf: row => (row.classList.contains('user') ? 'user' : 'assistant'),
            textOf,
            rail: false,
            sticky: true,
            // 子代理预览这类抽屉打开时，Ctrl+F 归抽屉里的查找条
            enabled: () => !document.querySelector('.csp-overlay:not([hidden]), .cpp-overlay:not([hidden])'),
        }) : null;
    }

    function boot() {
        addButton();
        const existing = document.getElementById('chatThread');
        if (existing) { attach(existing); return; }
        // chat-controller 在脚本执行后建 #chatThread，等它出现再挂
        let tries = 0;
        const timer = setInterval(() => {
            tries += 1;
            const target = document.getElementById('chatThread');
            if (target) { clearInterval(timer); addButton(); attach(target); }
            else if (tries > 200) clearInterval(timer);
        }, 50);
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, {once: true});
    else boot();
})();
