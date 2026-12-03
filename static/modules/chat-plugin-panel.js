/* 对话页内的插件面板：浏览目录、启停、沙箱预览，不离开对话。 */
(() => {
    'use strict';

    const KIND_TEXT = {
        'host.text': '本机文本处理',
        'host.pipeline': '本机文本流水线',
        'worker.python': '隔离 Python 进程',
        'host.http': '外部 HTTP 接口',
        'comfy.workflow': '本机 ComfyUI 工作流',
        'host.cli': '本机受控命令',
    };
    const KIND_RISK = {
        'host.http': '会向声明过的地址发请求',
        'worker.python': '在独立进程里跑插件代码',
        'host.cli': '会调用本机命令（固定参数，不过 shell）',
        'comfy.workflow': '会占用本机 GPU 队列',
    };
    const UI_TEXT = { 'isolated.form': '隔离表单', 'isolated.worker': '隔离表单 + 沙箱脚本' };

    const state = { catalog: null, selected: '', query: '', preview: null, lastFocus: null, confirm: null, pending: '' };
    let root = null;
    let keyHandler = null;

    function esc(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, ch => (
            { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
        ));
    }

    const keyOf = def => def.typeId + '@' + def.version;
    const isEnabled = def => !(state.catalog?.disabled || []).includes(keyOf(def));
    const definitions = () => state.catalog?.definitions || [];

    function filtered() {
        const needle = state.query.trim().toLowerCase();
        if (!needle) return definitions();
        return definitions().filter(def => [def.title, def.typeId, def.version, def.description, ...(def.keywords || [])]
            .join(' ').toLowerCase().includes(needle));
    }

    function defaultsOf(def) {
        const values = {};
        (def.fields || []).forEach(field => { values[field.id] = field.default ?? ''; });
        return values;
    }

    async function api(payload) {
        const response = await fetch('/api/mcp/node-catalog', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-Art-MCP': '1' },
            body: JSON.stringify(payload),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = data.detail;
            if (detail && typeof detail === 'object' && detail.message) {
                const error = new Error(detail.message);
                if (detail.requiresConfirmation) error.confirm = detail;
                throw error;
            }
            throw new Error(typeof detail === 'string' && detail ? detail : ('请求失败（' + response.status + '）'));
        }
        return data;
    }

    function shell() {
        if (root) return root;
        root = document.createElement('div');
        root.className = 'cpp-overlay';
        root.hidden = true;
        root.innerHTML = '<div class="cpp-panel" role="dialog" aria-modal="true" aria-label="插件">'
            + '<div class="cpp-head"><b>插件</b><span class="cpp-scope" data-scope>正在读取目录…</span>'
            + '<input class="cpp-search" data-search type="search" placeholder="搜索插件" aria-label="搜索插件">'
            + '<button type="button" class="cpp-icon" data-refresh title="刷新">刷新</button>'
            + '<button type="button" class="cpp-icon" data-market title="在市场里打开">市场</button>'
            + '<button type="button" class="cpp-icon cpp-close" data-close aria-label="关闭">×</button></div>'
            + '<div class="cpp-body"><div class="cpp-list" data-list role="list"></div>'
            + '<div class="cpp-detail" data-detail></div></div>'
            + '<div class="cpp-foot" data-foot hidden></div></div>';
        document.body.append(root);

        root.addEventListener('click', event => {
            if (event.target === root) return close();
            if (event.target.closest('[data-close]')) return close();
            if (event.target.closest('[data-refresh]')) return load(true);
            if (event.target.closest('[data-market]')) window.open('/static/app/plugin-market.html', '_blank', 'noopener');
            const item = event.target.closest('[data-key]');
            if (item) {
                state.selected = item.dataset.key;
                render();
            }
        });
        root.querySelector('[data-search]').addEventListener('input', event => {
            state.query = event.target.value;
            renderList();
        });
        return root;
    }

    function foot(text, bad) {
        const node = shell().querySelector('[data-foot]');
        if (!text) {
            node.hidden = true;
            return;
        }
        node.hidden = false;
        node.textContent = text;
        node.classList.toggle('is-bad', Boolean(bad));
    }

    function renderList() {
        const list = shell().querySelector('[data-list]');
        const items = filtered();
        if (!items.length) {
            list.innerHTML = '<div class="cpp-empty">没有匹配的插件</div>';
            return;
        }
        list.innerHTML = items.map(def => {
            const on = keyOf(def) === state.selected;
            return '<button type="button" class="cpp-item' + (on ? ' is-on' : '') + '" data-key="' + esc(keyOf(def)) + '" role="listitem">'
                + '<span class="cpp-dot' + (isEnabled(def) ? ' is-on' : '') + '"></span>'
                + '<span class="cpp-item-main"><b>' + esc(def.title) + '</b><i>' + esc(def.typeId) + '</i></span>'
                + '<span class="cpp-ver">v' + esc(def.version) + '</span></button>';
        }).join('');
    }

    function genericForm(def) {
        const rows = (def.fields || []).map(field => {
            const label = '<label>' + esc(field.label) + '</label>';
            if (field.component === 'textarea') return label + '<textarea rows="2" disabled>' + esc(field.default || '') + '</textarea>';
            if (field.component === 'dropdown') {
                return label + '<select disabled>' + (field.options || []).map(item => '<option'
                    + (item === field.default ? ' selected' : '') + '>' + esc(item) + '</option>').join('') + '</select>';
            }
            if (field.component === 'boolean') {
                return label + '<input type="checkbox" disabled' + (field.default ? ' checked' : '') + '>';
            }
            if (field.component === 'slider' || field.component === 'number') {
                const attrs = (field.minimum != null ? ' min="' + field.minimum + '"' : '')
                    + (field.maximum != null ? ' max="' + field.maximum + '"' : '');
                return label + '<input type="' + (field.component === 'slider' ? 'range' : 'number') + '"' + attrs
                    + ' value="' + esc(field.default ?? '') + '" disabled>';
            }
            return label + '<input type="text" value="' + esc(field.default ?? '') + '" disabled>';
        }).join('');
        return '<div class="cpp-hint">这个插件没有自带界面，这里按字段自动生成（只读预览）。</div>'
            + '<div class="cpp-form">' + (rows || '<div class="cpp-muted">没有参数</div>') + '</div>';
    }

    function previewMarkup(def) {
        if (!(def.ui && def.ui.html) || !window.CanvasPluginUI) return genericForm(def);
        return '<div class="cpp-hint">插件界面在沙箱 iframe 里渲染（' + esc(UI_TEXT[def.ui.kind] || def.ui.kind)
            + '，不允许联网），参数实际运行在画布节点里。</div><div class="cpp-sandbox" data-sandbox></div>';
    }

    function mountPreview(def) {
        const host = shell().querySelector('[data-sandbox]');
        if (!host || !(def.ui && def.ui.html) || !window.CanvasPluginUI) return;
        try {
            state.preview = window.CanvasPluginUI.mount(def, defaultsOf(def), () => {}, {
                getState: () => ({}),
                key: 'chat:' + keyOf(def),
            });
            host.append(state.preview);
        } catch (error) {
            host.innerHTML = '<div class="cpp-err">插件界面渲染失败：' + esc(error.message || error) + '</div>';
        }
    }

    function renderDetail() {
        const detail = shell().querySelector('[data-detail]');
        const def = definitions().find(item => keyOf(item) === state.selected);
        if (!def) {
            detail.innerHTML = '<div class="cpp-empty">左边选一个插件看详情</div>';
            return;
        }
        const enabled = isEnabled(def);
        const risk = KIND_RISK[def.execution?.kind];
        const needsConfirm = ((state.catalog?.permissions || {})[keyOf(def)] || []).length > 0
            && !(state.catalog?.confirmed || []).includes(keyOf(def));
        const pending = state.confirm && state.confirm.key === keyOf(def);
        const rows = (def.fields || []).map(field => '<tr><td>' + esc(field.label) + '</td><td>'
            + esc(field.component) + (field.required ? ' · 必填' : '') + '</td><td>' + esc(field.default ?? '—') + '</td></tr>').join('');
        const page = def.contributions?.page;
        const permissions = (state.catalog?.permissionDetails || {})[keyOf(def)] || [];
        const widgets = def.contributions?.widgets || [];
        detail.innerHTML = '<div class="cpp-title"><h2>' + esc(def.title) + '</h2><code>' + esc(keyOf(def)) + '</code>'
            + '<label class="cpp-switch" style="margin-left:auto"><input type="checkbox" data-toggle'
            + (enabled ? ' checked' : '') + '><span class="cpp-track"></span><span>' + (enabled ? '已启用' : '已停用')
            + '</span></label></div>'
            + '<div class="cpp-badges"><span>' + esc(KIND_TEXT[def.execution?.kind] || def.execution?.kind || '未知执行器')
            + '</span><span>' + esc(UI_TEXT[def.ui?.kind] || '无自定义界面') + '</span>'
            + '<span class="' + (risk ? 'is-warn' : '') + '">' + esc(risk || '不联网、不执行外部命令') + '</span>'
            + (needsConfirm ? '<span class="is-warn">首次启用需确认</span>' : '') + '</div>'
            + (pending ? '<div class="cpp-confirm"><span>' + esc(state.confirm.message) + '</span>'
                + '<button type="button" data-confirm>确认启用</button></div>' : '')
            + (def.description ? '<p class="cpp-desc">' + esc(def.description) + '</p>' : '')
            + '<h3>权限</h3>'
            + (permissions.length ? '<ul class="cpp-perm">' + permissions.map(item => '<li>' + esc(item.label) + '</li>').join('') + '</ul>'
                : '<div class="cpp-muted">不需要额外权限，只做本机文本处理。</div>')
            + (widgets.length ? '<h3>组件插槽</h3><ul class="cpp-perm">'
                + widgets.map(item => '<li>' + esc(item.slot) + ' · ' + esc(item.title)
                + ((item.actions || []).length
                    ? '<br>动作：' + item.actions.map(action => esc(action.label) + '（' + esc(action.kind) + '）').join('、')
                    : '') + '</li>').join('')
                + '</ul>' : '')
            + (rows ? '<h3>参数</h3><table class="cpp-table"><thead><tr><th>名称</th><th>控件</th><th>默认值</th></tr></thead><tbody>'
                + rows + '</tbody></table>' : '')
            + '<h3>界面预览（沙箱）</h3>' + previewMarkup(def)
            + (page ? '<h3>插件页面</h3><div class="cpp-page"><b>' + esc(page.title) + '</b><pre>' + esc(page.body) + '</pre></div>' : '')
            + '<div class="cpp-muted cpp-note">启停与安装都在语义上影响所有会话；装新插件请到市场页粘贴 JSON。</div>';

        detail.querySelector('[data-toggle]')?.addEventListener('change', event => toggle(def, event.target.checked));
        detail.querySelector('[data-confirm]')?.addEventListener('click', () => toggle(def, true, true));
        mountPreview(def);
    }

    async function toggle(def, enabled, confirm) {
        foot('正在' + (enabled ? '启用' : '停用') + '…');
        try {
            state.catalog = await api({
                action: 'enabled', typeId: def.typeId, version: def.version,
                enabled, revision: state.catalog.revision, confirm: Boolean(confirm),
            });
            state.confirm = null;
            foot((enabled ? '已启用 ' : '已停用 ') + def.title);
            render();
        } catch (error) {
            if (error.confirm) {
                state.confirm = { key: keyOf(def), message: error.message };
                foot(error.message, true);
                renderDetail();
                return;
            }
            foot(error.message, true);
            renderDetail();
        }
    }

    function render() {
        renderList();
        renderDetail();
        const total = definitions().length;
        if (state.catalog) {
            shell().querySelector('[data-scope]').textContent = total + ' 个 · '
                + (total - (state.catalog.disabled || []).length) + ' 个启用';
        }
    }

    async function load(force) {
        if (state.catalog && !force) {
            applyPending();
            render();
            return;
        }
        const scope = shell().querySelector('[data-scope]');
        scope.textContent = '正在读取目录…';
        shell().querySelector('[data-list]').innerHTML = '<div class="cpp-empty">正在读取目录…</div>';
        shell().querySelector('[data-detail]').innerHTML = '<div class="cpp-empty">稍等，目录马上到。</div>';
        try {
            const response = await fetch('/api/mcp/node-catalog', { headers: { 'X-Art-Runtime': '1' } });
            if (!response.ok) throw new Error('目录读取失败（' + response.status + '）');
            state.catalog = await response.json();
            const defs = definitions();
            if (!defs.some(def => keyOf(def) === state.selected)) state.selected = defs.length ? keyOf(defs[0]) : '';
            applyPending();
            render();
        } catch (error) {
            scope.textContent = '读取失败';
            shell().querySelector('[data-list]').innerHTML = '<div class="cpp-err">' + esc(error.message) + '</div>';
            shell().querySelector('[data-detail]').innerHTML = '<div class="cpp-err">目录打不开，先确认服务在线。</div>';
        }
    }

    function applyPending() {
        if (!state.pending) return;
        if (definitions().some(def => keyOf(def) === state.pending)) state.selected = state.pending;
        state.pending = '';
    }

    function open(options) {
        if (options && options.type) state.pending = String(options.type);
        const node = shell();
        if (!node.hidden) {
            // 面板已开着：直接切到指定插件
            applyPending();
            render();
            return;
        }
        state.lastFocus = document.activeElement;
        node.hidden = false;
        node.classList.add('is-on');
        foot('');
        load(false);
        keyHandler = event => {
            if (event.key === 'Escape' && !node.hidden) {
                event.stopPropagation();
                event.preventDefault();
                close();
            }
        };
        document.addEventListener('keydown', keyHandler, true);
        node.querySelector('[data-search]')?.focus();
    }

    function close() {
        if (!root || root.hidden) return;
        root.hidden = true;
        root.classList.remove('is-on');
        if (state.preview?.remove) state.preview.remove();
        state.preview = null;
        if (keyHandler) document.removeEventListener('keydown', keyHandler, true);
        keyHandler = null;
        const back = state.lastFocus;
        state.lastFocus = null;
        if (back && document.contains(back)) back.focus?.();
    }

    window.ChatPluginPanel = {
        open,
        close,
        isOpen: () => Boolean(root && !root.hidden),
        refresh: () => load(true),
    };
})();
