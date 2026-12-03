/* 顶栏「手机配对」入口：出配对码、管设备。和用量入口同款重试挂载。 */
(() => {
    'use strict';
    const ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M10.8 18.6h2.4"/></svg>';
    let timer = null;

    function build() {
        if (document.getElementById('pairBtn')) return true;
        const button = document.createElement('button');
        button.id = 'pairBtn';
        button.type = 'button';
        button.className = 'tool-btn pair-btn';
        button.title = '手机配对（用配对码在手机上继续对话）';
        button.setAttribute('aria-label', '手机配对');
        button.innerHTML = ICON;
        button.onclick = () => window.open('/static/app/pair.html', '_blank', 'noopener');
        if (window.ChatShell && window.ChatShell.mount(button)) return true;
        const topbar = document.querySelector('#chatTopbar .chat-history-control') || document.getElementById('chatTopbar');
        if (!topbar) return false;
        button.className = 'chat-top-btn chat-icon-btn';
        topbar.append(button);
        return true;
    }

    function start() {
        if (build() || timer) return;
        let left = 40;
        timer = setInterval(() => {
            if (build() || --left <= 0) {
                clearInterval(timer);
                timer = null;
            }
        }, 500);
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
})();
