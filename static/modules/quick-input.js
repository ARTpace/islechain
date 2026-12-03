/* 全局快捷键唤起输入框：Alt+Space（浏览器里没法做系统级热键，只能在页面内生效）。
   Esc 从输入框退出，把焦点还给定格前的元素。 */
(() => {
    'use strict';

    const HINT = '已聚焦输入框 · Esc 退出';

    function composer() {
        return document.querySelector('#prompt[contenteditable="true"]')
            || document.querySelector('#prompt')
            || document.querySelector('textarea[name="prompt"]');
    }

    function toast(text) {
        let box = document.querySelector('[data-quick-input-toast]');
        if (!box) {
            box = document.createElement('div');
            box.dataset.quickInputToast = '1';
            box.style.cssText = 'position:fixed;left:50%;bottom:88px;transform:translateX(-50%);'
                + 'padding:6px 14px;border-radius:999px;background:rgba(0,0,0,.62);color:#e6e9f0;'
                + 'font-size:12px;z-index:200;pointer-events:none;transition:opacity .15s ease';
            document.body.append(box);
        }
        box.textContent = text;
        box.style.opacity = '1';
        clearTimeout(toast.timer);
        toast.timer = setTimeout(() => { box.style.opacity = '0'; }, 1800);
    }

    let previous = null;

    document.addEventListener('keydown', event => {
        if (event.altKey && event.code === 'Space') {
            const target = composer();
            if (!target) return;
            event.preventDefault();
            previous = document.activeElement;
            target.focus();
            toast(HINT);
            return;
        }
        if (event.key === 'Escape' && document.activeElement
            && document.activeElement.id === 'prompt' && previous && previous.focus) {
            previous.focus();
            previous = null;
        }
    }, true);

    window.QuickInput = { focus: () => { const target = composer(); if (target) target.focus(); } };
})();
