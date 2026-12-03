/* 插件组件：把已启用插件声明的 widget 挂进宿主页面的具名插槽（data-plugin-slot="chat.composer"）。 */
(() => {
    'use strict';

    const SLOT_ATTR = 'data-plugin-slot';
    const state = { catalog: null, loading: null };
    let timer = null;

    function esc(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, ch => (
            { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
        ));
    }

    const keyOf = def => def.typeId + '@' + def.version;

    function defaultsOf(def) {
        const values = {};
        (def.fields || []).forEach(field => { values[field.id] = field.default ?? ''; });
        return values;
    }

    async function load() {
        if (state.catalog) return state.catalog;
        if (!state.loading) {
            state.loading = fetch('/api/mcp/node-catalog', { headers: { 'X-Art-Runtime': '1' } })
                .then(response => (response.ok ? response.json() : null))
                .then(data => { state.catalog = data; return data; })
                .catch(() => null)
                .finally(() => { state.loading = null; });
        }
        return state.loading;
    }

    function widgetsFor(data, slot) {
        if (!data) return [];
        const disabled = new Set(data.disabled || []);
        return (data.definitions || [])
            .filter(def => !disabled.has(keyOf(def)))
            .flatMap(def => (def.contributions?.widgets || [])
                .filter(widget => widget.slot === slot)
                .map(widget => ({ def, widget })));
    }

    function card({ def, widget }) {
        const article = document.createElement('article');
        article.className = 'pw-card';
        const key = keyOf(def);
        article.innerHTML = '<div class="pw-head"><b>' + esc(widget.title) + '</b><code>' + esc(key) + '</code>'
            + '<button type="button" class="pw-more" data-widget-detail="' + esc(key) + '" title="看这个插件" aria-label="看这个插件">详情</button></div>'
            + '<div class="pw-body"></div>';
        const body = article.querySelector('.pw-body');
        if (def.ui && def.ui.html && window.CanvasPluginUI) {
            try {
                body.append(window.CanvasPluginUI.mount(def, defaultsOf(def), () => {}, {
                    getState: () => ({}),
                    key: 'widget:' + widget.slot + ':' + keyOf(def),
                }));
            } catch (error) {
                body.innerHTML = '<div class="pw-err">组件渲染失败：' + esc(error.message || error) + '</div>';
            }
        } else {
            body.textContent = widget.body || '这个插件没有自带界面，组件只是一条说明。';
        }
        const actions = (widget.actions || []).filter(action => action && action.key && action.label);
        if (actions.length) {
            const row = document.createElement('div');
            row.className = 'pw-actions';
            actions.forEach(action => {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'pw-action';
                button.textContent = action.label;
                button.dataset.widgetAction = action.key;
                button.dataset.widgetKey = key;
                if ((action.kind === 'prompt' || action.kind === 'send') && !composer()) {
                    button.disabled = true;
                    button.title = '当前页面没有对话输入框';
                }
                button.addEventListener('click', () => { runAction(def, action, button); });
                row.append(button);
            });
            article.append(row);
        }
        return article;
    }

    function composer() {
        return document.getElementById('prompt');
    }

    /** 把文本填进对话输入框（追加，不动用户已经打的字） */
    function writeComposer(text) {
        const box = composer();
        if (!box) return false;
        const addition = String(text || '');
        if (!addition) return false;
        const current = box.innerText || '';
        box.textContent = current && !/\n$/.test(current) ? current + '\n' + addition : current + addition;
        box.dispatchEvent(new Event('input', { bubbles: true }));
        try {
            box.focus();
            const range = document.createRange();
            range.selectNodeContents(box);
            range.collapse(false);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
        } catch (error) {}
        return true;
    }

    function copyText(text) {
        const value = String(text || '');
        if (!value) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(value).catch(() => {});
            return;
        }
        const area = document.createElement('textarea');
        area.value = value;
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.append(area);
        area.select();
        try { document.execCommand('copy'); } catch (error) {}
        area.remove();
    }

    function flash(button, text) {
        if (!button) return;
        const label = button.dataset.widgetLabel || button.textContent;
        button.dataset.widgetLabel = label;
        button.textContent = text;
        button.disabled = true;
        setTimeout(() => {
            button.textContent = label;
            button.disabled = false;
        }, 1200);
    }

    /** 组件动作回写：prompt 填输入框、send 填完直接发、copy 复制、event 抛给宿主页面 */
    function runAction(def, action, button) {
        const key = keyOf(def);
        const text = String(action.text || '');
        if (action.kind === 'copy') {
            copyText(text);
            flash(button, '已复制');
            return { kind: 'copy' };
        }
        if (action.kind === 'event') {
            window.dispatchEvent(new CustomEvent('art-widget-action', {
                detail: { typeId: def.typeId, version: def.version, key: key, action: action.key, text: text },
            }));
            flash(button, '已触发');
            return { kind: 'event' };
        }
        if (action.kind === 'send') {
            if (!writeComposer(text)) {
                flash(button, '没有输入框');
                return { kind: 'send', ok: false };
            }
            const send = document.getElementById('mainGenBtn');
            if (send && !send.disabled) send.click();
            flash(button, '已发送');
            return { kind: 'send', ok: true };
        }
        if (!writeComposer(text)) {
            flash(button, '没有输入框');
            return { kind: 'prompt', ok: false };
        }
        flash(button, '已填入');
        return { kind: 'prompt', ok: true };
    }

    function signatureOf(items) {
        return JSON.stringify(items.map(({ def, widget }) => [
            keyOf(def), widget.slot, widget.title, widget.body || '',
            (widget.actions || []).map(action => action.key + ':' + action.kind + ':' + (action.text || '')).join('|'),
            widget.actions ? widget.actions.length : 0,
        ]));
    }

    async function render(host) {
        const slot = host.getAttribute(SLOT_ATTR);
        if (!slot) return;
        const data = await load();
        const items = widgetsFor(data, slot);
        const signature = signatureOf(items);
        // 同一份内容不重绘：boot 的轮询重扫会把 iframe 和刚点过的按钮状态一起冲掉
        if (host.dataset.pwSig === signature && host.childElementCount) return;
        host.innerHTML = '';
        host.dataset.pwSig = signature;
        if (!items.length) {
            host.hidden = true;
            return;
        }
        items.forEach(item => host.append(card(item)));
        host.hidden = false;
    }

    function renderAll() {
        document.querySelectorAll('[' + SLOT_ATTR + ']').forEach(host => { render(host); });
    }

    function openDetail(key) {
        // 对话页就地开插件面板；画布页没有面板，去市场页并预选这个插件。
        if (window.ChatPluginPanel) window.ChatPluginPanel.open({ type: key });
        else window.open('/static/app/plugin-market.html?type=' + encodeURIComponent(key), '_blank', 'noopener');
    }

    document.addEventListener('click', event => {
        const button = event.target.closest?.('[data-widget-detail]');
        if (!button) return;
        event.preventDefault();
        openDetail(button.dataset.widgetDetail);
    }, true);

    function boot() {
        renderAll();
        // 宿主可能在异步渲染后才插入，短时间内重扫几次即可。
        let left = 10;
        clearInterval(timer);
        timer = setInterval(() => {
            renderAll();
            if (--left <= 0) clearInterval(timer);
        }, 1200);
    }

    window.PluginWidget = {
        refresh: () => {
            state.catalog = null;
            document.querySelectorAll('[' + SLOT_ATTR + ']').forEach(host => { delete host.dataset.pwSig; });
            renderAll();
        },
        slots: () => [...document.querySelectorAll('[' + SLOT_ATTR + ']')].map(host => host.getAttribute(SLOT_ATTR)),
        actions: () => [...document.querySelectorAll('[data-widget-action]')].map(node => ({
            key: node.dataset.widgetKey, action: node.dataset.widgetAction, label: node.textContent,
        })),
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, { once: true });
    else boot();
})();
