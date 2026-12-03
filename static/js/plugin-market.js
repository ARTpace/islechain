/* 插件市场：读 /api/mcp/node-catalog，浏览、启停、安装，并在沙箱里预览插件界面。 */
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

    const state = { catalog: null, selected: new URLSearchParams(location.search).get('type') || '',
        filter: 'all', query: '', preview: null, toastTimer: 0, confirm: null };
    const $ = id => document.getElementById(id);

    function esc(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, ch => (
            { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
        ));
    }

    function keyOf(def) {
        return def.typeId + '@' + def.version;
    }

    function isEnabled(def) {
        return !(state.catalog?.disabled || []).includes(keyOf(def));
    }

    function toast(text, bad) {
        const node = $('toast');
        node.textContent = text;
        node.classList.toggle('is-bad', Boolean(bad));
        node.classList.add('is-on');
        clearTimeout(state.toastTimer);
        state.toastTimer = setTimeout(() => node.classList.remove('is-on'), 2200);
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

    function filtered() {
        const needle = state.query.trim().toLowerCase();
        return (state.catalog?.definitions || []).filter(def => {
            const enabled = isEnabled(def);
            if (state.filter === 'on' && !enabled) return false;
            if (state.filter === 'off' && enabled) return false;
            if (!needle) return true;
            const hay = [def.title, def.typeId, def.version, def.description, ...(def.keywords || [])]
                .join(' ').toLowerCase();
            return hay.includes(needle);
        });
    }

    function renderList() {
        const items = filtered();
        const list = $('list');
        if (!items.length) {
            list.innerHTML = '<div class="empty">没有匹配的插件</div>';
            return;
        }
        list.innerHTML = items.map(def => {
            const enabled = isEnabled(def);
            const on = keyOf(def) === state.selected;
            return '<button type="button" class="item' + (on ? ' is-on' : '') + '" data-key="' + esc(keyOf(def)) + '" role="listitem">'
                + '<div class="row"><span class="dot' + (enabled ? ' is-on' : '') + '"></span><b>' + esc(def.title) + '</b>'
                + '<span class="muted" style="margin-left:auto;font-size:11px">v' + esc(def.version) + '</span></div>'
                + '<div class="id">' + esc(def.typeId) + '</div></button>';
        }).join('');
    }

    function defaultsOf(def) {
        const values = {};
        (def.fields || []).forEach(field => { values[field.id] = field.default ?? ''; });
        return values;
    }

    function genericForm(def) {
        const rows = (def.fields || []).map(field => {
            const label = '<label for="pf-' + esc(field.id) + '">' + esc(field.label) + '</label>';
            const id = 'id="pf-' + esc(field.id) + '" data-field="' + esc(field.id) + '"';
            if (field.component === 'textarea') {
                return label + '<textarea ' + id + ' rows="2" disabled>' + esc(field.default || '') + '</textarea>';
            }
            if (field.component === 'dropdown') {
                const options = (field.options || []).map(item => '<option' + (item === field.default ? ' selected' : '')
                    + '>' + esc(item) + '</option>').join('');
                return label + '<select ' + id + ' disabled>' + options + '</select>';
            }
            if (field.component === 'boolean') {
                return label + '<div class="bool"><input type="checkbox" ' + id + (field.default ? ' checked' : '')
                    + ' disabled><span class="muted">' + esc(field.label) + '</span></div>';
            }
            if (field.component === 'slider' || field.component === 'number') {
                const attrs = (field.minimum != null ? ' min="' + field.minimum + '"' : '')
                    + (field.maximum != null ? ' max="' + field.maximum + '"' : '');
                return label + '<input type="' + (field.component === 'slider' ? 'range' : 'number') + '" ' + id
                    + attrs + ' value="' + esc(field.default ?? '') + '" disabled>';
            }
            return label + '<input type="text" ' + id + ' value="' + esc(field.default ?? '') + '" disabled>';
        }).join('');
        return '<div class="preview"><div class="hint">这个插件没有自带界面，这里按字段自动生成（只读预览）。</div>'
            + '<div class="form">' + (rows || '<div class="muted">没有参数</div>') + '</div></div>';
    }

    function sandboxPreview(def) {
        if (!(def.ui && def.ui.html) || !window.CanvasPluginUI) return genericForm(def);
        const host = document.createElement('div');
        host.className = 'preview';
        host.innerHTML = '<div class="hint">插件自带界面在沙箱 iframe 里渲染（' + esc(UI_TEXT[def.ui.kind] || def.ui.kind)
            + '，不允许联网）。</div>';
        const note = document.createElement('div');
        note.className = 'hint';
        note.textContent = '参数在这里只做展示，实际运行在画布节点里。';
        try {
            const frame = window.CanvasPluginUI.mount(def, defaultsOf(def), () => {}, {
                getState: () => ({}),
                key: 'market:' + keyOf(def),
            });
            host.append(frame, note);
            state.preview = frame;
        } catch (error) {
            host.append(Object.assign(document.createElement('div'), {
                className: 'err', textContent: '插件界面渲染失败：' + (error.message || error),
            }));
        }
        return host.outerHTML;
    }

    function renderDetail() {
        const detail = $('detail');
        const def = (state.catalog?.definitions || []).find(item => keyOf(item) === state.selected);
        if (!def) {
            detail.innerHTML = '<div class="empty">左边选一个插件看详情</div>';
            return;
        }
        const enabled = isEnabled(def);
        const risk = KIND_RISK[def.execution?.kind];
        const needsConfirm = ((state.catalog?.permissions || {})[keyOf(def)] || []).length > 0
            && !(state.catalog?.confirmed || []).includes(keyOf(def));
        const pending = state.confirm && state.confirm.key === keyOf(def);
        const fields = (def.fields || []).map(field => '<tr><td>' + esc(field.label) + '</td><td class="muted">'
            + esc(field.component) + (field.options ? ' · ' + esc(field.options.join(' / ')) : '')
            + (field.required ? ' · 必填' : '') + '</td><td class="muted">' + esc(field.default ?? '—') + '</td></tr>').join('');
        const page = def.contributions?.page;
        const permissions = (state.catalog?.permissionDetails || {})[keyOf(def)] || [];
        const widgets = def.contributions?.widgets || [];
        detail.innerHTML = '<h1>' + esc(def.title) + '<span class="ver">' + esc(keyOf(def)) + '</span>'
            + '<label class="switch" style="margin-left:auto"><input type="checkbox" id="enabledToggle"' + (enabled ? ' checked' : '')
            + '><span class="track"></span><span>' + (enabled ? '已启用' : '已停用') + '</span></label></h1>'
            + '<div class="badges"><span class="badge">' + esc(KIND_TEXT[def.execution?.kind] || def.execution?.kind || '未知执行器')
            + '</span><span class="badge">' + esc(UI_TEXT[def.ui?.kind] || '无自定义界面') + '</span>'
            + '<span class="badge' + (risk ? ' is-warn' : '') + '">' + esc(risk || '不联网、不执行外部命令') + '</span>'
            + (needsConfirm ? '<span class="badge is-warn">首次启用需确认</span>' : '')
            + (def.keywords || []).map(word => '<span class="badge">' + esc(word) + '</span>').join('') + '</div>'
            + (pending ? '<div class="confirm-bar"><span>' + esc(state.confirm.message) + '</span>'
                + '<button type="button" data-confirm>确认启用</button></div>' : '')
            + (def.description ? '<p class="desc">' + esc(def.description) + '</p>' : '')
            + '<div class="kv"><span>类型 ID</span><b>' + esc(def.typeId) + '</b>'
            + '<span>版本</span><b>' + esc(def.version) + '</b>'
            + '<span>字段</span><b>' + (def.fields || []).length + ' 个</b>'
            + '<span>目录修订</span><b>' + esc(state.catalog?.revision) + '</b></div>'
            + '<section class="block"><h2>权限</h2>'
            + (permissions.length ? '<ul class="perm">' + permissions.map(item => '<li>' + esc(item.label) + '</li>').join('') + '</ul>'
                : '<div class="muted">不需要额外权限，只做本机文本处理。</div>') + '</section>'
            + (fields ? '<section class="block"><h2>参数</h2><table><thead><tr><th>名称</th><th>控件</th><th>默认值</th></tr></thead>'
                + '<tbody>' + fields + '</tbody></table></section>' : '')
            + '<section class="block"><h2>界面预览（沙箱）</h2>' + sandboxPreview(def) + '</section>'
            + (page ? '<section class="block"><h2>插件页面</h2><div class="preview"><b>' + esc(page.title) + '</b>'
                + '<div class="muted" style="white-space:pre-wrap">' + esc(page.body) + '</div></div></section>' : '')
            + (widgets.length ? '<section class="block"><h2>组件插槽</h2><ul class="perm">'
                + widgets.map(item => '<li>' + esc(item.slot) + ' · ' + esc(item.title)
                + ((item.actions || []).length
                    ? '<br>动作：' + item.actions.map(action => esc(action.label) + '（' + esc(action.kind) + '）').join('、')
                    : '') + '</li>').join('')
                + '</ul></section>' : '');

        $('enabledToggle')?.addEventListener('change', event => toggle(def, event.target.checked));
        detail.querySelector('[data-confirm]')?.addEventListener('click', () => toggle(def, true, true));
    }

    async function toggle(def, enabled, confirm) {
        try {
            state.catalog = await api({
                action: 'enabled', typeId: def.typeId, version: def.version,
                enabled, revision: state.catalog.revision, confirm: Boolean(confirm),
            });
            state.confirm = null;
            toast(enabled ? '已启用 ' + def.title : '已停用 ' + def.title);
            render();
        } catch (error) {
            if (error.confirm) {
                state.confirm = { key: keyOf(def), message: error.message };
                renderDetail();
                return;
            }
            toast(error.message, true);
            renderDetail();
        }
    }

    async function load() {
        $('scope').textContent = '正在读取目录…';
        try {
            const response = await fetch('/api/mcp/node-catalog', { headers: { 'X-Art-Runtime': '1' } });
            if (!response.ok) throw new Error('目录读取失败（' + response.status + '）');
            state.catalog = await response.json();
            const defs = state.catalog.definitions || [];
            if (!defs.some(item => keyOf(item) === state.selected)) state.selected = defs.length ? keyOf(defs[0]) : '';
            const off = (state.catalog.disabled || []).length;
            $('scope').textContent = defs.length + ' 个插件 · ' + (defs.length - off) + ' 个启用 · 修订 ' + state.catalog.revision;
            render();
        } catch (error) {
            $('scope').textContent = '读取失败';
            $('list').innerHTML = '<div class="err">' + esc(error.message) + '</div>';
            $('detail').innerHTML = '<div class="err">目录打不开，先确认服务在线。</div>';
        }
    }

    function render() {
        renderList();
        renderDetail();
    }

    $('search').addEventListener('input', event => { state.query = event.target.value; renderList(); });
    document.querySelectorAll('[data-filter]').forEach(button => {
        button.addEventListener('click', () => {
            document.querySelectorAll('[data-filter]').forEach(item => item.classList.toggle('is-on', item === button));
            state.filter = button.dataset.filter;
            renderList();
        });
    });
    $('list').addEventListener('click', event => {
        const item = event.target.closest('[data-key]');
        if (!item) return;
        state.selected = item.dataset.key;
        render();
    });
    $('refreshBtn').addEventListener('click', load);

    $('installBtn').addEventListener('click', () => {
        $('installError').hidden = true;
        $('installText').value = '';
        $('installDialog').showModal();
        $('installText').focus();
    });
    $('installDialog').addEventListener('click', event => {
        if (event.target.closest('[data-close]')) $('installDialog').close();
    });
    $('installSubmit').addEventListener('click', async () => {
        const error = $('installError');
        error.hidden = true;
        let definition;
        try {
            definition = JSON.parse($('installText').value);
        } catch {
            error.textContent = '这不是合法 JSON，检查一下引号和逗号。';
            error.hidden = false;
            return;
        }
        try {
            const result = await api({ action: 'install', definition });
            state.catalog = result.hashes ? result : state.catalog;
            if (definition && definition.typeId && definition.version) {
                state.selected = definition.typeId + '@' + definition.version;
            }
            $('installDialog').close();
            toast('已安装 ' + (definition.title || definition.typeId || '插件'));
            await load();
        } catch (err) {
            error.textContent = err.message || '安装失败';
            error.hidden = false;
        }
    });

    load();
})();


