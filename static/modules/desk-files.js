/* 对话页「工作区文件」抽屉：文件树 + 只读查看器 + 变更监听。
   数据全走现有只读接口：GET /api/packs/workspace/list、/workspace/text；写入仍由 Agent 工具做。 */
(() => {
    'use strict';

    const ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"'
        + ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        + '<path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h4l2 2.5h7A1.5 1.5 0 0 1 19 10v7.5A1.5 1.5 0 0 1 17.5 19h-13A1.5 1.5 0 0 1 3 17.5z"/></svg>';
    const PAGE = 400;
    const WATCH_MS = 4000;

    const state = {
        open: false, root: '', path: '.', file: '', offset: 0, total: 0,
        text: '', mtimes: new Map(), timer: null, entryTimer: null, loading: false, editing: false
    };
    let drawer = null;

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    const joinPath = (dir, name) => (!dir || dir === '.' ? name : dir.replace(/\/+$/, '') + '/' + name);
    const parentPath = path => {
        const clean = String(path || '.').replace(/\/+$/, '');
        if (!clean || clean === '.') return '';
        const index = clean.lastIndexOf('/');
        return index < 0 ? '.' : clean.slice(0, index) || '.';
    };
    const fmtSize = size => {
        const value = Number(size) || 0;
        if (value < 1024) return value + ' B';
        if (value < 1024 * 1024) return (value / 1024).toFixed(1) + ' KB';
        return (value / 1024 / 1024).toFixed(1) + ' MB';
    };

    function build() {
        if (drawer) return drawer;
        drawer = document.createElement('aside');
        drawer.id = 'deskDrawer';
        drawer.className = 'df-drawer';
        drawer.hidden = true;
        drawer.setAttribute('aria-label', '工作区文件');
        drawer.innerHTML = `
            <div class="df-head">
                <b>工作区文件</b>
                <span class="df-root" data-df-root></span>
                <button type="button" class="df-icon" data-df-reload title="刷新目录" aria-label="刷新目录">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
                         stroke-linecap="round" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/></svg>
                </button>
                <button type="button" class="df-icon" data-df-close title="关闭" aria-label="关闭">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
                         stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>
                </button>
            </div>
            <div class="df-main">
                <nav class="df-tree">
                    <div class="df-crumb" data-df-crumb></div>
                    <ul class="df-list" data-df-list></ul>
                    <p class="df-empty" data-df-empty hidden></p>
                </nav>
                <section class="df-view">
                    <div class="df-view-head">
                        <span class="df-name" data-df-name>选择一个文件</span>
                        <span class="df-meta" data-df-meta></span>
                    </div>
                    <div class="df-update" data-df-update hidden>
                        <span>这个文件刚被改过</span>
                        <button type="button" data-df-reload-file>重新加载</button>
                    </div>
                    <pre class="df-code" data-df-code></pre>
                    <textarea class="df-edit" data-df-editor spellcheck="false" hidden></textarea>
                    <div class="df-view-foot">
                        <button type="button" data-df-edit hidden>编辑</button>
                        <span class="df-hint" data-df-hint hidden>Ctrl+S 保存 · Esc 放弃</span>
                        <button type="button" data-df-more hidden>加载更多</button>
                        <button type="button" data-df-copy hidden>复制路径</button>
                    </div>
                    <div class="df-drop" data-df-drop hidden><span>松手放进这个目录</span></div>
                </section>
            </div>`;
        drawer.querySelector('[data-df-close]').addEventListener('click', close);
        drawer.querySelector('[data-df-reload]').addEventListener('click', () => loadDir(state.path));
        drawer.querySelector('[data-df-reload-file]').addEventListener('click', () => loadText(true));
        drawer.querySelector('[data-df-more]').addEventListener('click', () => loadText(false));
        drawer.querySelector('[data-df-copy]').addEventListener('click', () => {
            if (!state.file) return;
            const text = state.file;
            if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).catch(() => {});
        });
        drawer.querySelector('[data-df-edit]').addEventListener('click', beginEdit);
        drawer.querySelector('[data-df-editor]').addEventListener('keydown', event => {
            if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
                event.preventDefault();
                saveEdit();
            } else if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                cancelEdit();
            }
        });
        ['dragenter', 'dragover'].forEach(name => drawer.addEventListener(name, event => {
            if (!state.open || !event.dataTransfer || !Array.from(event.dataTransfer.types || []).includes('Files')) return;
            event.preventDefault();
            drawer.querySelector('[data-df-drop]').hidden = false;
            drawer.classList.add('is-dropping');
        }));
        ['dragleave', 'dragend'].forEach(name => drawer.addEventListener(name, event => {
            if (event.relatedTarget && drawer.contains(event.relatedTarget)) return;
            drawer.querySelector('[data-df-drop]').hidden = true;
            drawer.classList.remove('is-dropping');
        }));
        drawer.addEventListener('drop', event => {
            if (!state.open) return;
            const files = Array.from((event.dataTransfer && event.dataTransfer.files) || []);
            if (!files.length) return;
            event.preventDefault();
            drawer.querySelector('[data-df-drop]').hidden = true;
            drawer.classList.remove('is-dropping');
            uploadFiles(files);
        });
        drawer.querySelector('[data-df-list]').addEventListener('click', event => {
            const row = event.target.closest('[data-df-row]');
            if (!row) return;
            const kind = row.dataset.dfKind;
            const path = row.dataset.dfPath;
            if (kind === 'dir') loadDir(path);
            else if (kind === 'up') loadDir(parentPath(state.path));
            else openFile(path);
        });
        document.body.append(drawer);
        return drawer;
    }

    function pill(text, className) {
        return `<span class="df-pill ${className || ''}">${esc(text)}</span>`;
    }

    function paintCrumb() {
        const crumb = drawer.querySelector('[data-df-crumb]');
        const parts = String(state.path || '.').split('/').filter(part => part && part !== '.');
        const rows = ['<button type="button" class="df-crumb-item" data-df-row data-df-kind="dir" data-df-path=".">工作区</button>'];
        let walk = '';
        parts.forEach(part => {
            walk = walk ? walk + '/' + part : part;
            rows.push('<span class="df-sep">/</span>');
            rows.push(`<button type="button" class="df-crumb-item" data-df-row data-df-kind="dir" data-df-path="${esc(walk)}">${esc(part)}</button>`);
        });
        crumb.innerHTML = rows.join('');
        crumb.onclick = event => {
            const item = event.target.closest('[data-df-row]');
            if (item) loadDir(item.dataset.dfPath);
        };
    }

    async function fetchJson(url) {
        const response = await fetch(url, { credentials: 'same-origin' });
        if (!response.ok) {
            let detail = '读取失败';
            try { detail = (await response.json()).detail || detail; } catch (error) {}
            throw new Error(detail);
        }
        return response.json();
    }

    function paintRows(dirs, files) {
        const list = drawer.querySelector('[data-df-list]');
        const rows = [];
        if (state.path && state.path !== '.') {
            rows.push('<li><button type="button" class="df-row is-up" data-df-row data-df-kind="up" data-df-path="..">'
                + '<span class="df-mark">↑</span><span class="df-label">上一层</span></button></li>');
        }
        dirs.forEach(item => {
            rows.push(`<li><button type="button" class="df-row" data-df-row data-df-kind="dir" data-df-path="${esc(item.path)}">
                <span class="df-mark">▸</span><span class="df-label">${esc(item.name)}</span>
                <span class="df-side">目录</span></button></li>`);
        });
        files.forEach(item => {
            const changed = state.mtimes.has(item.path) && Number(item.mtime) !== Number(state.mtimes.get(item.path));
            state.mtimes.set(item.path, Number(item.mtime) || 0);
            rows.push(`<li><button type="button" class="df-row${item.path === state.file ? ' is-on' : ''}${changed ? ' is-changed' : ''}"
                data-df-row data-df-kind="file" data-df-path="${esc(item.path)}">
                <span class="df-mark">·</span><span class="df-label">${esc(item.name)}</span>
                <span class="df-side">${changed ? '刚改过' : fmtSize(item.size)}</span></button></li>`);
        });
        list.innerHTML = rows.join('');
        const empty = drawer.querySelector('[data-df-empty]');
        empty.hidden = !!(dirs.length || files.length);
        empty.textContent = '这个目录是空的';
    }

    function toast(text) {
        let box = drawer.querySelector('[data-df-toast]');
        if (!box) {
            box = document.createElement('p');
            box.className = 'df-toast';
            box.dataset.dfToast = '1';
            drawer.append(box);
        }
        box.textContent = text;
        box.classList.add('is-on');
        clearTimeout(toast.timer);
        toast.timer = setTimeout(() => box.classList.remove('is-on'), 2200);
    }

    async function beginEdit() {
        if (!state.file) return;
        const editor = drawer.querySelector('[data-df-editor]');
        try {
            const response = await fetch('/api/packs/workspace/file?path=' + encodeURIComponent(state.file),
                { credentials: 'same-origin' });
            if (!response.ok) throw new Error('这个文件不能编辑');
            editor.value = await response.text();
        } catch (error) {
            toast(error.message || '打开编辑器失败');
            return;
        }
        state.editing = true;
        editor.hidden = false;
        drawer.querySelector('[data-df-code]').hidden = true;
        drawer.querySelector('[data-df-edit]').hidden = true;
        drawer.querySelector('[data-df-hint]').hidden = false;
        drawer.querySelector('[data-df-more]').hidden = true;
        editor.focus();
    }

    function cancelEdit() {
        state.editing = false;
        drawer.querySelector('[data-df-editor]').hidden = true;
        drawer.querySelector('[data-df-code]').hidden = false;
        drawer.querySelector('[data-df-edit]').hidden = !state.file;
        drawer.querySelector('[data-df-hint]').hidden = true;
    }

    async function saveEdit() {
        const editor = drawer.querySelector('[data-df-editor]');
        if (!state.editing || !state.file) return;
        const button = drawer.querySelector('[data-df-edit]');
        try {
            const response = await fetch('/api/packs/workspace/save', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: state.file, content: editor.value })
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || '保存失败');
            toast('已保存 · 旧版本留在检查点里');
            cancelEdit();
            await loadText(true);
            loadDir(state.path);
        } catch (error) {
            toast(error.message || '保存失败');
        }
    }

    async function uploadFiles(files) {
        const body = new FormData();
        files.slice(0, 20).forEach(file => body.append('files', file, file.name));
        try {
            const response = await fetch('/api/packs/workspace/upload?path=' + encodeURIComponent(state.path || '.'),
                { method: 'POST', credentials: 'same-origin', body });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || '上传失败');
            toast('已放入 ' + (data.saved || []).length + ' 个文件');
            loadDir(state.path);
        } catch (error) {
            toast(error.message || '上传失败');
        }
    }

    async function loadDir(path) {
        build();
        state.path = path || '.';
        paintCrumb();
        drawer.querySelector('[data-df-empty]').hidden = true;
        try {
            const data = await fetchJson('/api/packs/workspace/list?path=' + encodeURIComponent(state.path));
            state.root = data.root || state.root;
            drawer.querySelector('[data-df-root]').textContent = state.root || '';
            paintRows(data.dirs || [], data.files || []);
        } catch (error) {
            const list = drawer.querySelector('[data-df-list]');
            list.innerHTML = '';
            const empty = drawer.querySelector('[data-df-empty]');
            empty.hidden = false;
            empty.textContent = error.message || '读取目录失败';
        }
    }

    async function openFile(path) {
        state.file = path || '';
        state.offset = 0;
        state.text = '';
        if (state.editing) cancelEdit();
        drawer.querySelector('[data-df-update]').hidden = true;
        drawer.querySelector('[data-df-code]').textContent = '';
        await loadText(true);
        drawer.querySelectorAll('[data-df-row]').forEach(row => {
            row.classList.toggle('is-on', row.dataset.dfPath === state.file);
        });
    }

    async function loadText(reset) {
        if (!state.file) return;
        if (state.loading) return;
        state.loading = true;
        const offset = reset ? 0 : state.offset + PAGE;
        try {
            const data = await fetchJson('/api/packs/workspace/text?path=' + encodeURIComponent(state.file)
                + '&offset=' + offset + '&limit=' + PAGE);
            state.total = Number(data.total_lines) || 0;
            state.offset = Number(data.offset) || 0;
            state.text = reset ? (data.text || '') : (state.text + '\n' + (data.text || ''));
            const code = drawer.querySelector('[data-df-code]');
            code.textContent = state.text;
            drawer.querySelector('[data-df-name]').textContent = data.path || state.file;
            drawer.querySelector('[data-df-meta]').textContent =
                state.total + ' 行 · 已显示 ' + Math.min(state.total, state.offset + Number(data.returned || 0)) + ' 行';
            drawer.querySelector('[data-df-more]').hidden = state.offset + Number(data.returned || 0) >= state.total;
            drawer.querySelector('[data-df-copy]').hidden = false;
            drawer.querySelector('[data-df-edit]').hidden = false;
            drawer.querySelector('[data-df-update]').hidden = true;
            // 记下打开文件的最新 mtime，监听据此判断是否被改
            const row = drawer.querySelector('[data-df-row][data-df-path="' + state.file.replace(/"/g, '\\"') + '"]');
            if (row) {
                const side = row.querySelector('.df-side');
                if (side) side.textContent = '已打开';
            }
        } catch (error) {
            drawer.querySelector('[data-df-code]').textContent = error.message || '读取文件失败';
            drawer.querySelector('[data-df-meta]').textContent = '';
            drawer.querySelector('[data-df-more]').hidden = true;
        } finally {
            state.loading = false;
        }
    }

    /** 变更监听：轮询当前目录，文件 mtime 变了就在树里标「刚改过」，打开的文件给重载提示 */
    async function watch() {
        if (!state.open) return;
        const watching = state.path;
        try {
            const data = await fetchJson('/api/packs/workspace/list?path=' + encodeURIComponent(watching));
            if (!state.open || state.path !== watching) return;
            const files = data.files || [];
            let openChanged = false;
            files.forEach(item => {
                const before = state.mtimes.get(item.path);
                const now = Number(item.mtime) || 0;
                if (before !== undefined && before !== now && item.path === state.file) openChanged = true;
                if (before !== undefined && before !== now && item.path !== state.file) {
                    const row = drawer.querySelector('[data-df-row][data-df-path="' + item.path.replace(/"/g, '\\"') + '"]');
                    if (row) {
                        row.classList.add('is-changed');
                        const side = row.querySelector('.df-side');
                        if (side && side.textContent !== '已打开') side.textContent = '刚改过';
                    }
                }
                state.mtimes.set(item.path, now);
            });
            if (openChanged) drawer.querySelector('[data-df-update]').hidden = false;
        } catch (error) {}
        state.timer = setTimeout(watch, WATCH_MS);
    }

    function open(path) {
        build();
        state.open = true;
        drawer.hidden = false;
        document.body.classList.add('desk-open');
        loadDir(path || '.');
        clearTimeout(state.timer);
        state.timer = setTimeout(watch, WATCH_MS);
    }

    function close() {
        if (!drawer) return;
        state.open = false;
        drawer.hidden = true;
        document.body.classList.remove('desk-open');
        clearTimeout(state.timer);
        state.timer = null;
    }

    function toggle() {
        if (state.open) close();
        else open(state.path);
    }

    function buildEntry() {
        if (document.getElementById('deskFilesBtn')) return true;
        const button = document.createElement('button');
        button.id = 'deskFilesBtn';
        button.type = 'button';
        button.className = 'chat-top-btn chat-icon-btn';
        button.title = '工作区文件';
        button.setAttribute('aria-label', '工作区文件');
        button.innerHTML = ICON;
        button.addEventListener('click', toggle);
        const topbar = document.querySelector('#chatTopbar .chat-history-control') || document.getElementById('chatTopbar');
        if (!topbar) return false;
        topbar.append(button);
        return true;
    }

    function start() {
        if (buildEntry() || state.entryTimer) return;
        let left = 40;
        state.entryTimer = setInterval(() => {
            if (buildEntry() || --left <= 0) {
                clearInterval(state.entryTimer);
                state.entryTimer = null;
            }
        }, 500);
    }

    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !state.open) return;
        event.stopPropagation();
        close();
    }, true);

    window.DeskFiles = { open, close, toggle, reload: () => loadDir(state.path), state: () => ({ ...state, mtimes: undefined }) };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
})();
