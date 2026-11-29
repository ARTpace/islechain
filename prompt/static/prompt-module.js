/**
 * prompt-module.js — 智能提示词模块（合并版）
 *
 * 合并自：
 *   static/modules/smart-prompt.js      → SmartPrompt 生成组件
 *   static/app/smart-prompt-picker.js   → 预设选择器
 *   static/app/smart-prompt-manager.js  → 预设管理
 *   static/app/smart-prompt-picker.css
 *   static/app/smart-prompt-manager.css
 *
 * 完全向后兼容：所有旧全局函数/变量/对象均暴露在 window 上。
 * 用法与之前完全一致，无需修改任何 HTML 模板。
 */

(function() {
    'use strict';

    // =====================================================================
    //  0. 可配置 API 前缀（默认旧路由，切到新路由只需调用 pmConfig）
    // =====================================================================
    var pmApiPrefix = '/api/prompt-module';

    function pmApi(path) {
        // 返回完整 API URL，path 如 '/presets' 或 '/presets/xxx'
        return pmApiPrefix + path;
    }

    window.pmConfig = function(opts) {
        if (opts && opts.apiPrefix) {
            pmApiPrefix = opts.apiPrefix.replace(/\/$/, '');
        }
    };

    // =====================================================================
    //  1. CSS — 内联，避免 link 标签加载延迟
    // =====================================================================

    function injectStyles() {
        if (document.getElementById('prompt-module-styles')) return;
        const style = document.createElement('style');
        style.id = 'prompt-module-styles';
        style.textContent = [
            /* ---- smart-prompt.js 的按钮样式 ---- */
            '@keyframes sp-long-press-pulse {',
            '0% { transform: scale(1); }',
            '40% { transform: scale(1.06); box-shadow: 0 0 0 4px color-mix(in srgb, var(--ui-accent, #00f0ff) 20%, transparent); }',
            '70% { transform: scale(1.03); box-shadow: 0 0 0 8px color-mix(in srgb, var(--ui-accent, #00f0ff) 10%, transparent); }',
            '100% { transform: scale(1.1); box-shadow: 0 0 0 12px color-mix(in srgb, var(--ui-accent, #00f0ff) 0%, transparent); }',
            '}',
            '.sp-long-press-active {',
            '    animation: sp-long-press-pulse 0.45s ease-in-out infinite alternate !important;',
            '    position: relative; overflow: visible;',
            '}',
            '.sp-long-press-active::after {',
            '    content: \'\'; position: absolute; inset: -3px; border-radius: 12px;',
            '    border: 2px solid color-mix(in srgb, var(--ui-accent, #00f0ff) 35%, transparent);',
            '    animation: sp-long-press-pulse 0.55s ease-out infinite;',
            '    pointer-events: none;',
            '}',
            '.smart-prompt-btn {',
            '    display: inline-flex; align-items: center; gap: 6px;',
            '    height: 32px; padding: 0 14px; border-radius: 10px;',
            '    font-size: 11px; font-weight: 700; cursor: pointer;',
            '    background: rgba(0,0,0,0.06); color: #0b0b0a;',
            '    border: 1px solid rgba(0,0,0,0.1);',
            '    transition: all 0.2s; white-space: nowrap; flex-shrink: 0;',
            '}',
            '.smart-prompt-btn:hover {',
            '    background: rgba(0,0,0,0.1); transform: translateY(-1px);',
            '    box-shadow: 0 4px 12px rgba(0,0,0,0.08);',
            '}',
            '.smart-prompt-btn:disabled {',
            '    opacity: 0.5; cursor: not-allowed; transform: none; box-shadow: none;',
            '}',
            'body.studio-theme-dark .smart-prompt-btn,',
            'body.theme-dark .smart-prompt-btn {',
            '    background: color-mix(in srgb, var(--ui-accent, #00f0ff) 10%, transparent); color: var(--ui-accent, #00f0ff);',
            '    border-color: color-mix(in srgb, var(--ui-accent, #00f0ff) 20%, transparent);',
            '}',
            'body.studio-theme-dark .smart-prompt-btn:hover,',
            'body.theme-dark .smart-prompt-btn:hover {',
            '    background: color-mix(in srgb, var(--ui-accent, #00f0ff) 18%, transparent);',
            '    box-shadow: 0 4px 12px color-mix(in srgb, var(--ui-accent, #00f0ff) 15%, transparent);',
            '}',
            '.smart-prompt-btn .sp-switch { width: 28px; height: 16px; border-radius: 99px; background: rgba(255,255,255,0.16); position: relative; flex: none; }',
            '.smart-prompt-btn .sp-switch i { position: absolute; top: 2px; left: 2px; width: 12px; height: 12px; border-radius: 50%; background: #a8a69e; transition: left .15s ease; }',
            '.smart-prompt-btn.is-on { background: color-mix(in srgb, var(--ui-accent, #00f0ff) 22%, transparent); color: var(--ui-accent, #00f0ff); border-color: var(--ui-accent, #00f0ff); }',
            '.smart-prompt-btn.is-on .sp-switch { background: var(--ui-accent, #00f0ff); }',
            '.smart-prompt-btn.is-on .sp-switch i { left: 14px; background: #0d0d0d; }',
            '#smartPromptContainer { position: relative; }',
            '.smart-prompt-btn .sp-ai-name { opacity: .72; font-weight: 800; }',
            '.smart-prompt-btn .btn-text { max-width: 140px; overflow: hidden; text-overflow: ellipsis; }',
            '.smart-prompt-btn.is-toggle { width: auto; height: 32px; padding: 0 10px 0 8px; gap: 6px; justify-content: center; }',
            '.smart-prompt-btn.is-toggle:hover { transform: none; }',
            '.smart-prompt-btn.is-toggle .btn-text { max-width: 120px; }',
            '.sp-bot { display: block; width: 20px; height: 20px; shape-rendering: crispEdges; image-rendering: pixelated; overflow: visible; }',
            '.sp-bot-hop { transform-box: fill-box; transform-origin: center bottom; animation: sp-bot-bob .7s steps(2, end) infinite; }',
            '.sp-bot-ant { transform-box: fill-box; animation: sp-bot-ping 1.4s steps(2, end) infinite; }',
            '.sp-bot-eyes { transform-box: fill-box; transform-origin: center; animation: sp-bot-blink 3.4s steps(1, end) infinite; }',
            '.sp-bot-foot { transform-box: fill-box; transform-origin: center bottom; }',
            '.smart-prompt-btn.is-toggle:hover .sp-bot-foot.l, .smart-prompt-btn.is-on .sp-bot-foot.l { animation: sp-bot-step .36s steps(2, end) infinite; }',
            '.smart-prompt-btn.is-toggle:hover .sp-bot-foot.r, .smart-prompt-btn.is-on .sp-bot-foot.r { animation: sp-bot-step .36s steps(2, end) infinite reverse; }',
            '.smart-prompt-btn.is-on .sp-bot-hop { animation-duration: .45s; }',
            '.smart-prompt-btn.is-on .sp-bot-ant { animation-duration: .6s; }',
            '@keyframes sp-bot-bob { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-2px); } }',
            '@keyframes sp-bot-ping { 0%, 100% { opacity: 1; } 50% { opacity: .2; } }',
            '@keyframes sp-bot-blink { 0%, 88%, 100% { transform: scaleY(1); } 92%, 96% { transform: scaleY(.15); } }',
            '@keyframes sp-bot-step { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-2px); } }',
            '@media (prefers-reduced-motion: reduce) { .sp-bot-hop, .sp-bot-ant, .sp-bot-eyes, .sp-bot-foot { animation: none !important; } }',
            '.sp-ai-drawer { position: fixed; z-index: 80; width: min(520px, calc(100vw - 24px)); max-height: min(680px, 84vh); overflow: hidden; padding: 8px; border-radius: 16px; border: 1px solid var(--ui-line, #343b4c); background: var(--ui-panel, #1c202a); box-shadow: 0 -16px 40px rgba(0,0,0,.35); transform-origin: bottom left; transform: translateY(8px) scaleY(.92); opacity: 0; pointer-events: none; transition: transform .18s ease, opacity .18s ease; display: flex; flex-direction: column; }',
            '.sp-ai-drawer.open { transform: none; opacity: 1; pointer-events: auto; }',
            '.sp-ai-drawer button { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 40px; margin: 0 0 6px; padding: 8px 12px; border-radius: 12px; border: 1px solid transparent; background: var(--ui-soft, rgba(127,127,127,.08)); color: var(--ui-text, #f6f6f4); font-size: 13px; font-weight: 700; text-align: left; cursor: pointer; }',
            '.sp-ai-drawer button:hover { border-color: var(--ui-line, #343b4c); }',
            '.sp-ai-drawer button span { color: var(--ui-muted, #9a998f); font-size: 11px; font-weight: 600; }',
            '.sp-ai-drawer button.is-on { border-color: var(--ui-accent, #00f0ff); background: color-mix(in srgb, var(--ui-accent, #00f0ff) 12%, transparent); color: var(--ui-accent, #00f0ff); }',
            '.sp-ai-drawer .sp-ai-head { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; flex: 0 0 auto; }',
            '.sp-ai-drawer .sp-ai-head .sp-ai-manage-icon { flex: 0 0 36px; width: 36px; min-height: 40px; margin: 0; padding: 0; justify-content: center; background: transparent; border: 1px solid var(--ui-line, #343b4c); color: var(--ui-muted, #9a998f); }',
            '.sp-ai-drawer .sp-ai-head .sp-ai-manage-icon:hover { color: var(--ui-accent, #00f0ff); border-color: color-mix(in srgb, var(--ui-accent, #00f0ff) 45%, transparent); }',
            '.sp-ai-drawer .sp-ai-head .sp-ai-manage-icon svg { width: 15px; height: 15px; }',
            // 角色对话时这段替换掉「选预设」的语义：设定在角色身上，这里只做说明，
            // 否则用户在这挑半天会发现对角色的对话根本不生效。
            // 角色条：和技能列表同屏，先点人再点风格。卡片沿用名册的小人形象，
            // 这里只借用渲染结果（PersonaLook.svg），不复刻名册的翻面卡。
            '.sp-ai-drawer .sp-ai-personas { flex: 0 0 auto; display: flex; gap: 6px; overflow-x: auto; overflow-y: hidden; padding: 2px 2px 6px; scrollbar-width: thin; }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona { flex: 0 0 66px; width: 66px; min-height: 0; margin: 0; padding: 5px 2px 6px; display: grid; justify-items: center; align-content: center; gap: 1px; border-radius: 12px; border: 1px solid transparent; background: var(--ui-soft, rgba(127,127,127,.08)); color: var(--ui-text, #f6f6f4); }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona:hover { border-color: var(--ui-line, #343b4c); }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona.is-on { border-color: var(--ui-accent, #00f0ff); background: color-mix(in srgb, var(--ui-accent, #00f0ff) 14%, transparent); }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona .sp-ai-persona-face { display: block; width: 44px; height: 42px; }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona .sp-ai-persona-face svg { width: 44px; height: 42px; display: block; image-rendering: pixelated; }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona .sp-ai-persona-face img { width: 44px; height: 44px; border-radius: 50%; object-fit: cover; display: block; }',
            '.sp-ai-drawer .sp-ai-personas .sp-ai-persona b { width: 62px; font-size: 10px; font-weight: 600; text-align: center; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }',
            '.sp-ai-drawer .sp-ai-persona-hint { flex: 0 0 auto; margin: 0 0 6px; font-size: 11px; color: var(--ui-muted, #9a998f); }',

        ].join('\n');
        document.head.appendChild(style);
    }

    // =====================================================================
    //  2. SmartPrompt — AI 生成按钮组件
    // =====================================================================
    var SmartPrompt = (function() {
        var DEFAULTS = {
            apiEndpoint: '/api/smart-prompt',   // 旧版兼容，实际使用时被 pmApi 覆盖
            buttonText: 'AI 生成',
            loadingText: '生成中...',
            placeholder: '请先输入中文描述',
            channel: 'api'   // [2026-07-28] 'api' | 'comfyui' (本地 ComfyUI 工作流)
        };
        var options = {};
        var btn = null;

        function isDarkTheme() {
            return document.body.classList.contains('studio-theme-dark') ||
                document.documentElement.classList.contains('studio-theme-dark') ||
                document.body.classList.contains('theme-dark') ||
                document.documentElement.classList.contains('theme-dark');
        }

        var drawer = null;
        var MANAGE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">'+'<path d="M4 6h10"/><path d="M18 6h2"/><circle cx="16" cy="6" r="2"/>'+'<path d="M4 12h4"/><path d="M12 12h8"/><circle cx="10" cy="12" r="2"/>'+'<path d="M4 18h10"/><path d="M18 18h2"/><circle cx="16" cy="18" r="2"/></svg>';


        function paintToggle() {
            if (!btn || !options.toggle) return;
            var personaId = String(window.chatActivePersonaId || '');
            var row = drawerPersonas.filter(function (item) { return item.id === personaId; })[0];
            var label = row ? (row.name || '角色技能') : '角色技能';
            btn.classList.toggle('is-on', !!personaId);
            btn.setAttribute('aria-pressed', personaId ? 'true' : 'false');
            var text = btn.querySelector('.btn-text');
            if (text) text.textContent = label;
            btn.title = personaId ? '角色「' + label + '」的技能装备' : '选择角色，查看技能装备';
            btn.setAttribute('aria-label', label);
        }

        function placeDrawer() {
            if (!drawer || !btn) return;
            var rect = btn.getBoundingClientRect();
            var width = Math.min(460, window.innerWidth - 24);
            var left = Math.max(12, Math.min(rect.left, window.innerWidth - width - 12));
            drawer.style.width = width + 'px';
            drawer.style.left = left + 'px';
            drawer.style.bottom = Math.max(8, window.innerHeight - rect.top + 8) + 'px';
        }

        var drawerHtml = '';
        // 角色条的数据源：抽屉自己拉一份名册摘要，不去读宿主页面的局部变量。
        var drawerPersonas = [];
        var drawerPersonasLoaded = false;
        var drawerPersonasLoading = false;
        // 角色技能装备面板：技能目录只拉一次，角色详情换人时才重拉。
        // 这两个请求失败不能影响抽屉其它部分，所以各自 try/catch 后照常渲染。
        var drawerSkills = [];
        var drawerSkillsLoaded = false;
        var drawerSkillsLoading = false;
        var drawerDetail = null;
        var drawerDetailId = '';
        var loadoutCategory = '';

        async function ensureDrawerPersonas(force) {
            // 没人接「点角色调谁」的钩子就别发这个请求：老页面不该多一次 404/401
            if (typeof window.chatPersonaSelect !== 'function') return drawerPersonas;
            if (drawerPersonasLoading || (drawerPersonasLoaded && !force)) return drawerPersonas;
            drawerPersonasLoading = true;
            try {
                var headers = {};
                if (typeof window.chatHeaders === 'function') headers = window.chatHeaders() || {};
                var res = await fetch('/api/packs/personas', { headers: headers });
                if (!res.ok) throw new Error('角色列表读取失败');
                var data = await res.json();
                drawerPersonas = (data.personas || data.items || []).filter(function (item) {
                    return item && item.id && !item.hidden;
                });
                drawerPersonasLoaded = true;
            } catch (e) {
                drawerPersonas = drawerPersonas || [];
            } finally {
                drawerPersonasLoading = false;
            }
            return drawerPersonas;
        }

        function drawerFetch(path) {
            var headers = {};
            if (typeof window.chatHeaders === 'function') headers = window.chatHeaders() || {};
            return fetch(path, { headers: headers });
        }

        async function ensureLoadoutData() {
            if (!window.PersonaSkillLoadout) return;
            if (!drawerSkillsLoading && !drawerSkillsLoaded) {
                drawerSkillsLoading = true;
                try {
                    var res = await drawerFetch('/api/packs/skills');
                    if (res.ok) {
                        drawerSkills = (await res.json()).items || [];
                        drawerSkillsLoaded = true;
                    }
                } catch (e) { /* 离线时退回原来的提示词列表 */ }
                finally { drawerSkillsLoading = false; }
            }
            var pid = String(window.chatActivePersonaId || '');
            if (pid && drawerDetailId !== pid) {
                try {
                    var detailRes = await drawerFetch('/api/packs/personas/' + encodeURIComponent(pid));
                    if (detailRes.ok) {
                        drawerDetail = await detailRes.json();
                        drawerDetailId = pid;
                    }
                } catch (e) { drawerDetail = null; }
            }
        }

        /* 装备一次技能：只改 skill_bindings，走 partial PUT，角色正文/形象一律不动。 */
        async function savePersonaBindings(bindings) {
            var pid = String(window.chatActivePersonaId || '');
            var row = drawerPersonas.filter(function (item) { return item.id === pid; })[0];
            if (!pid || !row) return;
            var body = { name: row.name || pid, skill_bindings: bindings };
            var headers = { 'Content-Type': 'application/json' };
            if (typeof window.chatHeaders === 'function') {
                Object.assign(headers, window.chatHeaders() || {});
            }
            var res = await fetch('/api/packs/personas/' + encodeURIComponent(pid), {
                method: 'PUT', headers: headers, body: JSON.stringify(body),
            });
            if (!res.ok) throw new Error('技能装配保存失败（' + res.status + '）');
            drawerDetail = await res.json();
            drawerDetailId = pid;
            renderDrawer();
        }

        function personaFace(persona) {
            var portrait = persona.avatar_style === 'portrait' && persona.thumbnail;
            if (portrait) return '<img src="' + escHtml(persona.thumbnail) + '" alt="" loading="lazy">';
            if (window.PersonaLook && persona.look) return window.PersonaLook.svg(persona.look);
            return '';
        }

        /* 角色条的渲染只有一个开关：宿主有没有告诉抽屉「点角色该调谁」。
           没接这个钩子的页面（老页面、litevideo）就不显示角色条，行为退回原样。
           拼装交给 modules/prompt-drawer-personas.js，那边有纯字符串测试。 */
        function personaStripHtml() {
            if (typeof window.chatPersonaSelect !== 'function') return '';
            if (!drawerPersonas || !drawerPersonas.length || !window.PromptDrawerPersonas) return '';
            return window.PromptDrawerPersonas.stripHtml(drawerPersonas, window.chatActivePersonaId, personaFace);
        }


        function renderDrawer() {
            if (!drawer) return;
            var activePersonaId = String(window.chatActivePersonaId || '');
            var ready = !!(activePersonaId && drawerDetail && drawerDetailId === activePersonaId
                && drawerSkillsLoaded && window.PersonaSkillLoadout);
            var html = '';
            if (ready) {
                var pinned = (drawerDetail.skill_bindings || []).filter(function(rule) {
                    return rule.mode === 'pin' && rule.enabled !== false;
                }).length;
                html += '<div class="sp-ai-head psl-head"><span class="psl-head-mark">◆</span>'
                    + '<span class="psl-head-name">' + escHtml(drawerDetail.name || '当前角色') + '</span>'
                    + '<span class="psl-head-meta">Lv.' + escHtml(drawerDetail.level || 1)
                    + ' · 已指定 ' + pinned + ' 项</span>'
                    + '<button type="button" class="sp-ai-manage-icon" data-ai-manage="1" title="管理技能库" aria-label="管理技能库">' + MANAGE_ICON + '</button>'
                    + '</div>';
            } else {
                html += '<div class="sp-ai-head psl-head"><span class="psl-head-mark">◆</span>'
                    + '<span class="psl-head-name">角色技能</span>'
                    + '<button type="button" class="sp-ai-manage-icon" data-ai-manage="1" title="管理技能库" aria-label="管理技能库">' + MANAGE_ICON + '</button>'
                    + '</div>';
            }
            var strip = personaStripHtml();
            html += strip;
            if (ready) {
                html += window.PersonaSkillLoadout.render(drawerDetail, drawerSkills, {
                    category: loadoutCategory, query: ''
                });
            } else if (!strip) {
                html += '<div class="sp-ai-persona-hint">先在对话页选一个角色，就能查看并装备 TA 的技能。</div>';
            }
            drawer.classList.toggle('is-loadout', ready);
            if (html === drawerHtml) return;
            drawerHtml = html;
            drawer.innerHTML = html;
        }

        function closeDrawer() {
            if (drawer) drawer.classList.remove('open');
        }

        function openDrawer() {
            renderDrawer();
            placeDrawer();
            requestAnimationFrame(function() {
                if (drawer) drawer.classList.add('open');
            });
            // 名册单独拉：拉回来再重绘一次，角色条才有内容（其余部分先显示，不等它）。
            // 不能拿「抽屉已标记 open」当条件——fetch 比 requestAnimationFrame 快时会被挡掉，
            // 角色条要等第二次打开才出现。
            ensureDrawerPersonas().then(function() {
                if (!drawer) return null;
                return ensureLoadoutData();
            }).then(function() {
                if (!drawer) return;
                renderDrawer();
                if (drawer.classList.contains('open')) placeDrawer();
                paintToggle();
            }).catch(function() { /* 数据拉取失败时保留上一次画面 */ });
        }


        async function applySkill(skill, mode) {
            if (!skill || !drawerDetail || !window.PersonaSkillLoadout) return;
            var wanted = mode;
            if (mode === 'remove') {
                var rule = (drawerDetail.skill_bindings || []).filter(function(item) {
                    return item.skill === skill;
                })[0];
                wanted = rule ? (rule.mode || 'auto') : 'pin';
            }
            var bindings = window.PersonaSkillLoadout.toggleBinding(
                drawerDetail, skill, wanted, drawerSkills);
            try {
                await savePersonaBindings(bindings);
                paintToggle();
            } catch (error) {
                window.alert(String((error && error.message) || '技能装配失败'));
            }
        }

        function handleToggle(e) {
            if (e) e.stopPropagation();
            if (drawer && drawer.classList.contains('open')) closeDrawer();
            else openDrawer();
        }

        function createButton() {
            var b = document.createElement('button');
            b.className = 'smart-prompt-btn' + (options.toggle ? ' is-toggle' : '');
            b.title = options.toggle ? '查看角色技能' : '智能生成标签';
            b.innerHTML = options.toggle ? [
                '<svg class="sp-bot" viewBox="0 0 16 16" aria-hidden="true">',
                '<g class="sp-bot-hop">',
                '<rect class="sp-bot-ant" x="7" y="0" width="2" height="2" fill="currentColor"/>',
                '<rect x="7" y="2" width="2" height="1" fill="currentColor"/>',
                '<rect x="2" y="3" width="12" height="8" fill="currentColor"/>',
                '<g class="sp-bot-eyes" fill="#071016">',
                '<rect x="4" y="5" width="2" height="2"/>',
                '<rect x="10" y="5" width="2" height="2"/>',
                '</g>',
                '<rect x="6" y="8" width="4" height="1" fill="#071016"/>',
                '<rect class="sp-bot-foot l" x="3" y="12" width="3" height="2" fill="currentColor"/>',
                '<rect class="sp-bot-foot r" x="10" y="12" width="3" height="2" fill="currentColor"/>',
                '</g></svg>',
                '<span class="btn-text">角色技能</span>'
            ].join('') : [
                '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">',
                '<path d="M12 2a4 4 0 0 0-4 4v2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10a2 2 0 0 0-2-2h-2V6a4 4 0 0 0-4-4z"/>',
                '<circle cx="12" cy="15" r="2"/>',
                '</svg>',
                '<span class="btn-text">' + escHtml(options.buttonText) + '</span>'
            ].join('');

            b.addEventListener('click', options.toggle ? handleToggle : handleGenerate);
            if (options.toggle) {
                drawer = document.createElement('div');
                drawer.className = 'sp-ai-drawer';
                drawer.addEventListener('click', function(e) {
                    // 抽屉内部点击一律不让事件冒到 document：重渲染后 e.target 会变成游离节点，
                    // 那时 document 上的「点外面就关」判断会把抽屉误关掉。
                    e.stopPropagation();
                    var manage = e.target.closest('[data-ai-manage]');
                    if (manage) {
                        closeDrawer();
                        window.location.href = '/static/app/skill-library.html';
                        return;
                    }
                    // 角色条：只换人，不关抽屉 —— 换完下面立刻是那个人的装备
                    var per = e.target.closest('[data-ai-persona]');
                    if (per) {
                        var pid = per.getAttribute('data-ai-persona') || '';
                        if (typeof window.chatPersonaSelect === 'function') window.chatPersonaSelect(pid);
                        loadoutCategory = '';
                        renderDrawer();
                        ensureLoadoutData().then(renderDrawer);
                        paintToggle();
                        return;
                    }
                    // 技能装备面板：徽章=按对话触发，卡片=指定优先/取消，槽位×=卸下
                    var cue = e.target.closest('[data-skill-cue]');
                    if (cue) { applySkill(cue.getAttribute('data-skill-cue'), 'keyword'); return; }
                    var off = e.target.closest('[data-skill-remove]');
                    if (off) { applySkill(off.getAttribute('data-skill-remove'), 'remove'); return; }
                    var cat = e.target.closest('[data-skill-category]');
                    if (cat) {
                        loadoutCategory = cat.getAttribute('data-skill-category') || '';
                        renderDrawer();
                        return;
                    }
                    var card = e.target.closest('[data-skill-card]');
                    if (card) { applySkill(card.getAttribute('data-skill-card'), 'pin'); return; }
                });
                document.body.appendChild(drawer);
                document.addEventListener('click', function(e) {
                    if (!drawer.classList.contains('open')) return;
                    if (e.target === b || b.contains(e.target) || drawer.contains(e.target)) return;
                    closeDrawer();
                });
                window.addEventListener('resize', function() { if (drawer.classList.contains('open')) placeDrawer(); });
                return b;
            }


            return b;
        }

        async function handleGenerate() {
            if (!btn || btn.disabled) return;
            var getText = options.getText;
            var setText = options.setText;
            if (typeof getText !== 'function' || typeof setText !== 'function') {
                console.error('[SmartPrompt] getText/setText 未配置');
                return;
            }
            var userText = getText().trim();
            if (!userText) {
                if (options.onError) { options.onError(options.placeholder); }
                else { alert(options.placeholder); }
                return;
            }
            // [2026-08-13] 支持额外上下文（如 H3 视频模式/参考素材/时长），拼到用户输入后一起交给 LLM
            // getContext 可为 async，用于生成前先读参考图（视觉反推）拿到内容描述
            if (typeof options.getContext === 'function') {
                var _ctx = await options.getContext();
                if (_ctx) userText = userText + '\n\n' + _ctx;
            }
            btn.disabled = true;
            var textSpan = btn.querySelector('.btn-text');
            if (textSpan) textSpan.textContent = options.loadingText;

            try {
                // [2026-07-28] 支持本地 ComfyUI 通道: 从 window.localPromptChannel 读取 (api|comfyui)
                var _channel = (typeof window.localPromptChannel === 'string' && window.localPromptChannel) ? window.localPromptChannel : 'api';
                // 当前对话有角色时把角色带上：后端按「角色风格 > 账号预设」解析，
                // 前端不需要知道规则，也不用把风格名硬编码在页面里。
                var _personaId = (typeof window.chatActivePersonaId === 'string') ? window.chatActivePersonaId : '';
                var _body = { prompt: userText };
                if (_channel === 'comfyui') {
                    _body.channel = 'comfyui';
                    _body.comfyui_workflow = (typeof window.localComfyuiWorkflow === 'string' && window.localComfyuiWorkflow) ? window.localComfyuiWorkflow : '';
                    if (typeof window.localComfyuiModel === 'string' && window.localComfyuiModel) {
                        _body.comfyui_model = window.localComfyuiModel;
                    }
                } else {
                    _body.channel = 'api';
                    var _providerId = (typeof window.localPromptProvider === 'string') ? window.localPromptProvider : '';
                    if (_providerId) _body.provider_id = _providerId;
                    if (options.presetId) _body.preset_id = options.presetId;
                    if (_personaId) _body.persona_id = _personaId;
                }

                // [2026-08-13] 多模态看图生成：options.getImages 返回 File[] 时，走 multipart 端点
                // 直接把参考图交给多模态模型（无需先反推），最多 9 张
                var _imgs = null;
                if (typeof options.getImages === 'function') {
                    try { _imgs = await options.getImages(); } catch (e) { _imgs = null; }
                }
                var _useMulti = !!(_imgs && _imgs.length);

                var res, data;
                if (_useMulti) {
                    var fd = new FormData();
                    fd.append('prompt', userText);
                    if (options.presetId) fd.append('preset_id', options.presetId);
                    if (_personaId) fd.append('persona_id', _personaId);
                    var _pid2 = (typeof window.localPromptProvider === 'string') ? window.localPromptProvider : '';
                    if (_pid2) fd.append('provider_id', _pid2);
                    _imgs.forEach(function (f) { fd.append('files', f); });
                    res = await fetch(pmApi('/generate-multimodal'), { method: 'POST', body: fd });
                    data = await res.json();
                } else {
                    res = await fetch(pmApi('/generate'), {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(_body)
                    });
                    data = await res.json();
                }
                if (data.success && data.prompt) {
                    var isIdeogram = typeof options.isIdeogram4Mode === 'function' && options.isIdeogram4Mode();
                    if (isIdeogram) {
                        try {
                            var parsed = JSON.parse(data.prompt);
                            if (typeof options.setIdeogram4Json === 'function') {
                                options.setIdeogram4Json(data.prompt);
                            }
                            setText(parsed.high_level_description || '');
                        } catch(e) {
                            setText(data.prompt);
                            if (typeof options.setIdeogram4Json === 'function') {
                                options.setIdeogram4Json('');
                            }
                        }
                    } else {
                        setText(data.prompt);
                        if (typeof options.setIdeogram4Json === 'function') {
                            options.setIdeogram4Json('');
                        }
                    }
                    if (typeof options.syncPicker === 'function') { options.syncPicker(); }
                    if (typeof options.onPromptUpdate === 'function') { options.onPromptUpdate(); }
                    if (typeof options.onResult === 'function') { options.onResult(data.prompt, data); }
                } else {
                    var errMsg = data.error || '生成失败';
                    if (options.onError) { options.onError(errMsg); } else { alert(errMsg); }
                }
            } catch(e) {
                var errMsg = '请求失败: ' + e.message;
                if (options.onError) { options.onError(errMsg); } else { alert(errMsg); }
            } finally {
                btn.disabled = false;
                if (textSpan) textSpan.textContent = options.buttonText;
            }
        }

        function escHtml(str) {
            var d = document.createElement('div');
            d.appendChild(document.createTextNode(str));
            return d.innerHTML;
        }

        return {
            init: function(containerId, opts) {
                opts = opts || {};
                var container = document.getElementById(containerId);
                if (!container) { console.error('[SmartPrompt] 容器不存在:', containerId); return; }
                options = Object.assign({}, DEFAULTS, opts);
                options.toggle = !!opts.toggle || document.body.classList.contains('chat-layout');
                // [2026-07-28] picker 设置的通道写入 window, 这里保持同步
                if (opts.channel) window.localPromptChannel = opts.channel;
                btn = createButton();
                container.appendChild(btn);
                paintToggle();
            },
            getButton: function() { return btn; },
            generate: function() { if (btn) handleGenerate(); },
            // [2026-07-28] 暴露通道切换 API
            setChannel: function(channel) {
                window.localPromptChannel = (channel === 'comfyui') ? 'comfyui' : 'api';
                if (options) options.channel = window.localPromptChannel;
            },
            getChannel: function() {
                return window.localPromptChannel || 'api';
            }
        };
    })();


    // =====================================================================
    //  5. 注入 CSS 到页面
    // =====================================================================
    injectStyles();

    // =====================================================================
    //  6. 暴露所有全局符号 — 完全向后兼容
    // =====================================================================
    // SmartPrompt
    window.SmartPrompt = SmartPrompt;

    window.escHtml = function (s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    };

})();
