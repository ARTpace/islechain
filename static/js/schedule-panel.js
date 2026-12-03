/* 计划任务面板：顶栏「计划」按钮 + 右侧抽屉。数据来自 /api/packs/schedules。 */
(() => {
    'use strict';
    const POLL_MS = 60000;
    const CLOCK_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12.4" r="8.2"/><path d="M12 7.6v5l3.2 2"/></svg>';
    let button = null, badge = null, drawer = null, body = null, open = false, timer = null, items = [], loading = false;

    const token = () => {
        try { return localStorage.getItem('xy_auth_token') || ''; } catch { return ''; }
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

    function when(seconds) {
        if (!seconds) return '未安排';
        const date = new Date(Number(seconds) * 1000);
        if (Number.isNaN(date.getTime())) return '未安排';
        const now = new Date();
        const pad = value => String(value).padStart(2, '0');
        const sameDay = date.toDateString() === now.toDateString();
        const clock = pad(date.getHours()) + ':' + pad(date.getMinutes());
        return sameDay ? '今天 ' + clock : (date.getMonth() + 1) + '-' + pad(date.getDate()) + ' ' + clock;
    }

    function cronText(cron) {
        const parts = String(cron || '').split(/\s+/);
        if (parts.length !== 5) return cron || '';
        const [minute, hour, day, month, week] = parts;
        if (minute === '0' && hour === '*') return '每小时整点';
        if (hour !== '*' && minute !== '*' && /^\d+$/.test(minute) && /^\d+$/.test(hour)) {
            const clock = String(hour).padStart(2, '0') + ':' + String(minute).padStart(2, '0');
            if (day === '*' && month === '*' && week === '*') return '每天 ' + clock;
            if (week !== '*' && day === '*' && month === '*') return '每周 ' + week + ' 的 ' + clock;
            if (day !== '*' && month === '*' && week === '*') return '每月 ' + day + ' 日 ' + clock;
            return '定于 ' + clock;
        }
        if (minute.startsWith('*/')) return '每 ' + minute.slice(2) + ' 分钟';
        return cron;
    }

    function dotClass(item) {
        if (item.status === 'error') return 'is-error';
        if (!item.enabled) return 'is-paused';
        if (item.status === 'done') return 'is-ok';
        return 'is-idle';
    }

    function render() {
        if (!body) return;
        body.replaceChildren();
        if (loading) {
            body.append(Object.assign(document.createElement('p'), { className: 'sched-empty', textContent: '正在读取…' }));
            return;
        }
        if (!items.length) {
            const hint = document.createElement('p');
            hint.className = 'sched-empty';
            hint.textContent = '还没有计划任务。在对话里说「每天早上 9 点把昨天的改动汇总给我」就会建一条。';
            body.append(hint);
            return;
        }
        const groups = new Map();
        items.forEach((item) => {
            const name = item.persona_name || '未绑定角色';
            if (!groups.has(name)) groups.set(name, []);
            groups.get(name).push(item);
        });
        groups.forEach((list, name) => {
            const head = document.createElement('div');
            head.className = 'sched-group';
            head.textContent = name;
            body.append(head);
            list.forEach(item => body.append(card(item)));
        });
    }

    function card(item) {
        const box = document.createElement('article');
        box.className = 'sched-card' + (item.enabled ? '' : ' is-off');
        const title = document.createElement('div');
        title.className = 'sched-title';
        const dot = document.createElement('i');
        dot.className = 'sched-dot ' + dotClass(item);
        const text = document.createElement('span');
        text.textContent = item.title || String(item.task || '').split('\n')[0] || '定时任务';
        title.append(dot, text);
        if (item.paused_reason) {
            const warn = document.createElement('small');
            warn.className = 'sched-warn';
            warn.textContent = item.paused_reason;
            title.append(warn);
        }
        const meta = document.createElement('div');
        meta.className = 'sched-meta';
        const parts = [cronText(item.cron) || ('每 ' + (item.interval_minutes || 0) + ' 分钟'), '下次 ' + when(item.next_run)];
        if (item.last_run) parts.push(({ done: '成功', error: '失败', running: '执行中' }[item.status] || '待执行'));
        meta.textContent = parts.join(' · ');
        box.append(title, meta);

        if (item.result) {
            const detail = document.createElement('details');
            detail.className = 'sched-result';
            const summary = document.createElement('summary');
            summary.textContent = '最近结果';
            const pre = document.createElement('pre');
            pre.textContent = String(item.result).slice(0, 1200);
            detail.append(summary, pre);
            box.append(detail);
        }

        const actions = document.createElement('div');
        actions.className = 'sched-actions';
        const toggle = mkButton(item.enabled ? '暂停' : '恢复', async () => {
            toggle.disabled = true;
            try {
                await api('/api/packs/schedules/' + item.key, { method: 'PATCH', body: JSON.stringify({ enabled: !item.enabled }) });
                await refresh(true);
            } catch (error) { flash(error.message); toggle.disabled = false; }
        });
        const runNow = mkButton('立即执行', async () => {
            runNow.disabled = true;
            runNow.textContent = '执行中…';
            try {
                await api('/api/packs/schedules/' + item.key + '/run', { method: 'POST', body: '{}' });
                await refresh(true);
            } catch (error) { flash(error.message); }
            finally { runNow.disabled = false; runNow.textContent = '立即执行'; }
        });
        const remove = mkButton('删除', async () => {
            if (!confirm('删除计划任务「' + (item.title || '定时任务') + '」？')) return;
            remove.disabled = true;
            try {
                await api('/api/packs/schedules/' + item.key, { method: 'DELETE' });
                await refresh(true);
            } catch (error) { flash(error.message); remove.disabled = false; }
        });
        actions.append(toggle, runNow, remove);
        box.append(actions);
        return box;
    }

    function mkButton(label, onclick) {
        const node = document.createElement('button');
        node.type = 'button';
        node.textContent = label;
        node.onclick = onclick;
        return node;
    }

    function flash(message) {
        if (!drawer) return;
        let tip = drawer.querySelector('.sched-tip');
        if (!tip) {
            tip = document.createElement('p');
            tip.className = 'sched-tip';
            drawer.append(tip);
        }
        tip.textContent = String(message || '操作失败').slice(0, 160);
        setTimeout(() => tip?.remove(), 4000);
    }

    function renderBadge(count) {
        if (!badge) return;
        badge.textContent = count > 9 ? '9+' : String(count || '');
        badge.hidden = !count;
        button?.classList.toggle('has-plan', Boolean(count));
    }

    async function refresh(withItems) {
        try {
            const data = await api('/api/packs/schedules');
            items = data.items || [];
            renderBadge(data.enabled || 0);
            if (withItems || open) render();
        } catch (error) {
            if (withItems && open) flash(error.message);
        }
    }

    async function openDrawer() {
        if (!drawer) return;
        open = true;
        drawer.hidden = false;
        button?.setAttribute('aria-expanded', 'true');
        loading = true;
        render();
        loading = false;
        await refresh(true);
    }

    function closeDrawer() {
        open = false;
        if (drawer) drawer.hidden = true;
        button?.setAttribute('aria-expanded', 'false');
    }

    function build() {
        if (document.getElementById('scheduleBtn') || !window.ChatShell) return;

        button = document.createElement('button');
        button.id = 'scheduleBtn';
        button.type = 'button';
        button.className = 'tool-btn schedule-btn';
        button.title = '计划任务';
        button.setAttribute('aria-label', '计划任务');
        button.setAttribute('aria-haspopup', 'dialog');
        button.setAttribute('aria-expanded', 'false');
        button.innerHTML = CLOCK_SVG + '<span class="sched-badge" hidden></span>';
        badge = button.querySelector('.sched-badge');
        button.onclick = () => (open ? closeDrawer() : openDrawer());
        if (!window.ChatShell.mount(button)) return;

        drawer = document.createElement('aside');
        drawer.className = 'sched-drawer';
        drawer.hidden = true;
        drawer.setAttribute('aria-label', '计划任务');
        drawer.innerHTML = '<header><strong>计划任务</strong><button type="button" class="sched-close" aria-label="关闭">×</button></header><div class="sched-body"></div>';
        drawer.querySelector('.sched-close').onclick = closeDrawer;
        document.body.append(drawer);
        body = drawer.querySelector('.sched-body');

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
