/* 首次使用引导：三步说明「选角色 → 说需求 → 产物在哪」。
   只在第一次打开对话页时弹一次，localStorage 记版本号；跳过也算看过。 */
(() => {
    'use strict';

    const KEY = 'xy_onboarding_v1';
    const STEPS = [
        {title: '选一个角色', body: '顶部角色选择器里挑人。每个角色有自己的说话方式、技能和记忆，记忆会存在它自己的文件夹里。'},
        {title: '说清楚要什么', body: '直接描述目标；需要参考图就拖进输入框，或者点回形针。输入 @ 可以点选工作区文件，输入 / 看命令。'},
        {title: '产物去哪儿了', body: '生成的图片在右侧画布，文件改动在顶栏「工作区文件」抽屉里，抽屉能直接编辑和拖放上传。'}
    ];

    function seen() {
        try { return localStorage.getItem(KEY) === '1'; } catch (error) { return true; }
    }

    function mark() {
        try { localStorage.setItem(KEY, '1'); } catch (error) {}
    }

    function build() {
        const mask = document.createElement('div');
        mask.className = 'ob-mask';
        mask.hidden = true;
        mask.innerHTML = `
            <section class="ob-card" role="dialog" aria-modal="true" aria-labelledby="obTitle">
                <header class="ob-head"><span class="ob-dots" data-ob-dots></span>
                    <button type="button" class="ob-skip" data-ob-skip>跳过</button></header>
                <h2 id="obTitle" data-ob-title></h2>
                <p class="ob-body" data-ob-body></p>
                <footer class="ob-foot">
                    <button type="button" class="ob-ghost" data-ob-prev>上一步</button>
                    <button type="button" class="ob-primary" data-ob-next>下一步</button>
                </footer>
            </section>`;
        document.body.append(mask);
        return mask;
    }

    function start(force) {
        if (!force && seen()) return;
        const mask = build();
        let index = 0;
        const paint = () => {
            const step = STEPS[index];
            mask.querySelector('[data-ob-title]').textContent = step.title;
            mask.querySelector('[data-ob-body]').textContent = step.body;
            mask.querySelector('[data-ob-dots]').innerHTML = STEPS
                .map((_, i) => `<i class="${i === index ? 'is-on' : ''}"></i>`).join('');
            mask.querySelector('[data-ob-prev]').hidden = index === 0;
            mask.querySelector('[data-ob-next]').textContent = index === STEPS.length - 1 ? '开始使用' : '下一步';
        };
        const finish = () => { mark(); mask.remove(); };
        mask.querySelector('[data-ob-prev]').onclick = () => { index = Math.max(0, index - 1); paint(); };
        mask.querySelector('[data-ob-next]').onclick = () => {
            if (index >= STEPS.length - 1) { finish(); return; }
            index += 1;
            paint();
        };
        mask.querySelector('[data-ob-skip]').onclick = finish;
        document.addEventListener('keydown', event => {
            if (event.key === 'Escape' && mask.isConnected) finish();
        }, true);
        paint();
        mask.hidden = false;
    }

    window.Onboarding = { start: () => start(true), reset: () => { try { localStorage.removeItem(KEY); } catch (error) {} } };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => start(false), { once: true });
    else setTimeout(() => start(false), 600);
})();
