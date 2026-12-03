/* 通知中心：顶栏铃铛 + 右侧抽屉。由 AI 的 notify 工具和后台任务写入 /api/packs/notifications。 */
(() => {
    'use strict';
    const POLL_MS = 45000;
    const BELL_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8.6a6 6 0 1 0-12 0c0 5-2.2 6.4-2.2 6.4h16.4S18 13.6 18 8.6Z"/><path d="M10.3 19.4a2 2 0 0 0 3.4 0"/></svg>';
    let button = null, badge = null, drawer = null, listEl = null, open = false, timer = null, loading = false;

    const token = () => {
        try { return localStorage.getItem('xy_auth_token') || ''; } catch { return ''; }
    };
    const timeText = ms => {
        const diff = Date.now() - Number(ms || 0);
        if (!Number.isFinite(diff) || diff < 0) return '';
        if (diff < 60000) return '刚刚';
        if (diff < 3600000) return Math.floor(diff / 60000) + ' 分钟前';
        if (diff < 86400000) return Math.floor(diff / 3600000) + ' 小时前';
        return new Date(Number(ms)).toLocaleDateString('zh-CN');
    };

    async function api(path, options = {}) {
        const response = await fetch(path, {
            ...options,
            headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token(), ...(options.headers || {}) },
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败');
        return data;
    }

    function renderBadge(count) {
        if (!badge) return;
        badge.textContent = count > 9 ? '9+' : String(count || '');
        badge.hidden = !count;
        button?.classList.toggle('has-unread', Boolean(count));
    }

    function empty(text) {
        const box = document.createElement('p');
        box.className = 'notify-empty';
        box.textContent = text;
        return box;
    }

    function renderList(items) {
        if (!listEl) return;
        listEl.replaceChildren();
        if (!items.length) { listEl.append(empty('暂无通知')); return; }
        for (const item of items) {
            const row = document.createElement(item.link ? 'a' : 'section');
            row.className = 'notify-item' + (item.read ? '' : ' is-unread');
            if (item.link) { row.href = item.link; row.target = '_blank'; row.rel = 'noreferrer'; }
            const title = document.createElement('strong');
            title.textContent = item.title || '通知';
            const body = document.createElement('p');
            body.textContent = item.body || '';
            body.hidden = !item.body;
            const meta = document.createElement('small');
            meta.textContent = timeText(Number(item.created_at) * 1000);
            row.append(title, body, meta);
            listEl.append(row);
        }
    }

    async function refresh(showList = false) {
        if (loading || !token()) return;
        loading = true;
        try {
            const data = await api('/api/packs/notifications?limit=30');
            renderBadge(data.unread || 0);
            if (showList) renderList(data.items || []);
        } catch {
            if (showList && listEl) listEl.replaceChildren(empty('读取通知失败'));
        } finally {
            loading = false;
        }
    }

    async function openDrawer() {
        open = true;
        drawer.hidden = false;
        button?.setAttribute('aria-expanded', 'true');
        if (listEl) listEl.replaceChildren(empty('正在读取…'));
        await refresh(true);
        try {
            await api('/api/packs/notifications/read', { method: 'POST', body: '{}' });
            renderBadge(0);
            listEl?.querySelectorAll('.notify-item.is-unread').forEach(row => row.classList.remove('is-unread'));
        } catch {}
    }

    function closeDrawer() {
        open = false;
        if (drawer) drawer.hidden = true;
        button?.setAttribute('aria-expanded', 'false');
    }

    function build() {
        if (document.getElementById('notifyBtn') || !window.ChatShell) return;
        button = document.createElement('button');
        button.id = 'notifyBtn';
        button.type = 'button';
        button.className = 'tool-btn notify-bell';
        button.title = '通知';
        button.setAttribute('aria-label', '通知');
        button.setAttribute('aria-haspopup', 'dialog');
        button.setAttribute('aria-expanded', 'false');
        button.innerHTML = BELL_SVG + '<span class="notify-badge" hidden></span>';
        badge = button.querySelector('.notify-badge');
        button.onclick = () => (open ? closeDrawer() : openDrawer());
        if (!window.ChatShell.mount(button)) return;

        drawer = document.createElement('aside');
        drawer.className = 'notify-drawer';
        drawer.hidden = true;
        drawer.setAttribute('aria-label', '通知');
        drawer.innerHTML = '<header><strong>通知</strong><button type="button" class="notify-close" aria-label="关闭">×</button></header><div class="notify-list"></div>';
        drawer.querySelector('.notify-close').onclick = closeDrawer;
        document.body.append(drawer);
        listEl = drawer.querySelector('.notify-list');

        document.addEventListener('keydown', event => { if (event.key === 'Escape' && open) closeDrawer(); });
        document.addEventListener('click', event => {
            if (!open) return;
            if (drawer.contains(event.target) || button.contains(event.target)) return;
            closeDrawer();
        });
        refresh();
        timer = setInterval(() => { if (!open && document.visibilityState === 'visible') refresh(); }, POLL_MS);
        document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && !open) refresh(); });
        window.addEventListener('beforeunload', () => clearInterval(timer), { once: true });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build, { once: true });
    else build();
})();
