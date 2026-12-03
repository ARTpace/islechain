/* 工作台对话的斜杠命令预检：识别 /files、/browse、/ask|/plan|/execute|/verify。
 * 只做解析与提示，不改发送流程；只有格式错误时拦下 Enter，避免把必然 422 的请求发出去。 */
(() => {
    'use strict';

    if (document.getElementById('quickToolbar')) return;   // 画布有自己的输入区与命令解析
    const promptEl = document.getElementById('prompt');
    if (!promptEl) return;

    const MAX_FILES = 8;
    const MODES = new Set(['ask', 'plan', 'execute', 'verify']);
    let bar = null, lastText = '';

    function textOf(el) {
        const direct = typeof el.value === 'string' ? el.value : '';
        return (direct || el.innerText || el.textContent || '');
    }

    function parseFiles(input) {
        const lines = input.split(/\r?\n/);
        const first = lines[0] || '';
        const head = /^\/files\s+"([^"]+)"\s*$/.exec(first);
        const body = lines.slice(2).join('\n').trim();
        let names = null;
        try { names = JSON.parse(lines[1] || ''); } catch (error) { names = null; }
        if (!head) {
            // 工作台的输入框回车即发送、Shift+Enter 补不了换行，所以额外支持单行写法：
            //   /files "H:\项目\docs" 报告.md, 方案.md | 用一句话总结
            const compact = /^\/files\s+"([^"]+)"\s+(.+?)\s*\|\s*([\s\S]+)$/.exec(input.trim());
            if (!compact) return {ok: false, reason: '写成 /files "绝对路径" 文件1.md, 文件2.md | 任务（也可粘贴三行格式）'};
            const picked = compact[2].split(/[,，\s]+/).filter(Boolean);
            const task = compact[3].trim();
            if (!picked.length) return {ok: false, reason: '至少写一个文件名'};
            if (picked.length > MAX_FILES) return {ok: false, reason: `一次最多 ${MAX_FILES} 个文件`};
            if (!picked.every(name => !/[\\/]/.test(name))) return {ok: false, reason: '文件名不能带路径分隔符'};
            if (!task) return {ok: false, reason: '竖线后面写任务'};
            return withDirectoryCheck(compact[1], picked, task, true);
        }
        if (!Array.isArray(names) || !names.length) return {ok: false, reason: '第二行要是文件名数组，例如 ["报告.md"]'};
        if (names.length > MAX_FILES) return {ok: false, reason: `一次最多 ${MAX_FILES} 个文件`};
        if (!names.every(name => typeof name === 'string' && name.trim() && !/[\\/]/.test(name))) {
            return {ok: false, reason: '文件名只能是目录里的文件名，不能带路径分隔符'};
        }
        if (!body) return {ok: false, reason: '第三行写任务，例如「总结这几份文档的要点」'};
        return withDirectoryCheck(head[1], names, body, false);
    }

    // 后端只接受本机绝对路径（core/party_files.py:folder），相对路径一定被拒
    function withDirectoryCheck(directory, names, task, expanded) {
        const absolute = /^[a-zA-Z]:[\\/]/.test(directory) || /^\\\\/.test(directory) || directory.startsWith('/');
        if (!absolute) {
            return {ok: false, reason: `目录要写本机绝对路径，例如 H:\\AI-Tools\\islechain\\docs（现在是「${directory}」）`};
        }
        return {ok: true, directory, names, task, expanded};
    }

    function parseBrowse(input) {
        const lines = input.split(/\r?\n/);
        let head = lines[0].slice('/browse'.length).trim();
        let body = lines.slice(1).join('\n').trim();
        if (!body) {
            // 同样支持单行：/browse https://a https://b | 任务
            const compact = /^(.*?)\s*\|\s*([\s\S]+)$/.exec(head);
            if (!compact) return {ok: false, reason: '写成 /browse https://… | 任务（也可两行格式）'};
            head = compact[1].trim();
            body = compact[2].trim();
        }
        const urls = head.split(/\s+/).filter(Boolean);
        if (!urls.length) return {ok: false, reason: '至少给一个 https 网页地址'};
        if (urls.length > MAX_FILES) return {ok: false, reason: `一次最多 ${MAX_FILES} 个网页`};
        if (!urls.every(url => /^https:\/\//i.test(url))) return {ok: false, reason: '只支持 https 地址，不能带登录信息'};
        if (!body) return {ok: false, reason: '竖线后面写任务，例如「总结这一页的要点」'};
        return {ok: true, urls, task: body, expanded: lines.length < 2};
    }

    function analyze(input) {
        const value = input.trim();
        if (!value.startsWith('/')) return null;
        const command = /^\/([a-z-]+)/i.exec(value)?.[1]?.toLowerCase() || '';
        if (command === 'files') return {kind: 'files', ...parseFiles(value)};
        if (command === 'browse') return {kind: 'browse', ...parseBrowse(value)};
        if (MODES.has(command)) return {kind: 'mode', mode: command};
        return {kind: 'unknown', command};
    }

    function build() {
        bar = document.createElement('div');
        bar.id = 'chatCmdBar';
        bar.className = 'chat-cmd-bar';
        bar.hidden = true;
        document.body.append(bar);   // 输入区有 overflow 裁剪，只能挂到 body 上用 fixed 定位
        window.addEventListener('resize', place, {passive: true});
        document.addEventListener('scroll', place, {passive: true, capture: true});
        if (window.ResizeObserver) new ResizeObserver(place).observe(promptEl);
    }

    function place() {
        if (!bar || bar.hidden) return;
        const rect = promptEl.getBoundingClientRect();
        bar.style.left = Math.round(rect.left) + 'px';
        bar.style.width = Math.round(Math.min(rect.width, 760)) + 'px';
        const height = bar.getBoundingClientRect().height || 36;   // 先定宽再量高，换行后的真实高度才准
        bar.style.top = Math.round(Math.max(8, rect.top - height - 10)) + 'px';
    }

    let trackId = 0;

    // 输入区会随内容上下浮动，用逐帧跟随代替一次性算坐标
    function track() {
        trackId = 0;
        if (!bar || bar.hidden) return;
        place();
        trackId = requestAnimationFrame(track);
    }

    function render(state) {
        if (!bar) return;
        if (!state) {
            bar.hidden = true;
            if (trackId) cancelAnimationFrame(trackId), trackId = 0;
            return;
        }
        bar.hidden = false;
        bar.dataset.cmdState = 'ok';
        const parts = [];
        if (state.kind === 'files') {
            if (!state.ok) {
                bar.dataset.cmdState = 'error';
                bar.innerHTML = `<span class="chat-cmd-tag">/files</span><span class="chat-cmd-msg">${escapeText(state.reason)}</span>`;
            } else {
                parts.push(`<span class="chat-cmd-tag">/files</span>`);
                parts.push(`<span class="chat-cmd-msg">只读读取 <b>${escapeText(state.directory)}</b> 下的 ${state.names.length} 个文件：${escapeText(state.names.join('、')).slice(0, 90)}；任务 ${state.task.length} 字</span>`);
                parts.push(`<span class="chat-cmd-note">${state.expanded ? '回车自动展开成三行协议 · ' : ''}写回与移动需要审批</span>`);
                bar.innerHTML = parts.join('');
            }
        } else if (state.kind === 'browse') {
            if (!state.ok) {
                bar.dataset.cmdState = 'error';
                bar.innerHTML = `<span class="chat-cmd-tag">/browse</span><span class="chat-cmd-msg">${escapeText(state.reason)}</span>`;
            } else {
                bar.dataset.cmdState = 'ok';
                bar.innerHTML = `<span class="chat-cmd-tag">/browse</span>`
                    + `<span class="chat-cmd-msg">只读抓取 ${state.urls.length} 个网页：${escapeText(state.urls.join('、')).slice(0, 100)}；任务 ${state.task.length} 字</span>`
                    + `<span class="chat-cmd-note">${state.expanded ? '回车自动展开成两行协议 · ' : ''}页面正文只作资料</span>`;
            }
        } else if (state.kind === 'mode') {
            bar.dataset.cmdState = 'ok';
            const map = {ask: '只回答，不执行工具', plan: '先出方案，不直接改', execute: '允许执行工具与改动', verify: '只做核对与验证'};
            bar.innerHTML = `<span class="chat-cmd-tag">/${state.mode}</span><span class="chat-cmd-msg">本次按「${map[state.mode]}」模式发送</span>`;
        } else {
            bar.dataset.cmdState = 'warn';
            bar.innerHTML = `<span class="chat-cmd-tag">/${escapeText(state.command)}</span>`
                + '<span class="chat-cmd-msg">可用命令：/files "绝对路径" 文件1.md, 文件2.md | 任务；'
                + '/browse https://… | 任务；/ask /plan /execute /verify 切换本轮模式。</span>';
        }
        place();
        if (!trackId) trackId = requestAnimationFrame(track);
    }

    function escapeText(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function inspect() {
        const text = textOf(promptEl);
        if (text === lastText) return;
        lastText = text;
        render(analyze(text));
    }

    document.addEventListener('input', event => {
        if (event.target !== promptEl && !promptEl.contains(event.target)) return;
        inspect();
    }, true);

    // 格式错误直接拦下：后端一定会 422，没必要让用户等一轮失败
    document.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
        if (event.target !== promptEl && !promptEl.contains(event.target)) return;
        const state = analyze(textOf(promptEl));
        if (!state || (state.kind !== 'files' && state.kind !== 'browse')) return;
        if (state.ok && state.expanded) {
            // 后端只认多行协议：单行写法展开后交回原来的发送流程（本监听在捕获阶段，先于发送监听执行）
            const expanded = state.kind === 'files'
                ? '/files "' + state.directory + '"\n' + JSON.stringify(state.names) + '\n' + state.task
                : '/browse ' + state.urls.join(' ') + '\n' + state.task;
            promptEl.value = expanded;
            promptEl.dispatchEvent(new Event('input', {bubbles: true}));
            lastText = expanded;
            return;
        }
        if (!state.ok) {
            event.preventDefault();
            event.stopImmediatePropagation();
            render(state);
        }
    }, true);

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build, {once: true});
    else build();

    // 发送后代码会把输入框清空、编辑消息时会把历史文本塞回来，都不是用户键入，也要跟着更新
    new MutationObserver(inspect).observe(promptEl, {childList: true, characterData: true, subtree: true});
})();
