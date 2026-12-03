/* 对话里的网页卡片：把 /browse 读取的页面、以及角色浏览器工具的进度画成一张卡。
 * 数据来自流里的 browse 事件（browser_state / browser_snapshot / browser_shot），只在当轮可见。 */
(() => {
    'use strict';

    const hostOf = url => {
        try { return new URL(url).host; } catch (error) { return String(url || '').slice(0, 60); }
    };

    function escapeText(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function cardFor(row) {
        const host = row.querySelector('.chat-stack, .chat-bubble-wrap') || row;   // 挂进气泡列，别和头像抢一行
        let card = host.querySelector(':scope > .chat-browse-card');
        if (card) return card;
        card = document.createElement('div');
        card.className = 'chat-browse-card';
        card.dataset.state = 'reading';
        card.innerHTML = '<span class="chat-browse-dot" aria-hidden="true"></span>'
            + '<div class="chat-browse-main"><span class="chat-browse-host"></span>'
            + '<span class="chat-browse-title"></span></div>'
            + '<button type="button" class="chat-browse-toggle" hidden>看正文</button>'
            + '<div class="chat-browse-body" hidden><p class="chat-browse-text"></p>'
            + '<a class="chat-browse-link" target="_blank" rel="noreferrer noopener">打开原页面</a></div>'
            + '<img class="chat-browse-shot" alt="页面截图" hidden>';
        host.insertBefore(card, host.firstChild);
        card.querySelector('.chat-browse-toggle').addEventListener('click', () => {
            const body = card.querySelector('.chat-browse-body');
            const open = body.hidden;
            body.hidden = !open;
            card.querySelector('.chat-browse-toggle').textContent = open ? '收起' : '看正文';
        });
        return card;
    }

    function paint(row, event) {
        if (!row || !event) return;
        if (event.kind === 'desktop_state' && !event.action) return;   // 只是「开关已打开」的通知，不建卡
        const card = cardFor(row);
        const host = card.querySelector('.chat-browse-host');
        const title = card.querySelector('.chat-browse-title');

        if (event.kind === 'browser_state') {
            card.dataset.state = event.needs_user ? 'need' : 'reading';
            host.textContent = (event.needs_user ? '需要你接管 · ' : '正在使用浏览器 · ') + (event.title || hostOf(event.url));
            title.textContent = event.hint || '';
            return;
        }

        if (event.kind === 'browser_shot') {
            const img = card.querySelector('.chat-browse-shot');
            if (event.path) {
                img.src = '/api/packs/browser/file?path=' + encodeURIComponent(event.path);
                img.hidden = false;
            }
            return;
        }

        if (event.kind === 'desktop_shot') {
            card.dataset.state = 'ok';
            host.textContent = '本机桌面 · 已截屏';
            title.textContent = event.screen && event.screen.width
                ? '屏幕 ' + event.screen.width + '×' + event.screen.height
                : '';
            const img = card.querySelector('.chat-browse-shot');
            if (event.path) {
                img.src = '/api/packs/desktop/file?path=' + encodeURIComponent(event.path);
                img.hidden = false;
            }
            return;
        }

        if (event.kind === 'desktop_state') {
            card.dataset.state = 'ok';
            host.textContent = '本机桌面 · ' + String(event.action || '').replace(/^desktop_/, '');
            title.textContent = String(event.detail || '').slice(0, 160);
            return;
        }

        // browser_snapshot
        if (event.error) {
            card.dataset.state = 'error';
            host.textContent = '读取失败 · ' + (event.url ? hostOf(event.url) : '网页');
            title.textContent = event.error;
            card.querySelector('.chat-browse-toggle').hidden = true;
            return;
        }
        card.dataset.state = 'ok';
        host.textContent = '已读取 · ' + hostOf(event.url);
        title.textContent = event.truncated ? '正文较长，已截断' : '';
        const text = card.querySelector('.chat-browse-text');
        const link = card.querySelector('.chat-browse-link');
        const toggle = card.querySelector('.chat-browse-toggle');
        const body = card.querySelector('.chat-browse-body');
        text.textContent = String(event.text || '').slice(0, 2000);
        if (event.url) link.href = event.url;
        if (!text.textContent.trim()) { toggle.hidden = true; body.hidden = true; }
        else toggle.hidden = false;
    }

    window.ChatBrowseCard = {paint};
})();
