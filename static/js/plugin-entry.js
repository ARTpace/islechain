/* 顶栏「插件」入口：打开插件市场页。宿主可能晚于脚本出现（画布页要等工程载入），所以带重试。 */
(() => {
    'use strict';
    const ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"'
        + ' stroke-linejoin="round" aria-hidden="true"><path d="M9.5 4.2a2.3 2.3 0 0 1 4.6 0V6h2.4a1.4 1.4 0 0 1 1.4 1.4v2.4h1.6a2.3 2.3 0 0 1 0 4.6h-1.6v2.4a1.4 1.4 0 0 1-1.4 1.4h-2.6v-1.4a2.3 2.3 0 0 0-4.6 0v1.4H6.2A1.4 1.4 0 0 1 4.8 16.8v-2.6H6a2.3 2.3 0 0 0 0-4.6H4.8V7.4A1.4 1.4 0 0 1 6.2 6h3.3z"/></svg>';
    let timer = null;

    function build() {
        if (document.getElementById('pluginBtn')) return true;
        const button = document.createElement('button');
        button.id = 'pluginBtn';
        button.type = 'button';
        button.className = 'tool-btn plugin-btn';
        button.title = '插件市场';
        button.setAttribute('aria-label', '插件市场');
        button.innerHTML = ICON;
        button.onclick = () => {
            // 对话页就地开面板，画布页仍开独立市场页
            if (window.ChatPluginPanel) window.ChatPluginPanel.open();
            else window.open('/static/app/plugin-market.html', '_blank', 'noopener');
        };
        if (window.ChatShell && window.ChatShell.mount(button)) return true;
        // 对话生图页：挂在对话顶栏
        const topbar = document.querySelector('#chatTopbar .chat-history-control') || document.getElementById('chatTopbar');
        if (!topbar) return false;
        button.className = 'chat-top-btn chat-icon-btn';
        topbar.append(button);
        return true;
    }

    function start() {
        if (build() || timer) return;
        let left = 40; // 约 20 秒
        timer = setInterval(() => {
            if (build() || --left <= 0) {
                clearInterval(timer);
                timer = null;
            }
        }, 500);
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once: true});
    else start();
})();
