/* 对话页「桌面控制」开关：打开后这一轮才让 AI 截屏、移鼠标、按键。
 * 状态记在 localStorage，默认关；开着时输入区上方常驻一条警示，关掉立刻撤掉。 */
(() => {
    'use strict';

    const KEY = 'xy_desk_control';
    const read = () => { try { return localStorage.getItem(KEY) === '1'; } catch (error) { return false; } };
    let on = read();

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'deskControlBtn';
    btn.className = 'desk-ctl-btn';
    btn.setAttribute('aria-pressed', 'false');
    btn.title = '让 AI 操作本机：截屏、移动鼠标、按键。只在开关打开时生效';
    btn.innerHTML = '<span class="desk-ctl-dot" aria-hidden="true"></span><span class="desk-ctl-label">桌面控制</span>';

    const bar = document.createElement('div');
    bar.id = 'deskControlBar';
    bar.className = 'desk-ctl-bar';
    bar.hidden = true;
    bar.innerHTML = '<span class="desk-ctl-bar-title">桌面控制已开启</span>'
        + '<span class="desk-ctl-bar-text">AI 可以截屏、移动鼠标、点击和输入。用完请关掉，别让它在你没看着的时候乱点。</span>'
        + '<button type="button" class="desk-ctl-off">关掉</button>';

    function paint() {
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
        btn.classList.toggle('is-on', on);
        btn.querySelector('.desk-ctl-label').textContent = on ? '桌面控制 开' : '桌面控制';
        bar.hidden = !on;
        document.body.classList.toggle('desk-ctl-on', on);
    }

    function set(next, persist = true) {
        on = !!next;
        if (persist) { try { localStorage.setItem(KEY, on ? '1' : '0'); } catch (error) { /* 隐私模式忽略 */ } }
        paint();
        return on;
    }

    btn.addEventListener('click', () => set(!on));
    bar.querySelector('.desk-ctl-off').addEventListener('click', () => set(false));

    function mount() {
        if (!document.getElementById('deskControlBtn')) {
            const row = document.querySelector('#generationComposer .prompt-row');
            if (row) {
                row.appendChild(btn);
            } else {
                const composer = document.getElementById('generationComposer');
                if (composer) composer.parentElement.insertBefore(btn, composer);
                else document.body.appendChild(btn);
            }
        }
        if (!document.getElementById('deskControlBar')) {
            const composer = document.getElementById('generationComposer');
            if (composer && composer.parentElement) composer.parentElement.insertBefore(bar, composer);
            else document.body.appendChild(bar);
        }
        paint();
    }

    mount();
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, { once: true });

    window.DeskControl = { armed: () => on, set, toggle: () => set(!on) };
})();
