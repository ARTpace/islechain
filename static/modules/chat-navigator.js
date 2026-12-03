/* AI 对话模块共用：会话内查找条 + 时间线刻度轨道。
   画布面板与对话生图页挂同一个模块，差异只靠 options 适配：
   rows / roleOf / textOf / rail / sticky。 */
(() => {
    'use strict';
    const norm = value => String(value == null ? '' : value).toLowerCase();
    const NO_MARK = 'mark, script, style, textarea, input, button, .ca-find, .ca-rail, .canvas-agent-meta,'
        + ' .chat-time, .chat-user-actions, .chat-asst-foot, .chat-prompt, .chat-inner, .chat-think';

    /* 纯函数：按消息统计命中次数，供查找条与测试共用。 */
    function scan(messages, query) {
        const needle = norm(query).trim();
        const items = [];
        if (!needle) return {total: 0, items};
        (Array.isArray(messages) ? messages : []).forEach((message, index) => {
            if (!message || !['user', 'assistant'].includes(message.role)) return;
            const text = typeof message.text === 'string' ? message.text : '';
            if (!text) return;
            const hay = norm(text);
            let at = hay.indexOf(needle), count = 0;
            while (at >= 0 && count < 999) { count += 1; at = hay.indexOf(needle, at + needle.length); }
            if (!count) return;
            items.push({
                id: String(message.id || index),
                role: message.role,
                count,
                snippet: text.replace(/\s+/g, ' ').trim().slice(0, 80),
            });
        });
        return {total: items.reduce((sum, item) => sum + item.count, 0), items};
    }

    function mount(options) {
        const opts = options || {};
        const panel = opts.panel || null;
        const host = opts.host;
        if (!host || typeof document === 'undefined') return null;
        if (!panel && opts.rail) return null;

        const rowSelector = opts.rows || '.canvas-agent-message[data-message-id]';
        const roleOf = opts.roleOf || (el => (el.classList.contains('is-user') ? 'user' : 'assistant'));
        const textOf = opts.textOf || (el => (el.innerText || el.textContent || ''));
        const withRail = opts.rail !== false;
        const sticky = Boolean(opts.sticky);
        // 上层抽屉/弹窗打开时让出 Ctrl+F，由它自己的查找条接管
        const enabled = typeof opts.enabled === 'function' ? opts.enabled : () => true;

        let marks = [], index = -1, query = '', frame = 0, disposed = false, tipTimer = 0, observer = null;
        const cleanups = [];

        const bar = document.createElement('div');
        bar.className = 'ca-find';
        bar.hidden = true;
        bar.innerHTML = '<input class="ca-find-input" type="search" placeholder="在本对话里查找" maxlength="200" aria-label="在本对话里查找" autocomplete="off">'
            + '<span class="ca-find-count" aria-live="polite">0/0</span>'
            + '<button type="button" class="ca-find-btn" data-find="prev" title="上一处（Shift+Enter）" aria-label="上一处">↑</button>'
            + '<button type="button" class="ca-find-btn" data-find="next" title="下一处（Enter）" aria-label="下一处">↓</button>'
            + '<button type="button" class="ca-find-btn" data-find="close" title="关闭（Esc）" aria-label="关闭查找">×</button>';
        const input = bar.querySelector('.ca-find-input');
        const counter = bar.querySelector('.ca-find-count');

        let anchor = null;
        if (sticky) {
            anchor = document.createElement('div');
            anchor.className = 'ca-find-anchor';
            anchor.dataset.chatFind = 'anchor';
            anchor.append(bar);
            host.prepend(anchor);
        } else {
            panel.append(bar);
        }

        const rail = document.createElement('nav');
        rail.className = 'ca-rail';
        rail.hidden = true;
        rail.setAttribute('aria-label', '对话时间线');
        const tip = document.createElement('div');
        tip.className = 'ca-rail-tip';
        tip.hidden = true;
        if (withRail) panel.append(rail, tip);

        function attach() {
            if (!sticky) return;
            if (!host.isConnected) return;
            if (!anchor.isConnected) host.prepend(anchor);
        }

        function place() {
            if (sticky || !panel) return;
            if (panel.hidden || !panel.isConnected) return;
            const panelBox = panel.getBoundingClientRect();
            const hostBox = host.getBoundingClientRect();
            if (!panelBox.height || !hostBox.height) return;
            const top = hostBox.top - panelBox.top;
            const left = hostBox.left - panelBox.left;
            const width = hostBox.width;
            bar.style.top = Math.max(2, top + 6) + 'px';
            bar.style.left = left + 8 + 'px';
            bar.style.width = Math.max(160, width - 16) + 'px';
            if (!withRail) return;
            rail.style.top = Math.max(2, top + 8) + 'px';
            rail.style.left = left + width - 17 + 'px';
            rail.style.height = Math.max(0, hostBox.height - 16) + 'px';
        }

        function clearMarks() {
            host.querySelectorAll('mark.ca-hit').forEach(mark => {
                const parent = mark.parentNode;
                if (!parent) return;
                parent.replaceChild(document.createTextNode(mark.textContent || ''), mark);
                parent.normalize();
            });
            marks = [];
            index = -1;
        }

        function markText(root, needle) {
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
                acceptNode(node) {
                    if (!node.nodeValue || !norm(node.nodeValue).includes(needle)) return NodeFilter.FILTER_REJECT;
                    const parent = node.parentElement;
                    if (!parent || parent.closest(NO_MARK)) return NodeFilter.FILTER_REJECT;
                    return NodeFilter.FILTER_ACCEPT;
                },
            });
            const nodes = [];
            while (walker.nextNode()) nodes.push(walker.currentNode);
            const found = [];
            nodes.forEach(node => {
                const text = node.nodeValue;
                const hay = norm(text);
                let at = hay.indexOf(needle);
                if (at < 0) return;
                let cursor = 0;
                const frag = document.createDocumentFragment();
                while (at >= 0) {
                    if (at > cursor) frag.append(document.createTextNode(text.slice(cursor, at)));
                    const mark = document.createElement('mark');
                    mark.className = 'ca-hit';
                    mark.textContent = text.slice(at, at + needle.length);
                    frag.append(mark);
                    found.push(mark);
                    cursor = at + needle.length;
                    at = hay.indexOf(needle, cursor);
                }
                if (cursor < text.length) frag.append(document.createTextNode(text.slice(cursor)));
                node.parentNode.replaceChild(frag, node);
            });
            return found;
        }

        function collectRows() {
            const list = Array.from(host.querySelectorAll(rowSelector));
            return list.map((el, position) => {
                let id = el.dataset.messageId || el.dataset.navId;
                if (!id) {
                    id = 'nav-' + (position + 1);
                    el.dataset.navId = id;
                }
                return {el, id, role: roleOf(el) === 'user' ? 'user' : 'assistant', text: String(textOf(el) || '')};
            });
        }

        function scrollToMark(mark) {
            if (!mark) return;
            const hostBox = host.getBoundingClientRect();
            const box = mark.getBoundingClientRect();
            const delta = box.top - hostBox.top - hostBox.height / 2 + box.height / 2;
            if (Math.abs(delta) > 8) host.scrollTop += delta;
        }

        function updateCount() {
            counter.textContent = (marks.length && index >= 0 ? index + 1 : 0) + '/' + marks.length;
            bar.classList.toggle('is-miss', Boolean(norm(query).trim()) && !marks.length);
        }

        function setCurrent() {
            marks.forEach(mark => mark.classList.remove('is-current'));
            if (!marks.length || index < 0) { updateCount(); return; }
            const mark = marks[index];
            mark.classList.add('is-current');
            scrollToMark(mark);
            updateCount();
        }

        function runFind() {
            query = input.value;
            clearMarks();
            const needle = norm(query).trim();
            if (!needle) { updateCount(); return; }
            collectRows().forEach(row => { marks = marks.concat(markText(row.el, needle)); });
            index = marks.length ? 0 : -1;
            setCurrent();
        }

        function step(direction) {
            if (!marks.length) return;
            index = (index + direction + marks.length) % marks.length;
            setCurrent();
        }

        function open() {
            if (disposed) return;
            attach();
            bar.hidden = false;
            place();
            input.focus();
            input.select();
            if (input.value.trim()) runFind();
            else updateCount();
        }

        function close() {
            bar.hidden = true;
            clearMarks();
            query = '';
            updateCount();
        }

        function jumpTo(row) {
            if (!row) return;
            const hostBox = host.getBoundingClientRect();
            const box = row.getBoundingClientRect();
            host.scrollTop += box.top - hostBox.top - 12;
            row.classList.add('is-flash');
            setTimeout(() => row.classList.remove('is-flash'), 900);
        }

        function roleLabel(row) {
            return row.role === 'user' ? '我' : 'AI';
        }

        function showTip(tick, row) {
            const text = String(row.text || '').replace(/\s+/g, ' ').trim();
            tip.textContent = roleLabel(row) + ' · ' + (text.slice(0, 90) || '（空消息）');
            tip.hidden = false;
            const panelBox = panel.getBoundingClientRect();
            const tickBox = tick.getBoundingClientRect();
            const width = Math.min(260, Math.max(120, panelBox.width - 60));
            tip.style.width = width + 'px';
            tip.style.left = Math.max(8, tickBox.left - panelBox.left - width - 10) + 'px';
            tip.style.top = Math.max(4, tickBox.top - panelBox.top - 14) + 'px';
            clearTimeout(tipTimer);
            tipTimer = setTimeout(() => { tip.hidden = true; }, 2600);
        }

        function updateActive() {
            frame = 0;
            if (disposed || rail.hidden) return;
            const rows = collectRows();
            if (!rows.length) return;
            const edge = host.getBoundingClientRect().top + 72;
            let activeId = rows[0].id;
            rows.forEach(row => { if (row.el.getBoundingClientRect().top <= edge) activeId = row.id; });
            rail.querySelectorAll('.ca-rail-tick').forEach(tick => {
                tick.classList.toggle('is-active', tick.dataset.navId === activeId);
            });
        }

        function scheduleActive() {
            if (frame) return;
            frame = requestAnimationFrame(updateActive);
        }

        function buildRail() {
            if (!withRail) return;
            const rows = collectRows();
            rail.replaceChildren();
            rail.hidden = rows.length < 6;
            if (rail.hidden) { tip.hidden = true; return; }
            rows.forEach(row => {
                const tick = document.createElement('button');
                tick.type = 'button';
                tick.className = 'ca-rail-tick is-' + row.role;
                tick.dataset.navId = row.id;
                tick.setAttribute('aria-label', roleLabel(row) + '的消息');
                tick.addEventListener('mouseenter', () => showTip(tick, row));
                tick.addEventListener('mouseleave', () => { tip.hidden = true; });
                tick.addEventListener('focus', () => showTip(tick, row));
                tick.addEventListener('blur', () => { tip.hidden = true; });
                tick.addEventListener('click', () => jumpTo(row.el));
                rail.append(tick);
            });
            updateActive();
        }

        function refresh() {
            if (disposed) return;
            attach();
            place();
            buildRail();
            if (!bar.hidden && input.value.trim()) runFind();
        }

        input.addEventListener('input', runFind);
        input.addEventListener('keydown', event => {
            if (event.key === 'Enter') {
                event.preventDefault();
                event.stopPropagation();
                step(event.shiftKey ? -1 : 1);
            } else if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                close();
            }
        });
        bar.querySelectorAll('[data-find]').forEach(button => {
            button.addEventListener('click', () => {
                const action = button.dataset.find;
                if (action === 'next') step(1);
                else if (action === 'prev') step(-1);
                else close();
            });
        });

        const onKeydown = event => {
            if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
            if (String(event.key).toLowerCase() !== 'f') return;
            if (!enabled()) return;
            if (panel) {
                if (panel.hidden || !panel.isConnected) return;
            } else if (!host.isConnected) {
                return;
            }
            const active = document.activeElement;
            const inside = (panel && panel.contains(active))
                || (active && host.contains(active))
                || active === document.body || active === document.documentElement || !active;
            if (!inside) return;
            event.preventDefault();
            open();
        };
        document.addEventListener('keydown', onKeydown, true);
        cleanups.push(() => document.removeEventListener('keydown', onKeydown, true));

        host.addEventListener('scroll', scheduleActive, {passive: true});
        cleanups.push(() => host.removeEventListener('scroll', scheduleActive));

        const onResize = () => { place(); scheduleActive(); };
        window.addEventListener('resize', onResize);
        cleanups.push(() => window.removeEventListener('resize', onResize));

        if (typeof ResizeObserver !== 'undefined') {
            const resizeObserver = new ResizeObserver(onResize);
            resizeObserver.observe(host);
            if (panel) resizeObserver.observe(panel);
            cleanups.push(() => resizeObserver.disconnect());
        }

        if (typeof MutationObserver !== 'undefined') {
            let pending = 0;
            observer = new MutationObserver(() => {
                if (pending) return;
                pending = requestAnimationFrame(() => {
                    pending = 0;
                    if (disposed) return;
                    refresh();
                });
            });
            observer.observe(host, {childList: true});
            cleanups.push(() => { if (pending) cancelAnimationFrame(pending); observer.disconnect(); });
        }

        return {
            refresh,
            open,
            close,
            isOpen: () => !bar.hidden,
            dispose() {
                disposed = true;
                cleanups.forEach(fn => { try { fn(); } catch { /* 忽略拆卸异常 */ } });
                clearTimeout(tipTimer);
                [anchor, bar, rail, tip].forEach(node => { if (node) node.remove(); });
            },
        };
    }

    window.ChatNavigator = {scan, mount};
})();
