/* 输入区「+」工具菜单（2026-12-03）
   按 ChatGPT / Claude 的做法：输入框那一行只留 附件、角色、参数、模型、发送；
   提示词库 / 参考图 / 桌面控制 这类低频或开关型能力收进一个「+」里，避免窄屏挤满一排。
   按钮本身只是搬家，事件、aria-pressed、图标全部保留。 */
(() => {
    'use strict';

    const ROW = '#generationComposer .prompt-row';
    const MOVE = [
        { id: 'promptPickerBtn', label: '提示词库', hint: '风格 / 画师 / 角色 / 姿势' },
        { id: 'refImageBtn', label: '添加文件', hint: '图片 / PDF / Word / Excel / PPT / 文本' },
        { id: 'deskControlBtn', label: '桌面控制', hint: '截屏 / 点击 / 输入（需完全访问）' }
    ];
    let btn = null;
    let panel = null;
    let open = false;

    function row() {
        return document.querySelector(ROW);
    }

    function ensureButton() {
        const host = row();
        if (!host) return null;
        if (btn && document.body.contains(btn)) return btn;
        btn = document.getElementById('composerMoreBtn');
        if (!btn) {
            btn = document.createElement('button');
            btn.type = 'button';
            btn.id = 'composerMoreBtn';
            btn.className = 'anima-ctrl composer-more-btn';
            btn.title = '更多工具（提示词 / 参考图 / 桌面控制）';
            btn.setAttribute('aria-label', '更多工具');
            btn.setAttribute('aria-haspopup', 'menu');
            btn.setAttribute('aria-expanded', 'false');
            btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"'
                + ' stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';
            btn.addEventListener('click', event => {
                event.stopPropagation();
                toggle();
            });
        }
        host.prepend(btn);
        return btn;
    }

    function ensurePanel() {
        if (panel && document.body.contains(panel)) return panel;
        panel = document.createElement('div');
        panel.id = 'composerMorePanel';
        panel.className = 'ccm-panel';
        panel.setAttribute('role', 'menu');
        panel.hidden = true;
        panel.addEventListener('click', event => event.stopPropagation());
        document.body.appendChild(panel);
        return panel;
    }

    function absorb(item) {
        const node = document.getElementById(item.id);
        if (!node || node.dataset.ccmMoved === '1') return false;
        const host = ensurePanel();
        const line = document.createElement('div');
        line.className = 'ccm-row';
        line.dataset.ccmFor = item.id;
        line.setAttribute('role', 'menuitem');
        node.classList.add('ccm-icon');
        if ((node.innerText || '').trim()) node.classList.add('ccm-text-hidden');
        const text = document.createElement('span');
        text.className = 'ccm-text';
        text.innerHTML = `<span class="ccm-label">${item.label}</span><span class="ccm-hint">${item.hint}</span>`;
        line.append(node, text);
        line.addEventListener('click', event => {
            if (event.target.closest('button')) return;
            node.click();
            close();
        });
        host.appendChild(line);
        node.dataset.ccmMoved = '1';
        syncState();
        return true;
    }

    /** 桌面控制是开关：搬进来后把状态写到行尾，别让用户点开才知道 */
    function syncState() {
        if (!panel) return;
        panel.querySelectorAll('.ccm-row').forEach(line => {
            const node = line.querySelector('button');
            let flag = line.querySelector('.ccm-state');
            if (!node || node.getAttribute('aria-pressed') !== 'true') {
                if (flag) flag.remove();
                line.classList.remove('is-on');
                return;
            }
            line.classList.add('is-on');
            if (!flag) {
                flag = document.createElement('span');
                flag.className = 'ccm-state';
                line.appendChild(flag);
            }
            flag.textContent = '已开启';
        });
    }

    function place() {
        if (!btn || !panel) return;
        const rect = btn.getBoundingClientRect();
        panel.style.left = Math.round(Math.max(12, Math.min(rect.left, window.innerWidth - 300))) + 'px';
        panel.style.bottom = Math.round(window.innerHeight - rect.top + 8) + 'px';
        panel.style.top = 'auto';
    }

    function toggle() { open ? close() : show(); }

    function show() {
        if (!panel) return;
        sweep();
        place();
        panel.hidden = false;
        open = true;
        if (btn) btn.setAttribute('aria-expanded', 'true');
    }

    function close() {
        if (!panel) return;
        panel.hidden = true;
        open = false;
        if (btn) btn.setAttribute('aria-expanded', 'false');
    }

    function sweep() {
        if (!row()) return;
        ensureButton();
        ensurePanel();
        MOVE.forEach(absorb);
        syncState();
    }

    function start() {
        sweep();
        setInterval(sweep, 1500); // 桌面控制等按钮是异步注入的
        document.addEventListener('click', close);
        document.addEventListener('keydown', event => { if (event.key === 'Escape') close(); });
        window.addEventListener('resize', () => { if (open) place(); });
    }

    window.ComposerMore = { refresh: sweep, close };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
})();
