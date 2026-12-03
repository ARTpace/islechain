/* 顶栏「通道」入口：打开多通道会话页。和用量入口同款重试挂载。 */
(() => {
    'use strict';
    const ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h9A2.5 2.5 0 0 1 18 6.5v6A2.5 2.5 0 0 1 15.5 15H9l-4 4v-4.2A2.5 2.5 0 0 1 4 12.5z"/><path d="M20 9.5v6A2.5 2.5 0 0 1 17.5 18H16"/></svg>';
    let timer = null;

    function build() {
        if (document.getElementById('channelsBtn')) return true;
        const button = document.createElement('button');
        button.id = 'channelsBtn';
        button.type = 'button';
        button.className = 'tool-btn channels-btn';
        button.title = '通道会话（Telegram 等外部渠道）';
        button.setAttribute('aria-label', '通道会话');
        button.innerHTML = ICON;
        button.onclick = () => window.open('/static/app/channels.html', '_blank', 'noopener');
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
