/* 输入框辅助：`@` 选文件（生成 /files 三行语法）、`/` 命令面板。只挂在对话生图页的 #prompt。 */
(() => {
    'use strict';

    const COMMANDS = [
        { id: 'files', label: '/files', hint: '选目录里的文件，自动生成 /files 三行语法' },
        { id: 'clear', label: '/clear', hint: '清空当前输入' },
        { id: 'new', label: '/new', hint: '新建一个对话' },
    ];
    const state = { open: false, mode: '', query: '', index: 0, items: [], path: '', range: null, loading: false };
    let input = null;
    let menu = null;
    let timer = null;

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    function ensureMenu() {
        if (menu && menu.isConnected) return menu;
        const wrapper = input && input.closest('.prompt-wrapper');
        if (!wrapper) return null;
        menu = document.createElement('div');
        menu.id = 'composerAssist';
        menu.className = 'ca-menu';
        menu.hidden = true;
        menu.setAttribute('role', 'listbox');
        // 挂在 body 上，否则会被 header 的 overflow 裁掉
        document.body.appendChild(menu);
        menu.addEventListener('mousedown', event => {
            // 保住输入框焦点，否则 caret 丢了就没法插字
            if (event.target.closest('[data-ca-index]')) event.preventDefault();
        });
        menu.addEventListener('click', event => {
            const row = event.target.closest('[data-ca-index]');
            if (!row) return;
            choose(Number(row.dataset.caIndex));
        });
        window.addEventListener('scroll', () => { if (state.open) place(); }, true);
        window.addEventListener('resize', () => { if (state.open) place(); });
        return menu;
    }

    /** 贴在输入框上方（空间不够则下方），宽度对齐输入框 */
    function place() {
        if (!menu || menu.hidden) return;
        const wrapper = input && input.closest('.prompt-wrapper');
        if (!wrapper) return;
        const rect = wrapper.getBoundingClientRect();
        const height = menu.offsetHeight || 240;
        const above = rect.top - height - 8;
        const top = above >= 8 ? above : Math.min(rect.bottom + 8, window.innerHeight - height - 8);
        menu.style.left = Math.max(8, rect.left) + 'px';
        menu.style.width = Math.min(rect.width, window.innerWidth - 16) + 'px';
        menu.style.top = Math.max(8, top) + 'px';
    }

    function caretInfo() {
        const selection = window.getSelection();
        if (!selection || !selection.rangeCount) return null;
        const range = selection.getRangeAt(0);
        if (!input.contains(range.startContainer) || !range.collapsed) return null;
        if (range.startContainer.nodeType !== 3) return { text: '', range };
        const text = range.startContainer.data.slice(0, range.startOffset);
        return { text, range };
    }

    function triggerOf(text) {
        const match = /(^|[\s(（])([@/])([^\s@/]{0,24})$/.exec(text || '');
        if (!match) return null;
        return { kind: match[2] === '@' ? 'file' : 'slash', query: match[3], length: 1 + match[3].length };
    }

    function close() {
        state.open = false;
        state.items = [];
        if (menu) menu.hidden = true;
        if (input) input.removeAttribute('aria-expanded');
    }

    function render() {
        const node = ensureMenu();
        if (!node) return;
        if (!state.open) { node.hidden = true; return; }
        const head = state.mode === 'file'
            ? `<div class="ca-head"><span>选文件</span><b>${esc(state.path || '.')}</b></div>` : '';
        const rows = state.items.length
            ? state.items.map((item, index) => `
                <button type="button" role="option" data-ca-index="${index}" data-ca-kind="${item.type}"
                        class="ca-item${index === state.index ? ' is-on' : ''}"
                        aria-selected="${index === state.index}">
                    <span class="ca-icon">${item.type === 'dir' ? '▸' : (item.type === 'up' ? '↑' : '·')}</span>
                    <span class="ca-label">${esc(item.label)}</span>
                    <span class="ca-hint">${esc(item.hint || '')}</span>
                </button>`).join('')
            : `<div class="ca-empty">${state.loading ? '读取中…' : '没有匹配项'}</div>`;
        node.innerHTML = head + rows;
        node.hidden = false;
        input.setAttribute('aria-expanded', 'true');
        place();
        const on = node.querySelector('.ca-item.is-on');
        if (on) on.scrollIntoView({ block: 'nearest' });
    }

    function setItems(items) {
        state.all = items;
        state.items = items;
        state.index = 0;
        render();
    }

    async function loadFiles(path) {
        state.loading = true;
        render();
        try {
            const response = await fetch('/api/packs/workspace/list?path=' + encodeURIComponent(path || '.'));
            if (!response.ok) throw new Error('目录读取失败（' + response.status + '）');
            const data = await response.json();
            state.path = data.path || '.';
            const items = [];
            if (state.path && state.path !== '.') items.push({ type: 'up', label: '..', path: '..' });
            (data.dirs || []).forEach(item => items.push({ type: 'dir', label: item.name + '/', path: item.name, name: item.name }));
            (data.files || []).forEach(item => items.push({ type: 'file', label: item.name, name: item.name, path: item.name }));
            state.loading = false;
            state.fileAll = items;
            applyFilter();
        } catch (error) {
            state.loading = false;
            state.fileAll = [];
            state.items = [];
            const node = ensureMenu();
            if (node) node.innerHTML = `<div class="ca-empty">${esc(error.message)}</div>`;
        }
    }

    function slashItems(query) {
        const q = (query || '').toLowerCase();
        return COMMANDS.filter(item => !q || item.id.startsWith(q))
            .map(item => ({ type: 'cmd', id: item.id, label: item.label, hint: item.hint }));
    }

    function insertText(text) {
        input.focus();
        const selection = window.getSelection();
        const range = state.range || (selection && selection.rangeCount ? selection.getRangeAt(0) : null);
        if (!range) return;
        // 先删掉触发词（@ 或 / 及其后的过滤串）
        if (range.startContainer.nodeType === 3) {
            const node = range.startContainer;
            const end = range.startOffset;
            const back = Math.min(state.query.length + 1, end);
            node.deleteData(end - back, back);
            range.setStart(node, end - back);
            range.collapse(true);
        }
        selection.removeAllRanges();
        selection.addRange(range);
        const ok = document.execCommand('insertText', false, text);
        if (!ok) {
            const holder = document.createElement('span');
            text.split('\n').forEach((line, index) => {
                if (index) holder.appendChild(document.createElement('br'));
                holder.appendChild(document.createTextNode(line));
            });
            range.insertNode(holder);
            range.setStartAfter(holder);
            range.collapse(true);
            selection.removeAllRanges();
            selection.addRange(range);
        }
        input.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function fileTemplate(dir, name) {
        return '/files "' + (dir || '.') + '"\n["' + name + '"]\n';
    }

    function choose(index) {
        const item = state.items[index];
        if (!item) return;
        if (item.type === 'dir') {
            state.range = state.range || null;
            const next = state.path && state.path !== '.' ? state.path + '/' + item.path : item.path;
            // 目录下钻时保留触发词与 range，选到文件再一次性替换
            state.query = '';
            loadFiles(next);
            return;
        }
        if (item.type === 'up') {
            const parts = (state.path || '.').split('/').filter(Boolean);
            parts.pop();
            loadFiles(parts.length ? parts.join('/') : '.');
            return;
        }
        if (item.type === 'file') {
            const dir = state.path && state.path !== '.' ? state.path : '.';
            insertText(fileTemplate(dir, item.name));
            close();
            return;
        }
        if (item.id === 'files') {
            state.mode = 'file';
            state.query = '';
            state.range = state.range || null;
            loadFiles('.');
            return;
        }
        if (item.id === 'clear') {
            if (typeof window.clearPrompt === 'function') window.clearPrompt();
            else { input.textContent = ''; input.dispatchEvent(new Event('input', { bubbles: true })); }
            close();
            return;
        }
        if (item.id === 'new') {
            document.getElementById('chatNewBtn')?.click();
            close();
        }
    }

    function openFor(trigger, range) {
        state.open = true;
        state.mode = trigger.kind === 'file' ? 'file' : 'slash';
        state.query = trigger.query;
        state.range = range;
        if (trigger.kind === 'file') {
            if (!state.fileAll || !state.fileAll.length) loadFiles(state.path || '.');
            else applyFilter();
        } else {
            setItems(slashItems(trigger.query));
        }
    }

    function filterFiles() {
        const q = (state.query || '').toLowerCase();
        if (!q) return state.fileAll || [];
        return (state.fileAll || []).filter(item => String(item.label).toLowerCase().includes(q));
    }

    function applyFilter() {
        if (state.mode === 'file') {
            state.items = filterFiles();
            state.index = 0;
            render();
        } else {
            setItems(slashItems(state.query));
        }
    }

    function onInput() {
        if (!input) return;
        const info = caretInfo();
        if (!info) { close(); return; }
        const trigger = triggerOf(info.text);
        if (!trigger) { close(); return; }
        const kind = trigger.kind === 'file' ? 'file' : 'slash';
        if (state.open && state.mode === kind) {
            state.query = trigger.query;
            state.range = info.range;
            applyFilter();
            return;
        }
        openFor(trigger, info.range);
    }

    function onKeydown(event) {
        if (!state.open) return;
        if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            close();
            return;
        }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            if (!state.items.length) return;
            event.preventDefault();
            const step = event.key === 'ArrowDown' ? 1 : -1;
            state.index = (state.index + step + state.items.length) % state.items.length;
            render();
            return;
        }
        if (event.key === 'Enter' || event.key === 'Tab') {
            if (!state.items.length) return;
            // Enter 在输入框里本来是发送，这里先吃掉，避免误发
            event.preventDefault();
            event.stopPropagation();
            choose(state.index);
        }
    }

    function attach() {
        const node = document.getElementById('prompt');
        if (!node) return false;
        input = node;
        input.setAttribute('aria-autocomplete', 'list');
        input.addEventListener('input', event => {
            if (event.isComposing) return;
            onInput();
        });
        input.addEventListener('keydown', onKeydown, true);
        input.addEventListener('blur', () => setTimeout(close, 120));
        document.addEventListener('mousedown', event => {
            if (state.open && !menu?.contains(event.target)) close();
        });
        return true;
    }

    function start() {
        if (attach()) return;
        timer = setInterval(() => {
            if (attach()) {
                clearInterval(timer);
                timer = null;
            }
        }, 500);
        setTimeout(() => { if (timer) { clearInterval(timer); timer = null; } }, 20000);
    }

    window.ComposerAssist = { open: () => state.open, close };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once: true});
    else start();
})();
