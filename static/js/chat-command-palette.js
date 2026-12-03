/* 命令面板（⌘K / Ctrl+K，2026-12-03）
   学 Linear / Raycast：所有低频入口都进一个能搜的浮层，顶栏和输入区就不用为它们留位置。
   命令只是「点一下原来的按钮」，不重写任何业务逻辑。 */
(() => {
    'use strict';

    const COMMANDS = [
        { id: 'new-chat', label: '新建对话', hint: '开一个新会话', keys: 'xinduihua new', run: () => click('#chatNewBtn') },
        { id: 'history', label: '对话历史', hint: '切换会话', keys: 'lishi history', run: () => click('#chatHistoryBtn') },
        { id: 'find', label: '在对话中查找', hint: '搜索当前会话内容', keys: 'chazhao find', run: () => click('[data-chat-find]') },
        { id: 'files', label: '工作区文件', hint: '浏览 / 打开项目文件', keys: 'wenjian files', run: () => click('#deskFilesBtn') },
        { id: 'gallery', label: '生成图', hint: '打开生成结果', keys: 'shengchengtu gallery', run: () => click('#chatGalleryBtn') },
        { id: 'notify', label: '通知', hint: '系统通知中心', keys: 'tongzhi notify', run: () => click('#notifyBtn') },
        { id: 'schedule', label: '计划任务', hint: '定时任务与提醒', keys: 'jihua schedule cron', run: () => click('#scheduleBtn') },
        { id: 'usage', label: '用量账本', hint: 'token 与费用', keys: 'yongliang usage cost', run: () => click('#usageBtn') },
        { id: 'compact', label: '压缩上下文', hint: '把较早对话压成摘要', keys: 'yasuo compact context', run: () => window.ChatContext && window.ChatContext.compact() },
        { id: 'context', label: '上下文占用', hint: 'token / 窗口 / 摘要', keys: 'shangxiawen context tokens', run: () => click('#chatContextBtn') },
        { id: 'channels', label: '通道会话', hint: 'Telegram 等外部渠道', keys: 'tongdao channels telegram', run: () => click('#channelsBtn') },
        { id: 'pair', label: '手机配对', hint: '用配对码在手机上继续', keys: 'shouji pair phone', run: () => click('#pairBtn') },
        { id: 'undo', label: '撤销 AI 的文件改动', hint: '回滚 agent 写入', keys: 'chexiao undo', run: () => click('#chatUndoBtn') },
        { id: 'plugins', label: '插件市场', hint: '安装 / 启停插件', keys: 'chajian plugins market', run: () => click('#pluginBtn') },
        { id: 'prompts', label: '提示词库', hint: '风格 / 画师 / 角色 / 姿势', keys: 'tishici prompt', run: () => click('#promptPickerBtn') },
        { id: 'ref', label: '添加参考图', hint: '图片参考与图生图', keys: 'cankaotu image ref', run: () => click('#refImageBtn') },
        { id: 'desk', label: '桌面控制（开关）', hint: '截屏 / 点击 / 输入', keys: 'zhuomian desktop control', run: () => click('#deskControlBtn') },
        { id: 'clear-prompt', label: '清空输入框', hint: '只清空正在写的这段', keys: 'qingkong clear', run: () => { if (window.clearPrompt) window.clearPrompt(); } },
        { id: 'slash-files', label: '/files 引用文件', hint: '在输入框插入文件引用', keys: 'files yinyong', run: () => insert('/files') },
        { id: 'slash-clear', label: '/clear 清空上下文', hint: '开新会话并清空记忆上下文', keys: 'clear qingkong', run: () => insert('/clear') },
        { id: 'slash-new', label: '/new 新建会话', hint: '同新建对话', keys: 'new xinjian', run: () => insert('/new') }
    ];

    let mask = null;
    let input = null;
    let list = null;
    let active = 0;
    let filtered = COMMANDS.slice();

    function click(selector) {
        const el = document.querySelector(selector);
        if (el) el.click();
    }

    function insert(text) {
        const prompt = document.getElementById('prompt');
        if (!prompt) return;
        prompt.focus();
        document.execCommand && document.execCommand('insertText', false, text + ' ');
        prompt.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function ensure() {
        if (mask) return;
        mask = document.createElement('div');
        mask.id = 'chatPalette';
        mask.className = 'cp-mask';
        mask.hidden = true;
        mask.innerHTML = `
            <div class="cp-box" role="dialog" aria-modal="true" aria-label="命令面板">
                <div class="cp-head">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                         stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
                    <input id="chatPaletteInput" type="text" autocomplete="off" spellcheck="false"
                           placeholder="搜索命令：新建、文件、用量、通道、插件…" aria-label="搜索命令">
                    <kbd>Esc</kbd>
                </div>
                <div class="cp-list" id="chatPaletteList" role="listbox"></div>
                <div class="cp-foot"><span><kbd>↑</kbd><kbd>↓</kbd> 选择</span><span><kbd>Enter</kbd> 执行</span>
                    <span class="cp-brand">⌘K</span></div>
            </div>`;
        document.body.appendChild(mask);
        input = mask.querySelector('#chatPaletteInput');
        list = mask.querySelector('#chatPaletteList');
        input.addEventListener('input', () => render(input.value));
        mask.addEventListener('mousedown', event => { if (event.target === mask) close(); });
    }

    function score(cmd, query) {
        if (!query) return 1;
        const q = query.toLowerCase();
        const hay = (cmd.label + ' ' + cmd.hint + ' ' + cmd.keys).toLowerCase();
        if (hay.indexOf(q) >= 0) return 3 - hay.indexOf(q) / 100;
        // 允许跳字匹配：输入 "tjsc" 也能命中「提示词」
        let index = 0;
        for (const ch of q) {
            index = hay.indexOf(ch, index);
            if (index < 0) return 0;
            index += 1;
        }
        return 1;
    }

    function render(query) {
        filtered = COMMANDS
            .map(cmd => ({ cmd, s: score(cmd, (query || '').trim()) }))
            .filter(row => row.s > 0)
            .sort((a, b) => b.s - a.s)
            .map(row => row.cmd);
        active = 0;
        if (!filtered.length) {
            list.innerHTML = '<div class="cp-empty">没有匹配的命令</div>';
            return;
        }
        list.innerHTML = filtered.map((cmd, index) => `
            <div class="cp-item${index === 0 ? ' is-on' : ''}" role="option" data-cp-index="${index}"
                 aria-selected="${index === 0}">
                <span class="cp-label">${cmd.label}</span>
                <span class="cp-hint">${cmd.hint}</span>
            </div>`).join('');
    }

    function move(step) {
        if (!filtered.length) return;
        active = (active + step + filtered.length) % filtered.length;
        list.querySelectorAll('.cp-item').forEach((node, index) => {
            node.classList.toggle('is-on', index === active);
            node.setAttribute('aria-selected', String(index === active));
        });
        const node = list.querySelectorAll('.cp-item')[active];
        if (node) node.scrollIntoView({ block: 'nearest' });
    }

    function run(index) {
        const cmd = filtered[index];
        if (!cmd) return;
        close();
        setTimeout(() => cmd.run(), 30);
    }

    function open() {
        ensure();
        mask.hidden = false;
        input.value = '';
        render('');
        setTimeout(() => input.focus(), 20);
    }

    function close() {
        if (!mask) return;
        mask.hidden = true;
    }

    function isOpen() {
        return !!mask && !mask.hidden;
    }

    function start() {
        ensure();
        list.addEventListener('click', event => {
            const item = event.target.closest('[data-cp-index]');
            if (item) run(Number(item.dataset.cpIndex));
        });
        document.addEventListener('keydown', event => {
            const key = event.key.toLowerCase();
            if ((event.metaKey || event.ctrlKey) && key === 'k') {
                event.preventDefault();
                isOpen() ? close() : open();
                return;
            }
            if (!isOpen()) return;
            if (event.key === 'Escape') { event.preventDefault(); close(); }
            else if (event.key === 'ArrowDown') { event.preventDefault(); move(1); }
            else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1); }
            else if (event.key === 'Enter') { event.preventDefault(); run(active); }
        });
    }

    window.ChatPalette = { open, close, isOpen, commands: () => COMMANDS.slice() };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
})();
