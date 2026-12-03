/* 顶栏「用量」入口：打开 Agent 用量账本页。宿主可能晚于脚本出现（画布页要等工程载入），所以带重试。 */
(() => {
    'use strict';
    const ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19.6h16"/><rect x="5.4" y="11" width="3.4" height="6.6" rx="1"/><rect x="10.3" y="7" width="3.4" height="10.6" rx="1"/><rect x="15.2" y="3.8" width="3.4" height="13.8" rx="1"/></svg>';
    let timer = null;

    function build() {
        if (document.getElementById('usageBtn')) return true;
        const button = document.createElement('button');
        button.id = 'usageBtn';
        button.type = 'button';
        button.className = 'tool-btn usage-btn';
        button.title = '用量账本';
        button.setAttribute('aria-label', '用量账本');
        button.innerHTML = ICON;
        button.onclick = () => window.open('/static/app/usage-ledger.html', '_blank', 'noopener');
        if (window.ChatShell && window.ChatShell.mount(button)) return true;
        // 对话生图页：挂在对话顶栏，和查找、生成图同一排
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
