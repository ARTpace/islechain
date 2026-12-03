/* 对话外壳：画布页与生成工作台共用同一组入口（通知 / 计划 / 用量）的挂载点。
 * 页面只需要提供 #quickToolbar .toolbar-fixed 或 #chatTopbar 之一，入口模块自己选宿主。 */
(() => {
    'use strict';

    function host() {
        const toolbar = document.querySelector('#quickToolbar .toolbar-fixed');
        if (toolbar) return {el: toolbar, cls: 'tool-btn', prepend: true};
        const bar = document.querySelector('#chatTopbar');
        if (bar) return {el: bar, cls: 'chat-top-btn chat-icon-btn', prepend: false};
        return null;
    }

    function mount(button) {
        const target = host();
        if (!target) return false;
        target.cls.split(' ').forEach(name => button.classList.add(name));
        if (target.prepend) target.el.prepend(button);
        else target.el.append(button);
        return true;
    }

    window.ChatShell = {host, mount};
})();
