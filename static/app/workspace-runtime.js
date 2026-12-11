

        function generateUUID() {
            if (typeof crypto !== 'undefined' && crypto.randomUUID) { try { return crypto.randomUUID(); } catch(e){} }
            return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => { const r = Math.random()*16|0; return (c==='x'?r:(r&0x3|0x8)).toString(16); });
        }
        const CLIENT_ID = new URLSearchParams(location.search).get('imageNode')==='1' ? generateUUID() : localStorage.getItem("client_id") || generateUUID();
        if(new URLSearchParams(location.search).get('imageNode')!=='1')localStorage.setItem("client_id", CLIENT_ID);

        // ── LoRA 管理器兼容别名（替换旧的内联 LoRA 代码） ──
        window.toggleLoraPanel = function () {
            if (typeof LoraManager !== 'undefined' && typeof LoraManager.togglePanel === 'function') LoraManager.togglePanel();
        };
        var updateLoraSwitcherVisibility = function () {
            if (typeof LoraManager !== 'undefined' && typeof LoraManager.updateVisibility === 'function') LoraManager.updateVisibility();
        };
        if (typeof LoraManager !== 'undefined') {
            var loraState = LoraManager.state;
            var loadAvailableLoras = () => LoraManager.load();
            var updateLoraSwitcherVisibility = () => LoraManager.updateVisibility();
            var toggleLoraPanel = () => LoraManager.togglePanel();
            var injectLoraNodes = (wf, active) => LoraManager.injectNodes(wf, active);
            var _loraSyncTriggerWords = (arr) => LoraManager.syncTriggerWords(arr);
            var _loraCollectTriggerWords = (arr) => LoraManager.collectTriggerWords(arr);
            var extractLoraModel = (n) => LoraManager.getModel(n);
            var getFilteredLoras = () => LoraManager.getFiltered();
            var cnFolder = (n) => LoraManager.cnFolder(n);
            var saveLoraConfig = () => LoraManager.saveConfig();
            var loadLoraConfig = () => LoraManager.loadConfig();
            var groupLoraVersions = () => {};
            var _rebuildTriggerWordMap = () => {};
            var _loraBuildEntry = () => {};
            var _loraBuildManagerEntry = () => {};
            var _loraEnrichFromManager = () => {};
            var _loraFetchScanRaw = () => Promise.resolve({ paths: [], previews: {}, entries: [] });
            var _loraBuildScanEntries = () => [];
            var _loraExtractFolder = () => '';
            var _loraExtractFileName = () => '';
            var _loraIsVideoUrl = () => false;
            var _loraSplitPreview = () => ({ preview: '', videoUrl: '' });
            var _loraExtractVideoUrl = () => '';
            var LORA_NODE_BASE = 9000;

            // 卡片视图共用；选择状态与配置保存仍由页面管理。
            var loraActiveView;
            window.renderLoraActiveBar = function() {
                var bar = document.getElementById('loraActiveBar');
                if (!bar) return;
                if (!loraActiveView) loraActiveView = LoraActiveBar.create(bar, {
                    preview: item => item.preview || loraState.loraMap?.[item.name]?.preview || '',
                    onStrength: (idx, value) => {
                        if (!loraState.active[idx]) return;
                        loraState.active[idx].strength = value;
                        saveLoraConfig();
                    },
                    onRemove: idx => window.loraManagerRemove(idx),
                    onToggle: idx => window.loraManagerToggle(idx)
                });
                var active = loraState.active || [];
                bar.style.display = active.length ? '' : 'none';
                loraActiveView.render(active);
            };
            window.loraManagerRemove = function(idx) {
                if (loraState && loraState.active && loraState.active.length > idx) {
                    loraState.active.splice(idx, 1);
                    saveLoraConfig();
                    renderLoraActiveBar();
                    updateLoraSwitcherVisibility();
                    if (typeof updatePickerButtonsHighlight === 'function') updatePickerButtonsHighlight();
                }
            };
            window.loraManagerToggle = function(idx) {
                if (loraState && loraState.active && loraState.active[idx]) {
                    var item = loraState.active[idx];
                    item.disabled = !item.disabled;
                    saveLoraConfig();
                    renderLoraActiveBar();
                }
            };
            // 初始化时渲染一次
            setTimeout(function(){ if (typeof renderLoraActiveBar === 'function') renderLoraActiveBar(); }, 100);
        }

        // ── PromptTags 可见性开关 ──
        window.promptTagsVisible = localStorage.getItem('prompt_tags_visible') !== 'false'; // 默认开启
        function togglePromptTagsVisibility() {
            window.promptTagsVisible = !window.promptTagsVisible;
            localStorage.setItem('prompt_tags_visible', window.promptTagsVisible ? 'true' : 'false');
            const sw = document.getElementById('promptTagsSwitch');
            if (sw) sw.classList.toggle('active', window.promptTagsVisible);
            updatePromptTags();
        }

        // ── PromptTags 管理器兼容别名 ──
        if (typeof PromptTags !== 'undefined') {
            PromptTags.init();
            var updatePromptTags = () => {
                PromptTags.update();
                if (typeof PromptTranslateUI !== 'undefined') PromptTranslateUI.updateVisibility();
            };
            var togglePromptLang = () => PromptTags.toggleLang();
            var togglePromptTags = () => PromptTags.toggleExpand();
            var removePromptTag = (tag) => PromptTags.removeTag(tag);
            var loadPresetI18n = () => PromptTags.loadI18n();
            var translatePromptToCn = (p) => PromptTags.translateToCn(p);
            var translatePromptToEn = (p) => PromptTags.translateToEn(p);
            var promptTagDragStart = (e) => PromptTags.dragStart(e);
            var promptTagDragOver = (e) => PromptTags.dragOver(e);
            var promptTagDrop = (e) => PromptTags.drop(e);
            var promptTagDragEnd = (e) => PromptTags.dragEnd(e);
            var showAnimaTagPreview = (el) => PromptTags.showPreview(el);
            var hideAnimaTagPreview = () => PromptTags.hidePreview();
            var _cancelHidePreview = () => PromptTags.cancelHidePreview();
            var buildAnimaTagThumbUrl = (t, n) => PromptTags.buildThumbUrl ? PromptTags.buildThumbUrl(t, n) : '';
            var _isLoraFallbackTag = (t) => PromptTags.isLoraFallbackTag ? PromptTags.isLoraFallbackTag(t) : false;
            var _findActiveLoraByTrigger = (t) => PromptTags.findActiveLoraByTrigger ? PromptTags.findActiveLoraByTrigger(t) : null;
            var _onLoraPreviewStrength = (el, i) => PromptTags.onLoraStrength(el, i);
            window.updatePromptTags = updatePromptTags;
            window.togglePromptTagsVisibility = togglePromptTagsVisibility;
            window.togglePromptLang = togglePromptLang;
            window.loadPresetI18n = loadPresetI18n;
            window.PROMPT_TAGS_LANG_MODE = window.PROMPT_TAGS_LANG_MODE || 'cn';
        }

        // 初始化提示词标签开关按钮状态
        (function initTagsSwitch() {
            const sw = document.getElementById('promptTagsSwitch');
            if (sw) sw.classList.toggle('active', window.promptTagsVisible);
        })();

        // === 通用工具函数（纯函数，无副作用） ===
        // - splitPrompt(text)             : 把提示词按逗号拆成 token 数组（trim + 过滤空）
        // - setPickerButtonState(btn, n, label)
        //                                   根据已选数量 n 设置按钮高亮 + 角标文案
        // - promptHasArtistToken(parts)  : 判断 parts 中是否含 @xxx / by xxx 风格的画师 token
        // - extractArtistName(token)     : 从 @xxx / by xxx 中提取画师名（无前缀则返回 null）
        // - safeDbAvailable(name)        : 延迟安全检查全局 DB 是否已加载
        // 注：以下函数都是无副作用的纯函数，专门用于消解 updatePickerButtonsHighlight / syncPickerStatesFromPrompt 内的重复样板
        // 统一的响应 JSON 解析：空/截断的 200 响应不再抛 V8 含糊的
        // "Unexpected end of JSON input"，而是指明是哪个接口、HTTP 状态和内容开头，
        // 方便一眼定位是提交环节还是轮询保存环节出的问题。
        async function parseJsonResponse(res, label) {
            const raw = await res.text();
            if (!raw.trim()) {
                throw new Error((label || '接口') + ' 返回了空响应（HTTP ' + res.status + '），多为服务瞬时中断，请重试一次');
            }
            try {
                return JSON.parse(raw);
            } catch (e) {
                throw new Error((label || '接口') + ' 返回了无效 JSON（HTTP ' + res.status + '）：'
                    + String(e.message) + ' | 内容开头: ' + raw.slice(0, 120));
            }
        }

        function splitPrompt(text) {            if (!text) return [];
            return text.split(',').map(p => p.trim()).filter(Boolean);
        }
        function setPickerButtonState(btnId, textId, count, baseLabel) {
            const btn = document.getElementById(btnId);
            const txt = document.getElementById(textId);
            if (!btn) return;
            if (count > 0) btn.classList.add('is-in-use');
            else btn.classList.remove('is-in-use');
            if (txt) txt.textContent = count > 0 ? `${baseLabel}(${count})` : baseLabel;
        }
        function dismissStudioMenus(event) {
            const path = event.composedPath();
            const inside = selector => path.some(el => el.matches?.(selector));
            if (!inside('.chat-history-control')) document.getElementById('chatHistory')?.classList.remove('open');
            if (!inside('.chat-model-control')) {
                const menu = document.getElementById('chatModelMenu');
                if (menu) menu.hidden = true;
                document.getElementById('chatModelToggle')?.setAttribute('aria-expanded', 'false');
            }
            if (!inside('.sp-ai-drawer, #smartPromptContainer')) document.querySelector('.sp-ai-drawer')?.classList.remove('open');
            document.querySelectorAll('.anima-ctrl-menu').forEach(menu => {
                const wrap = menu.closest('.anima-ctrl-wrap');
                if (path.includes(menu) || (wrap && path.includes(wrap))) return;
                if (menu.id === 'unifiedModelMenu' && inside('#unifiedModelBtn')) return;
                menu.classList.remove('force-open');
                menu.classList.remove('is-open');
                if (menu.style.display) menu.style.display = '';
            });
            if (!inside('#promptPickerShell, #promptPickerBtn, #prompt, .prompt-wrapper, #promptTagsWrap') && typeof closePromptPicker === 'function') closePromptPicker();
        }
        document.addEventListener('click', dismissStudioMenus, true);
        document.addEventListener('keydown', event => {
            if (event.key !== 'Escape' || event.isComposing) return;
            dismissStudioMenus({ composedPath: () => [] });
        });
        function promptHasArtistToken(token) {
            if (!token) return false;
            return token.startsWith('@') || token.startsWith('by ');
        }
        function extractArtistName(token) {
            if (!token) return null;
            if (token.startsWith('@')) return token.substring(1).trim();
            if (token.startsWith('by ')) return token.substring(3).trim();
            return null;
        }
        function safeDbAvailable(name) {
            // 注：本函数已弃用。原实现用 window[name] 查 let 声明的全局变量永远返回 false，
            // 导致 getCharIndex 锁死空缓存。已替换为 _readDb()（依赖 picker 脚本主动挂到 window）。
            // 保留定义仅为兼容外部脚本（lora-picker.js 等）可能的引用。
            try {
                const v = (typeof window !== 'undefined') ? window[name] : undefined;
                return Array.isArray(v) && v.length > 0;
            } catch (_) { return false; }
        }

        // === 额外负面提示词 ===
        function toggleExtraNegative() {
            const panel = document.getElementById('extraNegPanel');
            const btn = document.getElementById('extraNegToggle');
            const ta = document.getElementById('extraNegativePrompt');
            const isOpen = panel.classList.toggle('show');
            btn.classList.toggle('active', isOpen);
            if (isOpen) ta.focus();
        }


        // 角色与预设选择器使用的延迟索引。
        function _readDb(name) {
            // 三个外部 picker 脚本（anima-character-picker.js / anima-artist-picker.js / preset-picker.js）
            // 在数据加载完后会同步挂到 window[name]，所以这里只读 window 即可。
            try {
                if (typeof window !== 'undefined') {
                    const v = window[name];
                    if (Array.isArray(v) && v.length > 0) return v;
                }
            } catch (_) {}
            return null;
        }
        let __charIndex = null;
        function getCharIndex() {
            const db = _readDb('ANIMA_CHAR_DB');
            // DB 还没就绪时绝不缓存空状态，否则首次空缓存会锁死
            if (!db) return { nameSet: new Set(), triggerSet: new Set(), triggerToName: new Map(), built: false, count: 0 };
            if (__charIndex && __charIndex.count === db.length) return __charIndex;
            const index = { nameSet: new Set(), triggerSet: new Set(), triggerToName: new Map(), built: false, count: 0 };
            db.forEach(c => {
                const name = (c.name || '').toLowerCase();
                if (name) index.nameSet.add(name);
                if (Array.isArray(c.triggers)) {
                    c.triggers.forEach(t => {
                        const tl = String(t).toLowerCase();
                        if (tl) {
                            index.triggerSet.add(tl);
                            if (name) index.triggerToName.set(tl, c.name);
                        }
                    });
                } else if (typeof c.trigger === 'string') {
                    const tl = c.trigger.toLowerCase();
                    if (tl) {
                        index.triggerSet.add(tl);
                        if (name) index.triggerToName.set(tl, c.name);
                    }
                }
            });
            index.built = true;
            index.count = db.length;
            __charIndex = index;
            return index;
        }
        let __presetIndex = null;
        function getPresetIndex() {
            const db = _readDb('_flatIndex');
            if (!db) return { built: false, count: 0, byKey: new Map() };
            if (__presetIndex && __presetIndex.count === db.length) return __presetIndex;
            __presetIndex = { built: false, count: 0, byKey: new Map() };
            db.forEach(p => {
                if (!p) return;
                const key = (p.category_id || p.category || '') + ':' + (p.id || p.name);
                __presetIndex.byKey.set(key, p);
            });
            __presetIndex.built = true;
            __presetIndex.count = db.length;
            return __presetIndex;
        }
        // 预设在 prompt 中是否被命中（按预设 name 或预设 prompt 字符串匹配）
        function isPresetMatched(lowerSet, preset) {
            if (!preset) return null;
            const name = (preset.name || '').toLowerCase();
            const prompt = (preset.prompt || '').toLowerCase();
            if ((name && lowerSet.has(name)) || (prompt && lowerSet.has(prompt))) {
                return (preset.category_id || preset.category || '') + ':' + (preset.id || preset.name);
            }
            return null;
        }
        let isGenerating = false;
        let currentPromptId = null;
        const COMFYUI_WS_URL = `${window.location.protocol==='https:'?'wss:':'ws:'}//${window.location.host}/api/comfyui/ws?client_id=${CLIENT_ID}`;

        // === 共享 WebSocket：实时进度分发 ===
        const _activeTasks = new Map(); // promptId → { card, onDone }
        let _sharedWs = null;
        let _wsReconnectTimer = null;
        function _ensureWs() {
            if (_sharedWs && _sharedWs.readyState === 1) return Promise.resolve();
            if (_sharedWs && _sharedWs.readyState === 0) return new Promise((r) => {
                _sharedWs.addEventListener('open', r, { once: true });
                setTimeout(r, 3000);
            });
            if (_wsReconnectTimer) { clearTimeout(_wsReconnectTimer); _wsReconnectTimer = null; }
            _sharedWs = null;
            return new Promise((resolve) => {
                try {
                    const ws = new WebSocket(COMFYUI_WS_URL);
                    _sharedWs = ws;
                    ws.onopen = () => resolve();
                    setTimeout(resolve, 3000);
                    ws.onmessage = (e) => {
                        try {
                            if (typeof e.data !== 'string') return;
                            const msg = JSON.parse(e.data);
                            const pid = msg.data?.prompt_id;
                            if (!pid) return;
                            const task = _activeTasks.get(pid);
                            if (!task) return;
                            const chatTask = window.__chatGenerationTask;
                            if (chatTask?.promptId === pid && !chatTask.cancelled) {
                                chatTask.setStage(msg.type === 'executing' && msg.data.node === null ? '正在保存' : '生成中');
                            }
                            if (msg.type === 'progress') {
                                CardProgress.update(task.card, { status: 'sampling', value: msg.data.value, max: msg.data.max });
                            } else if (msg.type === 'executing') {
                                if (msg.data.node === null) {
                                    CardProgress.update(task.card, { status: 'done' });
                                    if (task.onDone) task.onDone();
                                } else {
                                    CardProgress.update(task.card, { status: 'executing' });
                                }
                            } else if (msg.type === 'execution_start') {
                                CardProgress.update(task.card, { status: 'started' });
                            }
                        } catch(err) {}
                    };
                    ws.onclose = () => { _sharedWs = null; _wsReconnectTimer = setTimeout(_ensureWs, 2000); };
                    ws.onerror = () => {};
                } catch(e) { resolve(); }
            });
        }
        async function _registerTask(promptId, card, onDone) {
            _activeTasks.set(promptId, { card, onDone });
            await _ensureWs();
        }
        // 动态渲染模型菜单（从 BUILTIN_WF_META 推导）
        // 归并与档位识别统一交给 ModelPicker：Boogu / MOSS / Qwen2.1 这类多档模型只出现一行，
        // 不再在这里对 boogu / moss 逐个特判（以前加一个多档模型就要改两处）。
        function renderModelMenu() {
            const menu = document.getElementById('modelMenu');
            if (!menu) return;
            menu.innerHTML = '';  // 清空硬编码
            if (_comfyReachable === false) return;
            const rows = window.ModelPicker
                ? window.ModelPicker.localRows(localWorkflowList(), {
                    currentWorkflow: currentEngine === 'cloud' ? '' : currentWorkflow
                })
                : [];
            for (const row of rows) {
                const div = document.createElement('div');
                div.className = 'anima-ctrl-menu-item';
                div.setAttribute('data-model-key', row.workflow);
                div.onclick = () => pickLocalRow(row);
                div.innerHTML = `<span class="ratio-icon" style="width:12px;height:12px;"></span>
                    <span class="ratio-label">${row.label}${row.tier ? ' · ' + row.tier : ''}</span>
                    <span class="chk" style="opacity:${row.active ? 1 : 0}">✓</span>`;
                menu.appendChild(div);
            }
        }

        // === 内置工作流元数据（从后端动态加载） ===
        let BUILTIN_WF_META = [];  // [{name, title, has_unet, model_folder, unet_name}]
        // 暴露给独立模块（如 lora-manager），避免跨文件硬编码映射表
        function _syncBuiltinMeta() { window.BUILTIN_WF_META = BUILTIN_WF_META; }
        // 元数据就绪后，重新同步依赖它的 UI：模型按钮文案 + LoRA 过滤
        function _resyncAfterMeta() {
            const txt = document.getElementById('modelText');
            if (txt) txt.textContent = getCurrentModelMode();
            if (typeof LoraManager !== 'undefined' && currentWorkflow) {
                LoraManager.setWorkflowFilter(currentWorkflow);
                if (typeof LoraManager.updateVisibility === 'function') LoraManager.updateVisibility();
            }
        }
        function applyBuiltinMeta(list, persist) {
            if (!list || !list.length) return;
            BUILTIN_WF_META = list;
            if (persist) {
                try { localStorage.setItem('zimage_wf_meta', JSON.stringify(list)); } catch (e) {}
            }
            _syncBuiltinMeta();
            syncVisibleModels();
            _resyncAfterMeta();
        }
        async function loadBuiltinWorkflowMeta() {
            try {
                const cached = JSON.parse(localStorage.getItem('zimage_wf_meta') || 'null');
                if (Array.isArray(cached) && cached.length) applyBuiltinMeta(cached, false);
            } catch (e) {}
            try {
                const res = await fetch('/api/workflows/builtin');
                const data = await res.json();
                applyBuiltinMeta(data.workflows || [], true);
            } catch (e) {
                if (BUILTIN_WF_META.length) return;
                applyBuiltinMeta([
                    {name:'text2image/z-image.json', title:'Z-Image', has_unet:true, model_folder:'z-image', model_folders:['z-image'], unet_name:''},
                    {name:'text2image/anima.json', title:'ANIMA', has_unet:true, model_folder:'anima', model_folders:['Anima'], unet_name:''},
                    {name:'text2image/krea2-turbo.json', title:'Krea2', has_unet:true, model_folder:'Krea2', model_folders:['Krea 2'], unet_name:''},
                    {name:'text2image/ideogram4-structured.json', title:'Ideogram4 Structured', has_unet:true, model_folder:'ideogram4', model_folders:['ideogram4'], unet_name:''},
                    {name:'text2image/boogu-base.json', title:'Boogu', has_unet:true, model_folder:'boogu', model_folders:['boogu'], unet_name:''},
                ], false);
            }
        }
        // 根据工作流文件名查找元数据
        function _wfMeta(name) {
            // Boogu 动态变体：text2image/boogu-base.json / text2image/boogu-turbo.json
            const n = name || currentWorkflow;
            const direct = BUILTIN_WF_META.find(m => m.name === n);
            if (direct) return direct;
            // 前缀匹配（Boogu-xxx.json → 任何 Boogu 元数据）
            const prefix = n.split('/').pop().split('-')[0];
            const alt = BUILTIN_WF_META.find(m => m.name.toLowerCase().startsWith(prefix.toLowerCase()));
            return alt || null;
        }


        // === 输入框自适应高度：默认一行半，随内容长高，到上限转成滚动 ===
        // 高度下限/上限交给 CSS（min-height 48 / max-height 200），这里只算「现在该多高」。
        // 这样空着的时候不再顶着一大块空白，写长提示词也不会把整页撑开。
        function bindPromptAutoGrow(el, opts) {
            if (!el || el.dataset.autogrow === '1') return;
            const min = (opts && opts.min) || 48;
            const max = (opts && opts.max) || 200;
            el.dataset.autogrow = '1';
            const fit = () => {
                const prev = el.style.height;
                el.style.height = 'auto';
                // scrollHeight 含内边距，正好是「内容完整展开」需要的高度
                const natural = el.scrollHeight;
                const next = Math.min(Math.max(natural, min), max);
                el.style.height = next + 'px';
                el.style.overflowY = natural > max ? 'auto' : 'hidden';
                el.style.overflowX = 'hidden';
                if (prev !== el.style.height) el.dispatchEvent(new CustomEvent('prompt:resized', { bubbles: true }));
            };
            el.addEventListener('input', fit);
            el.addEventListener('compositionend', fit);
            // 粘贴是异步落进 DOM 的，等一拍再量
            el.addEventListener('paste', () => setTimeout(fit, 0));
            // 预设 / 角色 / 随机提示词都是脚本直接改 DOM，不会触发 input
            if (typeof MutationObserver === 'function') {
                new MutationObserver(fit).observe(el, { childList: true, subtree: true, characterData: true });
            }
            window.addEventListener('resize', fit);
            window.addEventListener('orientationchange', fit);
            fit();
        }
        (function mountPromptAutoGrow() {
            const mount = () => { const el = document.getElementById('prompt'); if (el) bindPromptAutoGrow(el); };
            if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, { once: true });
            else mount();
        })();
        // === 工作流切换 ===
        let currentWorkflow = 'text2image/z-image.json';
        // 获取当前模型模式（供预设选择器过滤用）—— 现从元数据推导
        function getCurrentModelMode() {
            if (!currentWorkflow) return '未启用模型';
            // Boogu / MOSS 的多份文件是同一模型的不同质量档，对外统一成一个名字
            const low = String(currentWorkflow).toLowerCase();
            if (low.indexOf('boogu') >= 0) return 'Boogu';
            if (low.indexOf('moss-image') >= 0) return 'MOSS-Image SFT';
            // qwen-image-2.1 的三份文件（基础/-fast/-turbo）同样只是质量档
            if (low.indexOf('qwen-image-2.1') >= 0) return 'Qwen-Image 2.1';
            const meta = _wfMeta();
            if (meta) return meta.title;
            // 回退：从文件名推导
            return currentWorkflow.replace('.json', '');
        }
        let currentEngine = localStorage.getItem('zimage_engine') || 'local';
        // currentBatchCount 等生成参数已移至 GenerationControls 模块

        function switchWorkflow(name) {
            currentWorkflow = name;
            localStorage.setItem('zimage_workflow', name);
            // 按钮只显示类型名（Z-Image / ANIMA），不再显示具体工作流名
            // —— 避免选 UNET 模型 / 从历史载入工作流时把按钮文本覆盖成具体名
            const txt = document.getElementById('modelText');
            if (txt) txt.textContent = getCurrentModelMode();
            updateUnifiedModelLabel();
            const items = document.querySelectorAll('#modelMenu .anima-ctrl-menu-item');
            items.forEach(it => {
                const isOn = it.getAttribute('data-model-key') === name;
                const chk = it.querySelector('.chk');
                if (chk) chk.style.opacity = isOn ? '1' : '0';
            });
            // 切换模式后：检查当前选中的模型是否仍属于新模式；不兼容则清空
            const prefixes = _compatModelPrefixes();
            const isCompatible = (modelName) => {
                if (!modelName) return true;
                if (prefixes === null) return true;
                const lower = _normFolderPart(modelName);
                return prefixes.some(p => lower.startsWith(_normFolderPart(p)));
            };
            if (selectedUnetModel && !isCompatible(selectedUnetModel)) {
                selectedUnetModel = '';
            }
            // 恢复该工作流上次记忆的 UNET 模型（按工作流持久化到 localStorage）
            const saved = _getSavedUnetForWorkflow(currentWorkflow);
            if (saved && isCompatible(saved) && saved !== selectedUnetModel) {
                selectedUnetModel = saved;
            } else if (saved && !isCompatible(saved)) {
                // 记忆里的模型已经不属于该工作流了（例如工作流被改成另一个前缀），
                // 清掉过期记忆避免之后一直卡住
                _setSavedUnetForWorkflow(currentWorkflow, '');
            }
            // 额外负面提示词：ComfyUI(local) 模式下所有工作流可见
            const isLocal = currentEngine === 'local';
            const negToggle = document.getElementById('extraNegToggle');
            const negPanel = document.getElementById('extraNegPanel');
            if (negToggle) negToggle.style.display = isLocal ? '' : 'none';
            if (negPanel) {
                negPanel.classList.remove('show');
                // local: 重置为 CSS 默认 display:none，避免 inline style 覆盖 toggle 的 .show
                // 非 local: inline display:none 彻底隐藏
                negPanel.style.display = isLocal ? '' : 'none';
            }
            if (negToggle) negToggle.classList.remove('active');
            updateParamsUI();
        }


        // === 当前工作流兼容的模型文件夹前缀列表 ===
        // 从后端元数据推导，不再硬编码
        function _compatModelPrefixes() {
            const meta = _wfMeta();
            if (meta && meta.model_folder) {
                return [meta.model_folder + '\\', meta.model_folder + '/'];
            }
            // 回退：尝试从 _wfCache 中的 unet_name 推导
            const wf = window._wfCache && window._wfCache[currentWorkflow];
            if (wf) {
                for (const nid in wf) {
                    const node = wf[nid];
                    if (!node || !node.inputs) continue;
                    const ct = node.class_type || '';
                    const unetField = ct === 'UNETLoader' ? node.inputs.unet_name : '';
                    if (!unetField) continue;
                    const sepIdx = Math.max(unetField.indexOf('\\'), unetField.indexOf('/'));
                    if (sepIdx > 0) {
                        const folder = unetField.substring(0, sepIdx);
                        return [folder + '\\', folder + '/'];
                    }
                }
            }
            return null; // unknown -> show all
        }
        // === 模型选择面板（UNET 模型文件） ===
        let selectedUnetModel = '';  // 用户选择的 UNET 模型文件名
        let unetModelsCache = null;  // 缓存：首次加载后不再重复请求

        // 按工作流记忆用户选择的 UNET 模型（持久化到 localStorage），
        // 下次打开同一工作流时自动恢复选择，而不是回退到工作流 JSON 默认值。
        const UNET_PER_WF_KEY = 'zimage_unet_per_wf';

        function _loadUnetMap() {
            try {
                const raw = localStorage.getItem(UNET_PER_WF_KEY);
                if (!raw) return {};
                const obj = JSON.parse(raw);
                return (obj && typeof obj === 'object') ? obj : {};
            } catch (e) { return {}; }
        }

        function _saveUnetMap(map) {
            try { localStorage.setItem(UNET_PER_WF_KEY, JSON.stringify(map || {})); }
            catch (e) {}
        }

        function _getSavedUnetForWorkflow(wfName) {
            if (!wfName) return '';
            return _loadUnetMap()[wfName] || '';
        }

        function _setSavedUnetForWorkflow(wfName, modelName) {
            if (!wfName) return;
            const map = _loadUnetMap();
            if (modelName) map[wfName] = modelName;
            else delete map[wfName];
            _saveUnetMap(map);
        }

        // 从已加载的工作流 JSON 中提取当前在用的 UNET/Diffusion 模型名。
        // 优先级：运行时选择的 selectedUnetModel > 该工作流上次记忆的模型 > 工作流 JSON 默认值。
        function getCurrentWorkflowUnet() {
            if (selectedUnetModel) return selectedUnetModel;
            const saved = _getSavedUnetForWorkflow(currentWorkflow);
            if (saved) return saved;
            try {
                const wf = window._wfCache && window._wfCache[currentWorkflow];
                if (!wf) return '';
                for (const nid in wf) {
                    const node = wf[nid];
                    if (!node || !node.inputs) continue;
                    if (node.class_type === 'UNETLoader' && node.inputs.unet_name) {
                        return node.inputs.unet_name;
                    }
                    if (typeof node.class_type === 'string'
                        && node.class_type.includes('LoadDiffusionModel')
                        && node.inputs.model_name) {
                        return node.inputs.model_name;
                    }
                }
            } catch (e) {}
            return '';
        }

        // 规范化模型名：统一反斜杠 + 去尾部 .safetensors + 小写，用于跨平台匹配
        function _normModelName(n) {
            if (!n) return '';
            return String(n).replace(/\\/g, '/').replace(/\.safetensors$/i, '').toLowerCase();
        }
        // 规范化文件夹段：小写 + 去空格 + 反斜杠转正斜杠，用于跨平台 / 带空格文件夹前缀匹配。
        // ComfyUI 里 Krea2 权重可能存于 "Krea2" 或 "Krea 2" 文件夹，两种写法都要命中前缀。
        function _normFolderPart(s) {
            return String(s).toLowerCase().replace(/\\/g, '/').replace(/\s+/g, '');
        }
        // 将用户选择的 UNET / Diffusion 模型写入工作流对应加载节点。
        // 参考图编辑分支会重新 fetch 并覆盖 workflow，所以必须在覆盖后再次调用本函数。

        function chooseReplacementModel(missing, models) {
            const norm = name => String(name).replace(/\\/g, '/').toLowerCase();
            const wanted = norm(missing);
            const exact = models.find(name => norm(name) === wanted);
            if (exact) return exact;
            const folder = wanted.slice(0, wanted.lastIndexOf('/') + 1);
            if (!folder) return '';
            // Turbo 与常规采样配置不同，不跨此边界自动替换。
            const turbo = /turbo/.test(wanted);
            return models.filter(name => {
                const path = norm(name);
                return path.slice(0, path.lastIndexOf('/') + 1) === folder && /turbo/.test(path) === turbo;
            }).sort((a, b) => a.localeCompare(b))[0] || '';
        }

        async function resolveWorkflowModels(workflow) {
            const schemas = new Map();
            const replacements = [];
            for (const node of Object.values(workflow)) {
                const type = node?.class_type || '';
                const field = type === 'UNETLoader' ? 'unet_name' : type.includes('LoadDiffusionModel') ? 'model_name' : '';
                const original = field && node.inputs?.[field];
                if (!original) continue;
                if (!schemas.has(type)) {
                    const res = await fetch('/api/comfyui/object_info/' + encodeURIComponent(type));
                    if (!res.ok) throw new Error('无法检查 ComfyUI 模型列表，请确认服务正常');
                    const data = await res.json();
                    const models = data[type]?.input?.required?.[field]?.[0];
                    if (!Array.isArray(models)) throw new Error('无法读取模型列表：' + type);
                    schemas.set(type, models);
                }
                const replacement = chooseReplacementModel(original, schemas.get(type));
                if (!replacement) throw new Error('模型已不存在，且无可自动替换的同目录、同采样类型模型：' + original + '。请在模型设置中选择。');
                node.inputs[field] = replacement;
                if (_normModelName(original) !== _normModelName(replacement)) replacements.push({ original, replacement });
            }
            return replacements;
        }

        // 主动加载当前工作流到 _wfCache（如果还没有），让 getCurrentWorkflowUnet 能在
        // 打开弹窗时就拿到工作流 JSON 中默认的 UNET 模型名，免去必须先跑一次才能高亮的体验。
        async function ensureWorkflowCached() {
            if (!currentWorkflow) return;
            if (!window._wfCache) window._wfCache = {};
            if (window._wfCache[currentWorkflow]) return;
            try {
                const res = await fetch('/api/workflows/' + encodeURIComponent(currentWorkflow));
                if (!res.ok) return;
                const env = await res.json();
                window._wfCache[currentWorkflow] = env.workflow || env;
            } catch (e) {}
        }

        function openModelPicker() {
            closeAllMenus();
            const overlay = document.getElementById('modelPickerOverlay');
            const list = document.getElementById('modelPickerList');
            if (!overlay || !list) return;
            overlay.classList.add('open');
            // 先确保工作流已缓存（用于正确高亮默认模型），再渲染列表
            const renderAfter = () => {
                if (unetModelsCache) {
                    renderModelPickerList(list, unetModelsCache);
                    return;
                }
                list.innerHTML = '<div style="text-align:center;padding:20px;color:var(--ui-muted);font-size:12px;">加载模型列表中...</div>';
                fetchUnetModels().then(groups => {
                    unetModelsCache = groups;
                    renderModelPickerList(list, groups);
                }).catch(e => {
                    list.innerHTML = `<div style="text-align:center;padding:20px;color:#ef4444;font-size:12px;">加载失败: ${e.message}</div>`;
                });
            };
            ensureWorkflowCached().finally(renderAfter);
        }

        function renderModelPickerList(list, groups) {
            const prefixes = _compatModelPrefixes();
            const currentNorm = _normModelName(getCurrentWorkflowUnet());
            list.innerHTML = groups.map(g => {
                // 按当前工作流过滤：只显示兼容的模型
                const filteredItems = prefixes === null
                    ? g.items  // 未知模式显示全部
                    : g.items.filter(name => {
                        const lower = _normFolderPart(name);
                        return prefixes.some(p => lower.startsWith(_normFolderPart(p)));
                    });
                if (filteredItems.length === 0) return '';
                const cards = filteredItems.map(name => {
                    const shortName = name.replace(/\\/g, '/').split('/').pop().replace(/\.safetensors$/i, '');
                    // 匹配规则：按归一化名（反斜杠+大小写+扩展名）匹配，
                    // 工作流 JSON 中 "z-image\foo.safetensors" 和列表里的 "z-image/foo.safetensors" 都能对上
                    const isActive = !!(currentNorm && _normModelName(name) === currentNorm);
                    // 用 data-full-name + 事件委托：避免 HTML inline onclick 解析 JS 字符串时
                    // 把反斜杠（'anima\foo'）等不合法转义序列吞掉导致前缀被吃
                    return `<div class="model-picker-card${isActive ? ' active' : ''}" data-full-name="${encodeURIComponent(name)}">
                        <div class="model-picker-icon">📦</div>
                        <div class="model-picker-info">
                            <div class="model-picker-name">${shortName}</div>
                            <div class="model-picker-desc">${g.label}</div>
                        </div>
                        <div class="model-picker-check"></div>
                    </div>`;
                }).join('');
                return `<div class="model-picker-group-label">${g.label}</div>${cards}`;
            }).join('') || '<div style="text-align:center;padding:20px;color:var(--ui-muted);font-size:12px;">当前模式无可选模型</div>';
            // 一次性事件委托：保证反斜杠/单引号/换行等特殊字符能原样传回
            list.querySelectorAll('.model-picker-card').forEach(card => {
                card.addEventListener('click', () => {
                    const fullName = decodeURIComponent(card.dataset.fullName || '');
                    selectUnetModel(fullName);
                });
            });
        }

        async function fetchUnetModels() {
            const groups = [];
            // 直接查轻量接口，避免全量 object_info 响应过大超时
            const endpoints = [
                { url: '/api/comfyui/object_info/UNETLoader', key: 'UNETLoader', field: 'unet_name', label: 'UNET 模型' },
                { url: '/api/comfyui/object_info/LoadDiffusionModelShared%20%2F%2F%2FInspire', key: 'LoadDiffusionModelShared //Inspire', field: 'model_name', label: 'Shared Diffusion 模型' },
            ];
            for (const ep of endpoints) {
                try {
                    const res = await fetch(ep.url);
                    if (!res.ok) continue;
                    const data = await res.json();
                    const node = data[ep.key];
                    const models = node?.input?.required?.[ep.field]?.[0];
                    if (Array.isArray(models) && models.length) {
                        groups.push({ label: ep.label, items: models });
                    }
                } catch (e) {}
            }
            return groups;
        }

        function selectUnetModel(name) {
            selectedUnetModel = name;
            // 按工作流记住这个选择，下次回到该工作流时自动恢复
            _setSavedUnetForWorkflow(currentWorkflow, name);
            closeModelPicker();
            // 不再修改 modelText —— 按钮只显示类型名（Z-Image / ANIMA），
            // UNET 模型文件名只用于生成时传给后端，不要污染 UI 上的类型标识
        }

        function closeModelPicker() {
            const overlay = document.getElementById('modelPickerOverlay');
            if (overlay) overlay.classList.remove('open');
        }

        // === 通用下拉菜单助手（已移至 generation-controls.js） ===

        // === 模型上拉菜单 ===
        // === 紧凑切换模式 ===
        const COMPACT_WIDTH = 900;
        function isCompact() { return window.innerWidth <= COMPACT_WIDTH; }
        function applyCompactMode() {
            const bar = document.querySelector('.control-bar');
            if (!bar) return;
            if (isCompact()) {
                bar.classList.add('compact-toggle');
            } else {
                bar.classList.remove('compact-toggle');
            }
        }
        window.addEventListener('resize', applyCompactMode);
        document.addEventListener('DOMContentLoaded', applyCompactMode);

        // 紧凑模式下按钮直接切换
        // 紧凑模式循环切换：工作流列表从 BUILTIN_WF_META 动态推导（不再硬编码）
        function getModelOptions() {
            return localWorkflowItems().map(model => model.name);
        }
        function _isCompact() { return document.querySelector('.control-bar')?.classList.contains('compact-toggle') || window.innerWidth <= 900; }
        function compactModelToggle() {
            if (!_isCompact()) return false;
            const opts = getModelOptions();
            if (!opts.length) return true;
            const idx = opts.indexOf(currentWorkflow);
            const next = (idx + 1) % opts.length;
            selectModel(opts[next]);
            return true;
        }
        const _engineOptions = ['local', 'cloud'];
        const _engineLabels = ['COMFYUI', '在线API'];
        function compactEngineToggle() {
            if (!_isCompact()) return false;
            const idx = _engineOptions.indexOf(currentEngine);
            const next = (idx + 1) % _engineOptions.length;
            selectEngine(_engineOptions[next]);
            return true;
        }

        function selectModel(name) {
            switchWorkflow(name);
            closeAllMenus();
            setActiveMenuItem('modelMenu', 'model-key', name);
        }

        function switchEngine(mode) {
            currentEngine = mode;
            localStorage.setItem('zimage_engine', mode);
            document.documentElement.classList.toggle('engine-cloud', mode === 'cloud');
            // 同步上拉菜单的按钮文本、图标
            const txt = document.getElementById('engineText');
            const icon = document.getElementById('engineIcon');
            if (txt) txt.textContent = mode === 'cloud' ? '在线API' : 'COMFYUI';
            if (icon) {
                icon.setAttribute('data-lucide', mode === 'cloud' ? 'cloud' : 'monitor');
                if (window.lucide && typeof window.lucide.createIcons === 'function') {
                    try { window.lucide.createIcons({ attrs: { class: 'w-3 h-3' } }); } catch (_) {}
                }
            }
            // 同步菜单选中态(交给通用函数)
            setActiveMenuItem('engineMenu', 'engine-key', mode);
            // 本地/在线 控制面板切换
            const isCloud = mode === 'cloud';
            if (isCloud) {
                const advancedPanel = document.getElementById('chatAdvancedPanel');
                const advancedButton = document.getElementById('chatAdvancedBtn');
                if (advancedPanel) advancedPanel.hidden = true;
                if (advancedButton) {
                    advancedButton.setAttribute('aria-expanded', 'false');
                    advancedButton.classList.remove('active');
                }
            }
            const _ms = document.getElementById('modelSwitcher');
            const _msb = document.getElementById('modelSettingsBtn');
            const _msec = document.getElementById('modelSection');
            const _ac = document.getElementById('animaControls');
            const _dp = document.getElementById('dynamicParams');
            const _cmw = document.getElementById('cloudModelWrap');
            const _cgc = document.getElementById('cloudGenControls');
            if (_ms) _ms.style.display = isCloud ? 'none' : '';
            if (_msb) _msb.style.display = isCloud ? 'none' : '';
            if (_msec) _msec.style.display = isCloud ? 'none' : '';
            if (_ac) _ac.style.display = isCloud ? 'none' : '';
            if (_dp) _dp.style.display = isCloud ? 'none' : '';
            if (_cmw) _cmw.style.display = isCloud ? '' : 'none';
            if (_cgc) _cgc.style.display = isCloud ? '' : 'none';
            // 分辨率上限与档位统一由 updateParamsUI() 按引擎 / 模型能力处理（不再硬编码压回 2K）
            if (isCloud) {
                cloudInitPanel();
            }
            // 刷新顶部按钮可见性（角色/画师/LoRA/负面提示词等按 local/cloud 引擎统一显隐）
            updateParamsUI();
            if (typeof updateLoraSwitcherVisibility === 'function') updateLoraSwitcherVisibility();
            if (typeof syncPromptPickerComfy === 'function') syncPromptPickerComfy();
            updateUnifiedModelLabel();
            renderUnifiedModelMenu();
        }

        // === 引擎上拉菜单 ===
        function selectEngine(mode) {
            _autoFellBackToCloud = false;
            switchEngine(mode);
            closeAllMenus();
        }

        // === 统一质量下拉菜单组件 ===
        const CLOUD_QUALITY_OPTIONS = [
            { value: 'high', label: '高' },
            { value: 'medium', label: '中' },
            { value: 'low', label: '低' }
        ];
        const IDEOGRAM4_QUALITY_OPTIONS = [
            { value: 'Quality', label: '高' },
            { value: 'Default', label: '中' },
            { value: 'Turbo', label: '低' }
        ];
        // 注意：Boogu / MOSS / Qwen-Image 2.1 这类「同一模型多个工作流文件」的档位
        // 不再需要在页面里维护常量表 —— 档位由 ModelPicker 按 config.title 归并、
        // 按文件名后缀（-fast / -turbo / -4step / -6step）识别，行内直接可切。
        // 只有 Ideogram4 例外：它是单个工作流内部的 quality 参数，不换文件。

        // 通用图标常量：消除各处重复粘贴的 SVG
        const ICON = {
            chevron: '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m6 9 6 6 6-6"/></svg>',
            ratio: '<svg class="ratio-icon-svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="14" rx="2"/></svg>',
            res: '<svg class="res-icon-svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>',
            quality: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg>'
        };

        // 通用下拉渲染器：quality / ratio / res / batch 等所有菜单共用，避免重复手写 HTML
        // opts: { btnId, textId, menuId, menuClass, value, options:[{value,label,icon}], dataKey, onChange, toggleFn, iconSvg, grid }
        function renderDropdown({ btnId, textId, menuId, menuClass, value, options, dataKey, onChange, toggleFn, iconSvg, grid }) {
            const selected = options.find(o => o.value === value) || options[0];
            const dk = dataKey || 'value';
            return `
                <div class="anima-ctrl-wrap">
                    <button type="button" onclick="${toggleFn}('${menuId}');event.stopPropagation();" id="${btnId}" class="anima-ctrl">
                        ${iconSvg || ''}
                        <span id="${textId}">${selected ? selected.label : ''}</span>
                        ${ICON.chevron}
                    </button>
                    <div id="${menuId}" class="${menuClass ? menuClass + ' ' : ''}anima-ctrl-menu${grid ? ' anima-ctrl-menu-grid' : ''}">
                        ${options.map(o => {
                            const isActive = o.value === value;
                            return `<div type="button" onclick="${toggleFn}('${menuId}');${onChange}('${o.value}');event.stopPropagation();" data-${dk}="${o.value}" class="anima-ctrl-menu-item${isActive ? ' active' : ''}">${(o.icon || '')}<span class="dd-label">${o.label}</span><span class="chk" style="opacity:${isActive ? 1 : 0}">✓</span></div>`;
                        }).join('')}
                    </div>
                </div>`;
        }

        // 质量下拉（基于通用渲染器，dataKey 固定为 quality）
        function renderQualityDropdown(cfg) {
            return renderDropdown(Object.assign({}, cfg, { dataKey: cfg.dataKey || 'quality', iconSvg: ICON.quality }));
        }

        function updateQualityDropdown({ menuId, textId, value, options }) {
            const selected = options.find(o => o.value === value) || options[0];
            const text = document.getElementById(textId);
            if (text) text.textContent = selected ? selected.label : value;
            document.querySelectorAll(`#${menuId} [data-quality]`).forEach(el => {
                const isActive = el.getAttribute('data-quality') === value;
                el.classList.toggle('active', isActive);
                const chk = el.querySelector('.chk');
                if (chk) chk.style.opacity = isActive ? 1 : 0;
            });
        }

        // 共享：在线API 比例选项（cloud 复用，将来 local 也可复用）
        // 画面比例唯一的来源：ModelPicker.RATIOS（画布参数面板也用这一份，顺序天然一致）
        const CLOUD_RATIO_OPTIONS = window.ModelPicker.RATIOS;
        function ratioIconHtml(w, h) {
            const maxSide = 14;
            const iw = w >= h ? maxSide : Math.max(6, Math.round(maxSide * w / h));
            const ih = w >= h ? Math.max(6, Math.round(maxSide * h / w)) : maxSide;
            return '<span class="ratio-icon" style="width:' + iw + 'px;height:' + ih + 'px;"></span>';
        }
        // 通用：根据选中值同步下拉按钮文本与 active 态（替代各处手写 .chk 切换）
        function setDropdownActive(menuId, textId, value, dataKey) {
            const dk = dataKey || 'value';
            const v = String(value);
            const menu = document.getElementById(menuId);
            if (!menu) return;
            let label = null;
            menu.querySelectorAll('[data-' + dk + ']').forEach(function (el) {
                const on = el.getAttribute('data-' + dk) === v;
                el.classList.toggle('active', on);
                const chk = el.querySelector('.chk');
                if (chk) chk.style.opacity = on ? '1' : '0';
                if (on) { const sp = el.querySelector('.dd-label'); label = sp ? sp.textContent : v; }
            });
            const text = document.getElementById(textId);
            if (text && label != null) text.textContent = label;
        }

        // 存储 Ideogram4 JSON 提示词
        let ideogram4JsonPrompt = '';
        let ideogram4Quality = localStorage.getItem('ideogram4_quality') || 'Default';

        function setIdeogram4Quality(q) {
            ideogram4Quality = q;
            localStorage.setItem('ideogram4_quality', q);
            updateQualityDropdown({ menuId: 'qualityMenu', textId: 'qualityText', value: q, options: IDEOGRAM4_QUALITY_OPTIONS });
        }


        // local 模式比例/分辨率：复用通用 renderDropdown，选择逻辑仍走 GenerationControls 原生 selectRatio/selectRes
        // （它们负责更新按钮文字、active 态与关闭菜单）；这里只做薄封装把单值参数补全/转类型
        function toggleRatioMenu() { if (!compactRatioToggle()) toggleMenu('ratioMenu'); }
        function toggleResMenu() { if (!compactResToggle()) toggleMenu('resMenu'); }
        function localSelectRatio(label) {
            const r = CLOUD_RATIO_OPTIONS.find(function (x) { return x.l === label; });
            if (r) GenerationControls.selectRatio(label, r.w, r.h);
        }
        function localSelectRes(res) {
            GenerationControls.selectRes(parseInt(res, 10) || 1);
        }

        // 本地工作流分辨率能力表（数据驱动）：默认 2K，只有确认能原生直出高分辨率的工作流才放开 3K/4K。
        // 以后新增支持 4K 的模型只需往这张表加一条，不用改下拉、尺寸计算或后端。
        const LOCAL_RES_CAPABILITY = [
            { pattern: /minimax-h3-image/i, max: 4 }
        ];
        function localMaxRes() {
            const name = String(currentWorkflow || '');
            const hit = LOCAL_RES_CAPABILITY.find(c => c.pattern.test(name));
            return hit ? hit.max : 2;
        }

        // MiniMax H3 Image 图像编辑的输出尺寸模式（参考官方双模式工作流升级）：
        //   follow = 跟随参考图1 自动推导（width/height=0，升级前的原行为，分辨率档位不生效）
        //   custom = 参考图1 先归一到 4MP 并对齐 32，输出尺寸改用界面上的 1K/2K/3K/4K 档位
        // 仅 MiniMax H3 本地工作流显示开关；状态跨重启持久化，其余模型完全不受影响。
        const H3_EDIT_SIZE_KEY = 'h3_edit_size_mode';
        let h3EditSizeMode = 'follow';
        try { h3EditSizeMode = localStorage.getItem(H3_EDIT_SIZE_KEY) === 'custom' ? 'custom' : 'follow'; } catch (e) {}
        function toggleH3EditSize() {
            h3EditSizeMode = h3EditSizeMode === 'custom' ? 'follow' : 'custom';
            try { localStorage.setItem(H3_EDIT_SIZE_KEY, h3EditSizeMode); } catch (e) {}
            updateH3EditSizeUI();
        }
        function updateH3EditSizeUI() {
            const btn = document.getElementById('h3EditSizeBtn');
            const txt = document.getElementById('h3EditSizeText');
            if (!btn || !txt) return;
            const on = h3EditSizeMode === 'custom';
            txt.textContent = on ? '自定尺寸' : '跟随原图';
            btn.classList.toggle('is-in-use', on);
            btn.setAttribute('aria-pressed', String(on));
            btn.title = on
                ? '图像编辑按当前分辨率档位出图，参考图1 先归一到 4MP 并对齐 32；纯文生图不受影响（点击切回跟随原图）'
                : '图像编辑输出尺寸跟随参考图1，分辨率档位不生效；纯文生图始终按档位出图（点击改用自定尺寸）';
        }
        function h3EditSizeControlHtml() {
            if (currentEngine !== 'local' || !/minimax-h3-image/i.test(String(currentWorkflow || ''))) return '';
            return `<div class="anima-ctrl-wrap"><button type="button" id="h3EditSizeBtn" class="anima-ctrl" onclick="toggleH3EditSize()" aria-pressed="false" title="图像编辑输出尺寸模式">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>
                <span id="h3EditSizeText">跟随原图</span>
            </button></div>`;
        }

        // 速度模式（画质档位）：同一模型的多份工作流文件（-fast / -turbo / -4step / -6step，
        // 或 config.json 里显式写的 "tier"）就是不同速度档。归并与去重统一交给
        // ModelPicker.tierOptions（画布节点、其它宿主用的是同一份），这里只负责渲染下拉。
        function localTierOptions() {
            if (currentEngine !== 'local' || !window.ModelPicker) return [];
            return window.ModelPicker.tierOptions(localWorkflowList(), currentWorkflow);
        }
        function localTierHtml() {
            const options = localTierOptions();
            if (options.length < 2) return '';
            return renderQualityDropdown({
                btnId: 'tierBtn',
                textId: 'tierText',
                menuId: 'tierMenu',
                menuClass: '',
                value: currentWorkflow,
                options: options,
                dataKey: 'tier-key',
                onChange: 'setLocalTier',
                toggleFn: 'toggleMenu'
            });
        }
        // 切档 = 换同一模型另一份工作流文件；switchWorkflow 内部会重建参数面板与档位选中态
        function setLocalTier(name) {
            if (!name || name === currentWorkflow) return;
            switchWorkflow(name);
            setActiveMenuItem('modelMenu', 'model-key', name);
            updateUnifiedModelLabel();
            renderUnifiedModelMenu();
        }

        function updateParamsUI() {
            const el = document.getElementById('dynamicParams');
            const ctrlEl = document.getElementById('animaControls');
            const isLocal = currentEngine === 'local';
            const isIdeogram4 = currentWorkflow.toLowerCase().includes('ideogram4');
            // Ideogram4 模式自动切换预设
            if (isIdeogram4 && typeof spPickerSelect === 'function') {
                // 延迟执行，确保预设列表已加载
                setTimeout(() => {
                    if (spPickerSelectedId !== 'ideogram4') {
                        spPickerLoadPresets().then(() => {
                            const hasIdeogram4Preset = spPickerPresets.some(p => p.id === 'ideogram4');
                            if (hasIdeogram4Preset) spPickerSelect('ideogram4');
                        });
                    }
                }, 100);
            }
            // 角色/画师：ComfyUI(local) 模式下所有工作流都显示
            const tagSwitch = document.getElementById('animaTagSwitcher');
            if (isLocal) {
                if (tagSwitch) tagSwitch.style.display = '';
                el.innerHTML = `
                <div class="flex flex-col gap-2">
                    <div id="presetTags" class="preset-tags"></div>
                </div>`;
            } else {
                if (tagSwitch) tagSwitch.style.display = 'none';
                el.innerHTML = '';
            }

            // 比例和分辨率：所有模式共享，放在生成按钮左侧
            if (ctrlEl) {
                let qualityHtml = '';
                if (isIdeogram4) {
                    qualityHtml = `
                        <!-- 质量控制 -->
                        ${renderQualityDropdown({
                            btnId: 'qualityBtn',
                            textId: 'qualityText',
                            menuId: 'qualityMenu',
                            menuClass: '',
                            value: ideogram4Quality,
                            options: IDEOGRAM4_QUALITY_OPTIONS,
                            onChange: 'setIdeogram4Quality',
                            toggleFn: 'toggleMenu'
                        })}`;
                }
                // 分辨率档位按当前引擎 / 工作流能力动态生成：MiniMax H3 可到 4K，其余本地模型保持 2K。
                // 从高分辨率模型切回普通模型时自动回落，避免 localStorage 残留的 4K 被带到不支持的模型上。
                const _maxRes = isLocal ? localMaxRes() : 4;
                if (typeof GenerationControls.setResMax === 'function') GenerationControls.setResMax(_maxRes);
                if (isLocal && GenerationControls.getState().res > _maxRes) {
                    GenerationControls.setState({ res: _maxRes });
                    try { localStorage.setItem('anima_res', String(_maxRes)); } catch (e) {}
                }
                const _gc = GenerationControls.getState();
                const resOpts = [];
                for (let i = 1; i <= _maxRes; i++) resOpts.push({ value: String(i), label: i + 'K' });
                const ratioOpts = CLOUD_RATIO_OPTIONS.map(function (r) {
                    return { value: r.l, label: r.l, icon: ratioIconHtml(r.w, r.h) };
                });
                const ratioLabel = _gc.ratioW + ':' + _gc.ratioH;
                const tierHtml = isLocal ? localTierHtml() : '';
                ctrlEl.innerHTML = `
                        <!-- 比例（与在线API 复用同一 renderDropdown；dataKey=ratio-key 兼容 GenerationControls 的 active 同步） -->
                        ${renderDropdown({ btnId: 'ratioBtn', textId: 'ratioText', menuId: 'ratioMenu', menuClass: '', value: ratioLabel, options: ratioOpts, dataKey: 'ratio-key', onChange: 'localSelectRatio', toggleFn: 'toggleRatioMenu', iconSvg: ICON.ratio, grid: true })}
                        ${tierHtml}
                        ${qualityHtml}
                        <!-- 分辨率 -->
                        ${renderDropdown({ btnId: 'resBtn', textId: 'resText', menuId: 'resMenu', menuClass: '', value: String(_gc.res), options: resOpts, dataKey: 'res-key', onChange: 'localSelectRes', toggleFn: 'toggleResMenu', iconSvg: ICON.res })}
                        <!-- MiniMax H3 图像编辑：输出尺寸跟随参考图 / 自定档位 -->
                        ${h3EditSizeControlHtml()}`;
                updateH3EditSizeUI();
            }
            setTimeout(updateSeedUI, 0);
        }

        // === 种子模式（已移至 generation-controls.js） ===

        // === 提示词预设（通过预设选择器管理） ===
        function getActivePresetPrompts() {
            // 从当前 prompt 文本中反推还保留着的预设，而不是依赖可能过期的 presetPickerSelected
            const promptInput = document.getElementById('prompt');
            if (!promptInput) return '';
            const currentText = promptInput.value.trim();
            if (!currentText) return '';
            const currentLower = currentText.toLowerCase();
            // 只返回 prompt 文本仍然完整存在于输入中的预设
            return (presetPickerSelected || []).filter(p => {
                const pt = (p.prompt || '').trim();
                if (!pt) return false;
                return currentLower.includes(pt.toLowerCase());
            }).map(p => p.prompt).filter(Boolean).join(', ');
        }

        // === 清空提示词 ===
        function clearPrompt() {
            const promptInput = document.getElementById('prompt');
            if (!promptInput) return;
            promptInput.value = '';
            promptInput.dispatchEvent(new Event('input', { bubbles: true }));
            if (typeof updatePromptTags === 'function') updatePromptTags();
            // 同步清空参考图(左铡堆叠 + 提示词框里残留的 ref-chip)
            if (typeof _refImgMgr !== 'undefined' && _refImgMgr && typeof _refImgMgr.clear === 'function') {
                _refImgMgr.clear();
            }
            promptInput.focus();
        }

        // === 参考图管理（由 ref-image-manager.js 提供） ===
        let _refImgMgr = null;
        function initRefImageManager() {
            if (_refImgMgr) return;
            var container = document.getElementById('refImagePreview');
            if (!container) return;
            _refImgMgr = new RefImageManager(container, {
                inputId: 'refImageInput',
                promptEl: document.getElementById('prompt'),
                enablePromptDrop: true,
                getReverseOptions: function () {
                    return (typeof _buildReverseOpts === 'function') ? _buildReverseOpts() : { mode: 'caption', targetStyle: '', provider: 'auto', visionProviderId: '' };
                },
                onReverseApply: function (text, applyMode) {
                    var ta = document.getElementById('prompt');
                    if (!ta) return;
                    if (applyMode === 'append' && ta.value.trim()) {
                        ta.value = ta.value.trim() + ', ' + text;
                    } else {
                        ta.value = text;
                    }
                    ta.dispatchEvent(new Event('input', { bubbles: true }));
                    if (window.updatePromptTags) window.updatePromptTags();
                },
                onChange: function () {
                    if (!document.body.classList.contains('chat-layout')) refImageAutoSwitch();
                    window.dispatchEvent(new Event('chat-reference-upload-changed'));
                    if (typeof updatePickerButtonsHighlight === 'function') updatePickerButtonsHighlight();
                }
            });
            window._refImgMgr = _refImgMgr;

            // 提示词框拖入由 RefImageManager(enablePromptDrop) 统一接管：
            // 支持本地图片文件 + 网页/聊天记录图片 URL，并把 chip 插到松手位置。
            // 旧版只绑 .prompt-wrapper、只认 dataTransfer.files 且固定追加到末尾，已移除。
        }
        document.addEventListener('DOMContentLoaded', initRefImageManager);

        /* ---------- 资产库：选图回调（UI/删除/去重已拆分到 /static/modules/asset-library.js?v=20261119002） ---------- */
        // 作为 AssetLibrary 的 onApply 回调：把选中的资产图 URL 转成 File，加入参考图管理器
        function applyAssetToRef(url, name) {
            var mgr = window._refImgMgr || _refImgMgr;
            if (!mgr) return;
            fetch(url).then(function (r) { return r.blob(); }).then(function (blob) {
                var ext = (name || 'image').split('.').pop() || 'png';
                var file = new File([blob], name || ('asset.' + ext), { type: blob.type || 'image/' + ext });
                mgr.addFiles([file]);
            }).catch(function () {
                UIKit.toast('无法加载资产图片', { type: 'error' });
            });
        }

        // ── prompt 输入框兼容层（textarea → contenteditable） ──
        // 让 ta.value 之类的老代码继续工作
        (function () {
            function sync(el) { el.textContent = el.textContent.replace(/`/g, ''); }
            function init() {
                var el = document.getElementById('prompt');
                if (!el || el._compatReady) return;
                el._compatReady = true;

                // 工具：从 prompt 中收集所有 ref chip（保留它们）
                function preserveChips() {
                    return Array.prototype.slice.call(el.querySelectorAll('.ref-chip'));
                }

                // 工具：恢复 chips 到 prompt 开头
                function restoreChips(chips) {
                    if (!chips || chips.length === 0) return;
                    // 把每个 chip 重新塞到 prompt 第一个文字节点之前
                    var firstText = null;
                    for (var i = 0; i < el.childNodes.length; i++) {
                        if (el.childNodes[i].nodeType === 3) { firstText = el.childNodes[i]; break; }
                    }
                    chips.forEach(function (chip) {
                        el.insertBefore(chip, firstText);
                    });
                    // 每个 chip 后补一个空格
                    chips.forEach(function (chip) {
                        if (chip.nextSibling && chip.nextSibling.nodeType === 3) return;
                        el.insertBefore(document.createTextNode(' '), chip.nextSibling);
                    });
                }

                // .value getter/setter
                Object.defineProperty(el, 'value', {
                    get: function () {
                        // 收集所有后代文本节点（剔除 .ref-chip 子树里的文本）
                        // 修复：从网页/Notion 等富文本源粘贴时，浏览器会把文本包在 <div>/<span> 里，
                        //       只看直接子节点会返回空字符串，触发"请输入提示词"
                        var out = '';
                        var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
                            acceptNode: function (n) {
                                var p = n.parentNode;
                                while (p && p !== el) {
                                    if (p.nodeType === 1 && p.classList && p.classList.contains('ref-chip')) {
                                        return NodeFilter.FILTER_REJECT;
                                    }
                                    p = p.parentNode;
                                }
                                return NodeFilter.FILTER_ACCEPT;
                            }
                        }, false);
                        var tn;
                        while ((tn = walker.nextNode())) out += tn.nodeValue;
                        return out;
                    },
                    set: function (v) {
                        // 关键修复：保留 .ref-chip 节点，只清掉文字节点
                        var savedChips = preserveChips();
                        var vStr = v == null ? '' : String(v);
                        // 清掉所有非 ref-chip 子节点（连包裹的 <div>/<span> 一起清）
                        Array.prototype.slice.call(el.childNodes).forEach(function (n) {
                            if (n.nodeType === 1 && n.classList && n.classList.contains('ref-chip')) return;
                            el.removeChild(n);
                        });
                        // 插入新文字
                        if (vStr) el.appendChild(document.createTextNode(vStr));
                        // 恢复 chips
                        restoreChips(savedChips);
                        if (typeof updatePromptTags === 'function') updatePromptTags();
                    }
                });

                var promptSyncTimer = 0;
                function schedulePromptSync() {
                    if (el._composing) return;
                    clearTimeout(promptSyncTimer);
                    promptSyncTimer = setTimeout(function () {
                        if (el._composing) return;
                        if (typeof updatePromptTags === 'function') updatePromptTags();
                        if (typeof syncPickerStatesFromPrompt === 'function') syncPickerStatesFromPrompt();
                        if (typeof PromptTranslateUI !== 'undefined' && typeof PromptTranslateUI.updateVisibility === 'function') {
                            PromptTranslateUI.updateVisibility();
                        }
                    }, 160);
                }
                window.schedulePromptSync = schedulePromptSync;
                el.addEventListener('compositionstart', function () { el._composing = true; });
                el.addEventListener('compositionend', function () {
                    el._composing = false;
                    schedulePromptSync();
                });

                // input 事件触发标签刷新。组词过程中不碰输入框，避免中文输入被拆成一字一字。
                el.addEventListener('input', function () {
                    if (el._composing) return;
                    var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null, false);
                    var n;
                    while ((n = walker.nextNode())) {
                        if (n.nodeValue.indexOf('`') >= 0) n.nodeValue = n.nodeValue.replace(/`/g, '');
                    }
                    schedulePromptSync();
                });

                // 强制粘贴为纯文本，避免富文本包在 <div>/<span> 里让 .value 读不到
                el.addEventListener('paste', function (e) {
                    if (!e.clipboardData && !window.clipboardData) return;
                    var imageFiles = [];
                    if (document.body.classList.contains('chat-layout') && e.clipboardData) {
                        imageFiles = Array.from(e.clipboardData.items || []).filter(function (item) {
                            return item.kind === 'file' && item.type && item.type.indexOf('image/') === 0;
                        }).map(function (item) { return item.getAsFile(); }).filter(Boolean);
                        if (imageFiles.length && !e.__refPasteHandled && typeof initRefImageManager === 'function') {
                            e.__refPasteHandled = true;
                            initRefImageManager();
                            // 图片 chip 插到当前光标/选区处，而不是追加到提示词末尾
                            var pasteRange = null;
                            try {
                                var pasteSel = window.getSelection();
                                if (pasteSel && pasteSel.rangeCount > 0) {
                                    var pr = pasteSel.getRangeAt(0);
                                    if (el.contains(pr.startContainer)) pasteRange = pr.cloneRange();
                                }
                            } catch (_) {}
                            if (window._refImgMgr) window._refImgMgr.addFiles(imageFiles, { insertRange: pasteRange });
                        }
                        if (imageFiles.length) e.stopPropagation();
                    }
                    e.preventDefault();
                    var text = '';
                    if (e.clipboardData) {
                        text = e.clipboardData.getData('text/plain') || '';
                    } else if (window.clipboardData) {
                        text = window.clipboardData.getData('text') || '';
                    }
                    text = text.replace(/`/g, '');
                    if (!text) return;
                    // 在当前光标/选区位置插入纯文本：若选中了文字则先删除选区，实现“覆盖”而非“追加”
                    var sel = window.getSelection();
                    if (sel && sel.rangeCount > 0) {
                        var range = sel.getRangeAt(0);
                        // 删除选区内容（select-all 粘贴即整段替换；纯光标态删除为空操作）
                        range.deleteContents();
                        var node = document.createTextNode(text);
                        range.insertNode(node);
                        range.setStartAfter(node);
                        range.collapse(true);
                        sel.removeAllRanges();
                        sel.addRange(range);
                    } else {
                        // 退化：没有选区信息，整体替换（setter 会保留 ref-chip 到首部）
                        el.value = text;
                    }
                    // 通知其他监听器（updatePromptTags / syncPickerStatesFromPrompt）
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                });

                function textOffset(container, offset) {
                    var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
                        acceptNode: function (n) {
                            var p = n.parentNode;
                            while (p && p !== el) {
                                if (p.nodeType === 1 && p.classList && p.classList.contains('ref-chip')) return NodeFilter.FILTER_REJECT;
                                p = p.parentNode;
                            }
                            return NodeFilter.FILTER_ACCEPT;
                        }
                    }, false);
                    var count = 0;
                    var node;
                    while ((node = walker.nextNode())) {
                        if (node === container) return count + Math.min(offset, node.nodeValue.length);
                        count += node.nodeValue.length;
                    }
                    if (container === el) {
                        var children = el.childNodes;
                        var acc = 0;
                        for (var i = 0; i < offset && i < children.length; i++) {
                            var child = children[i];
                            if (child.nodeType === 1 && child.classList && child.classList.contains('ref-chip')) continue;
                            acc += (child.textContent || '').length;
                        }
                        return acc;
                    }
                    return null;
                }
                function rememberPromptCaret() {
                    var sel = window.getSelection();
                    if (!sel || !sel.rangeCount) return;
                    var range = sel.getRangeAt(0);
                    if (!el.contains(range.startContainer)) return;
                    var pos = textOffset(range.startContainer, range.startOffset);
                    if (pos == null) return;
                    var len = String(el.value || '').length;
                    el._promptCaret = Math.max(0, Math.min(pos, len));
                }
                function placePromptCaret(index) {
                    var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
                        acceptNode: function (n) {
                            var p = n.parentNode;
                            while (p && p !== el) {
                                if (p.nodeType === 1 && p.classList && p.classList.contains('ref-chip')) return NodeFilter.FILTER_REJECT;
                                p = p.parentNode;
                            }
                            return NodeFilter.FILTER_ACCEPT;
                        }
                    }, false);
                    var node;
                    var rest = index;
                    while ((node = walker.nextNode())) {
                        if (rest <= node.nodeValue.length) {
                            var range = document.createRange();
                            range.setStart(node, rest);
                            range.collapse(true);
                            var sel = window.getSelection();
                            sel.removeAllRanges();
                            sel.addRange(range);
                            return;
                        }
                        rest -= node.nodeValue.length;
                    }
                }
                el.addEventListener('keyup', rememberPromptCaret);
                el.addEventListener('mouseup', rememberPromptCaret);
                el.addEventListener('focus', rememberPromptCaret);
                document.addEventListener('selectionchange', rememberPromptCaret);
                window.applyPromptTokensAtCaret = function (lastApplied, nextTokens) {
                    var text = String(el.value || '');
                    var caret = (typeof el._promptCaret === 'number') ? el._promptCaret : text.length;
                    if (caret < 0 || caret > text.length) caret = text.length;
                    var next = [];
                    var seen = {};
                    (nextTokens || []).forEach(function (token) {
                        var s = String(token || '').trim();
                        if (!s || seen[s.toLowerCase()]) return;
                        seen[s.toLowerCase()] = 1;
                        next.push(s);
                    });
                    var nextLower = {};
                    next.forEach(function (s) { nextLower[s.toLowerCase()] = 1; });
                    var remove = {};
                    var lastList = [];
                    if (lastApplied && typeof lastApplied.forEach === 'function') lastApplied.forEach(function (token) { lastList.push(token); });
                    lastList.forEach(function (token) {
                        var key = String(token || '').trim().toLowerCase();
                        if (key && !nextLower[key]) remove[key] = 1;
                    });
                    var pieces = [];
                    var i = 0;
                    while (i < text.length) {
                        if (text.charAt(i) === ',') {
                            i++;
                            while (i < text.length && (text.charAt(i) === ' ' || text.charAt(i) === ',')) i++;
                            continue;
                        }
                        var start = i;
                        while (i < text.length && text.charAt(i) !== ',') i++;
                        var raw = text.slice(start, i);
                        var token = raw.trim();
                        if (!token || remove[token.toLowerCase()]) continue;
                        var lead = raw.length - raw.replace(/^\s+/, '').length;
                        var inner = caret - start - lead;
                        pieces.push({ token: token, start: start, caret: (caret >= start && caret <= i) ? Math.max(0, Math.min(token.length, inner)) : null });
                    }
                    var kept = pieces.map(function (p) { return p.token; });
                    var present = {};
                    kept.forEach(function (token) { present[token.toLowerCase()] = 1; });
                    var joined = kept.join(', ');
                    var caretOut = joined.length;
                    var used = 0;
                    pieces.some(function (p) {
                        if (caret < p.start) { caretOut = used; return true; }
                        if (p.caret != null) { caretOut = used + p.caret; return true; }
                        used += p.token.length + 2;
                        return false;
                    });
                    var adding = next.filter(function (token) { return !present[token.toLowerCase()]; });
                    if (adding.length) {
                        var insertion = adding.join(', ');
                        var left = joined.slice(0, caretOut).replace(/[\s,]+$/, '');
                        var right = joined.slice(caretOut).replace(/^[\s,]+/, '');
                        var bits = [];
                        if (left) bits.push(left);
                        bits.push(insertion);
                        if (right) bits.push(right);
                        joined = bits.join(', ');
                        caretOut = (left ? left.length + 2 : 0) + insertion.length;
                    }
                    el.value = joined;
                    el._promptCaret = caretOut;
                    placePromptCaret(caretOut);
                    setTimeout(function () { el._promptCaret = caretOut; }, 0);
                };

                // placeholder 通过 :empty::before 显示（CSS 已加）
            }
            if (document.readyState === 'loading') {
                document.addEventListener('DOMContentLoaded', init);
            } else {
                init();
            }
        })();

        function refImageHandleUpload(input) {
            initRefImageManager();
            if (_refImgMgr) _refImgMgr.upload();
        }

        function refImageAutoSwitch() {
            var count = _refImgMgr ? _refImgMgr.getCount() : 0;
            var hasRef = count > 0;
            if (/(qwen-image-2\.1(?:-fast|-turbo)?|moss-image-sft(?:-fast|-4step)?|flux3-klein)\.json$/i.test(currentWorkflow)) return;
            var isKrea2 = currentWorkflow.toLowerCase().includes('krea2');
            // Krea2 模式:导入参考图即走图片编辑工作流(单/双图),不切走模型
            if (isKrea2) {
                var rb = document.getElementById('refImageBtnText');
                if (rb) rb.textContent = hasRef ? ' 参考图(Krea2编辑)' : ' 参考图';
                return;
            }
            var target = hasRef ? 'anima_图生图.json' : 'text2image/z-image.json';
            if (currentWorkflow !== target) {

                switchWorkflow(target);
            }
        }

        // === 比例/分辨率/尺寸计算（已移至 generation-controls.js） ===
        // 保留点击外部关闭菜单的统一处理
        document.addEventListener('click', (e) => {
            if (!e.target.closest('.anima-ctrl-wrap')) closeAllMenus();
        });

                // 兼容旧引用（空操作，进度已由 CardProgress 管理）
        function startProgress() {}
        function hideProgress() {}
        function updateRealProgress() {}
        function completeProgress() {}

                async function saveToUserOutput(comfyUrl, featureName) {
            return ComfyOutput.save(comfyUrl, featureName, true);
        }

        // tag 分隔符：英文逗号 + 中文标点（顿号、；，）
        const PROMPT_TAG_SPLITTER = /[，,、；;]/;

        // 上传参考图到 ComfyUI 并返回 comfy_name 列表(按图片缓存,避免重复上传)
        // 供 Krea2 图片编辑工作流注入 LoadImage 节点使用
        async function ensureRefComfyNames(explicitRefs) {
            const imgs = Array.isArray(explicitRefs) ? explicitRefs : (_refImgMgr ? _refImgMgr.getFiles() || [] : []);
            const names = [];
            for (const img of imgs) {
                if (img._comfyName) { names.push(img._comfyName); continue; }
                const fd = new FormData();
                let file = img.file;
                if (!file && img.url) {
                    const response = await fetch(img.url);
                    if (!response.ok) throw new Error('无法读取参考图');
                    file = new File([await response.blob()], 'reference.png', { type:response.headers.get('content-type') || 'image/png' });
                }
                if (!file) throw new Error('参考图不可用');
                fd.append('files', file);
                const res = await fetch('/api/upload', { method: 'POST', body: fd });
                if (!res.ok) throw new Error('参考图上传失败: ' + res.status);
                const data = await res.json();
                const f = data.files && data.files[0];
                if (!f || !f.comfy_name) throw new Error('参考图上传未返回文件名');
                img._comfyName = f.comfy_name;
                names.push(f.comfy_name);
            }
            return names;
        }

        // 文生图和对话共用参考图编辑绑定，避免选中模型与实际工作流分叉。

        // === 主渲染逻辑 ===
        // 多列（column-count）瀑布流在动态插入/移除卡片后，Chromium 常不重算列碎片，
        // 导致新卡片与已有卡片视觉重叠。统一收口：插入或替换节点后强制重新分栏。
        // 通过临时把 column-count 改为 1 → 读 offsetHeight 触发同步重排 → 还原，
        // 整个过程在同一个任务内完成，不会产生中间帧（无闪烁）。
        function forceMasonryReflow(container) {
            if (!container || !container.isConnected) return;
            const prev = container.style.columnCount;
            container.style.columnCount = '1';
            void container.offsetHeight;
            container.style.columnCount = prev;
        }

        // 兜底自愈：任何路径往瀑布流里插/删节点，都自动触发一次重排（按帧去抖）
        var _masonryReflowTimer = null;
        function scheduleMasonryReflow() {
            if (_masonryReflowTimer) return;
            _masonryReflowTimer = requestAnimationFrame(() => {
                _masonryReflowTimer = null;
                forceMasonryReflow(document.getElementById('masonry'));
            });
        }

        function createStudioPlaceholder(ratio) {
            const placeholder = document.createElement('div');
            placeholder.className = 'masonry-item bg-gray-50 flex flex-col items-center justify-center border-dashed border-2 border-gray-200';
            placeholder.style.minHeight = '180px';
            placeholder.style.aspectRatio = ratio || '1 / 1';
            placeholder.style.transition = 'all 0.4s ease';
            placeholder.innerHTML = (typeof CardProgress !== 'undefined') ? CardProgress.HTML : '';
            return placeholder;
        }
        window.createStudioPlaceholder = createStudioPlaceholder;

        async function handleRender() {
            const chatTask = window.__chatGenerationTask;
            chatTask?.check();
            if ((chatTask?.snapshot?.engine || currentEngine) === 'local') {
                if (!chatTask?.snapshot?.lockedWorkflow) syncVisibleModels();
                if (!(chatTask?.snapshot?.lockedWorkflow || currentWorkflow)) { if (chatTask) throw new Error('请先启用一个 ComfyUI 模型'); UIKit.toast('请先在设置 → ComfyUI → 模型中启用要显示的模型', { type: 'info' }); return; }
            }
            const queuedPrompt = String(window.__chatRenderPrompt || '');
            window.__chatRenderPrompt = '';
            // 生成前同步提示词 → 各选择器状态（确保粘贴的 LoRA 触发词能被检测到）
            if (!queuedPrompt && typeof syncPickerStatesFromPrompt === 'function') {
                syncPickerStatesFromPrompt();
            }
            // 方案功能：如果 🎲 开关已开启，每次生成前自动应用激活方案
            if (!queuedPrompt && typeof RandomPrompt !== 'undefined' && RandomPrompt.isRandomEnabled()) {
                const randomResult = await RandomPrompt.applyAutoRandom();
                if (randomResult && randomResult.positive) {
                    const promptEl = document.getElementById('prompt');
                    // 替换提示词（而不是追加）
                    promptEl.value = randomResult.positive;
                    promptEl.dispatchEvent(new Event('input'));
                    // LoRA：必须等 prompt 框被新 positive 覆盖后再调，否则触发词会被覆盖
                    if (randomResult.plan && randomResult.plan.loras) {
                        RandomPrompt.applyLoras(randomResult.plan.loras);
                    }
                }
            }

            const prompt = (queuedPrompt || document.getElementById('prompt').value).trim();
            if (!prompt) { UIKit.toast("请输入提示词", { type: "info" }); return; }
            // 在线API 引擎：走多协议在线分发器（/api/online-image）
            if ((chatTask?.snapshot?.engine || currentEngine) === 'cloud') return handleRenderCloud(prompt);
            const taskRefs = window.__chatRenderRefs;
            window.__chatRenderRefs = null;
            // 生成时剔除 LoRA 触发词：触发词用于提示词框显示，但不应送到 ComfyUI 作为文字提示
            let cleanPrompt = prompt;
            if (typeof loraState !== 'undefined' && typeof _loraCollectTriggerWords === 'function') {
                const loraWords = _loraCollectTriggerWords(loraState.active);
                if (loraWords.length > 0) {
                    const parts = splitPrompt(cleanPrompt);
                    const lowerLoraWords = new Set(loraWords.map(w => w.toLowerCase()));
                    const filtered = parts.filter(p => !lowerLoraWords.has(p.toLowerCase()));
                    cleanPrompt = filtered.join(', ');
                }
            }

            // 不再锁定按钮，允许连续点击排队
            const chatResultTarget = window.__chatResultTarget;
            const generationStartedAt = Date.now();
            startProgress();
            // 锁定当前工作流，生成期间切换模型不影响保存路径
            const lockedWorkflow = chatTask?.snapshot?.lockedWorkflow || currentWorkflow;
            const lockedUnetModel = chatTask?.snapshot?.unet || selectedUnetModel;
            // 实际提交的工作流名: krea2 有参考图时会切换到 image-edit 工作流,这里记录真实使用的文件
            let actualWorkflowName = lockedWorkflow;
            // feature 由 model-features.js 决定：已登记的走映射表，未登记的按工作流名自动推导
            const lockedFeatureName = (window.ModelFeatures && window.ModelFeatures.featureForWorkflow(lockedWorkflow)) || 'zimage';

            // 按当前生成分辨率设置 placeholder 宽高比，过渡时无尺寸跳变
            const _aspectSize = (chatTask?.snapshot?.size || getAnimaSize());
            const _aspectRatio = _aspectSize.width + ' / ' + _aspectSize.height;
            let chatPollTimer = null;
            const placeholder = createStudioPlaceholder(_aspectRatio);
            const _masonryEl = document.getElementById('masonry');
            _masonryEl.prepend(placeholder);
            forceMasonryReflow(_masonryEl);

            try {
                const _gc = chatTask?.snapshot?.controls || GenerationControls.getState();
                const seed = chatTask?.snapshot?.seed ?? ((_gc.seedMode === 'fixed' && _gc.fixedSeed > 0) ? _gc.fixedSeed : Math.floor(Math.random() * 10**15));
                let workflow;
                if (chatTask?.snapshot?.workflow) {
                    workflow = ChatTasks.clone(chatTask.snapshot.workflow);
                    actualWorkflowName = chatTask.snapshot.actualWorkflowName;
                } else {
                const built = await ImageGenerationWorkflow.build({
                    workflowName:lockedWorkflow,prompt:cleanPrompt,seed,size:chatTask?.snapshot?.size || getAnimaSize(),
                    controls:_gc,unet:lockedUnetModel,refs:taskRefs,referenceNames:ensureRefComfyNames,h3EditSizeMode,
                    loras:chatTask?.snapshot?.loras || loraState.active,
                    negative:chatTask?.snapshot?.negative ?? document.getElementById('extraNegativePrompt')?.value?.trim(),
                    presetPrompts:getActivePresetPrompts(),structuredPrompt:ideogram4JsonPrompt,
                    qualities:{ideogram:ideogram4Quality}
                });
                workflow=built.workflow;actualWorkflowName=built.name;
                // LoRA 触发词已在选择器勾选/取消时实时同步到提示词框，此处无需重复添加

                }
                if (chatTask?.snapshot?.sampling) ChatParameters.applySampling(workflow, chatTask.snapshot.sampling);
                chatTask?.check();
                if (chatTask && !chatTask.snapshot.workflow) Object.assign(chatTask.snapshot, {
                    workflow:ChatTasks.clone(workflow), seed, actualWorkflowName
                });
                chatTask?.setStage('排队中');
                // 为本次任务生成独立 ID
                const taskPid = generateUUID();

                // 提交任务到 ComfyUI，捕获真实的 prompt_id
                const replacements = await resolveWorkflowModels(workflow);
                if (replacements.length) {
                    const model = replacements[0].replacement;
                    _setSavedUnetForWorkflow(lockedWorkflow, model);
                    if (currentWorkflow === lockedWorkflow) selectedUnetModel = model;
                    if (typeof pickerShowToast === 'function') pickerShowToast('原模型已移除，已自动替换为：' + model, 'warn');
                }
                chatTask?.check();
                if (chatTask) chatTask.snapshot.workflow = ChatTasks.clone(workflow);
                const submitRes = await fetch('/api/comfyui/prompt', {
                    method: 'POST', headers: {'Content-Type':'application/json'},
                    body: JSON.stringify({ prompt: workflow, client_id: CLIENT_ID, prompt_id: taskPid })
                });
                if (!submitRes.ok) {
                    const raw = await submitRes.text();
                    let reason = raw;
                    try {
                        const detail = JSON.parse(raw);
                        const errors = Object.entries(detail.node_errors || {}).flatMap(([id, node]) => (node.errors || []).map(error => '节点 ' + id + '：' + (error.details || error.message)));
                        reason = errors.join('；') || detail.error?.message || raw;
                    } catch (e) {}
                    throw new Error('提交失败：' + reason);
                }
                const submitResult = await parseJsonResponse(submitRes, 'ComfyUI 任务提交');
                const realPromptId = submitResult.prompt_id;
                if (chatTask) {
                    chatTask.promptId = realPromptId; chatTask.clientId = CLIENT_ID;
                    if (chatTask.cancelled) { await chatTask.cancelRemote(); chatTask.check(); }
                }  // ComfyUI 返回的真正 prompt_id

                // 注册到共享 WebSocket 接收实时采样进度（百分比 0%~100%）
                // 先用 taskPid 注册（若 WS 在 submit 和 getRealId 之间发来 msg），
                // 拿到 realPromptId 后再补注册一次（ComfyUI 的 WS 消息带的是 realPromptId）
                _registerTask(taskPid, placeholder, null);

                // HTTP 轮询兜底（WS 连接失败或不可用时仍有进度显示）
                CardProgress.update(placeholder, { status: 'started' });
                let _pollDone = false;
                chatTask?.controller.signal.addEventListener('abort', () => { _pollDone = true; clearInterval(_pollTimer); }, { once:true });
                let _pollExecutingShown = false;
                const _pollTimer = chatPollTimer = setInterval(async () => {
                    if (_pollDone) return;
                    try {
                        const qr = await fetch('/api/comfyui/queue');
                        const qd = await qr.json();
                        const running = (qd.queue_running || []).some(item => item[1] === realPromptId);
                        if (running) chatTask?.setStage('生成中');
                        if (running > 0 && !_pollExecutingShown) {
                            _pollExecutingShown = true;
                            CardProgress.update(placeholder, { status: 'executing' });
                        }
                    } catch(e) {}
                }, 1000);

                // 拿到真实 prompt_id 后更新 WS 注册（ComfyUI WS 消息靠真实的 id 匹配）
                _registerTask(realPromptId, placeholder, null);

                // 后端 /api/generate 负责轮询 ComfyUI + 下载 + 保存 + 预生成缩略图
                const _sz = chatTask?.snapshot?.size || getAnimaSize();
                const res = await fetch('/api/generate', {
                    signal:chatTask?.controller.signal,
                    method: 'POST', headers: {'Content-Type':'application/json'},
                    body: JSON.stringify({
                        prompt: prompt,
                        width: chatTask?.snapshot?.region?.sourceWidth || _sz.width,
                        height: chatTask?.snapshot?.region?.sourceHeight || _sz.height,
                        type: lockedFeatureName,
                        client_id: CLIENT_ID,
                        workflow_data: workflow,
                        prompt_id: realPromptId,
                        feature: lockedFeatureName,
                        conversation_id: chatTask?.chatBind?.conversation_id || '',
                        message_id: chatTask?.chatBind?.message_id || ''
                    })
                });
                _pollDone = true;
                clearInterval(_pollTimer);
                if (!res.ok) throw new Error('生成失败: ' + await res.text());
                const data = await parseJsonResponse(res, '生成结果轮询(/api/generate)');
                if (data.error) throw new Error(data.error);

                chatTask?.check();
                chatTask?.setStage('正在保存');
                const localUrls = await ChatAssistant.composite((data.images || []).filter(u => u), chatTask?.snapshot?.region, chatTask?.controller.signal);
                if (localUrls.length === 0) throw new Error('未返回图片');
                console.log('[IMG-PERF] 后端返回本地 URL 数量:', localUrls.length);

                const _qs = Date.now();
                const record = {
                    timestamp: _qs,
                    prompt,
                    images: localUrls,
                    type: lockedFeatureName,
                    model: lockedFeatureName.toUpperCase(),
                    genParams: {
                        generation_time_ms: Date.now() - generationStartedAt,
                        edit_region: chatTask?.snapshot?.region ? ChatAssistant.region(chatTask.snapshot.region) : null,
                        workflow: actualWorkflowName,
                        seed: seed,
                        width: chatTask?.snapshot?.region?.sourceWidth || _sz.width,
                        height: chatTask?.snapshot?.region?.sourceHeight || _sz.height,
                        ratioW: _gc.ratioW,
                        ratioH: _gc.ratioH,
                        resolution: _gc.res,
                        batchCount: _gc.batchCount,
                        loras: (chatTask?.snapshot?.loras || loraState.active).map(l => ({ name: l.name, strength: l.strength })),
                        engine: 'local',
                    }
                };
                window.__chatGenRecords = window.__chatGenRecords || [];
                window.__chatGenRecords.unshift(record);
                window.dispatchEvent(new CustomEvent('studio-gen-complete', { detail: { record, target: chatResultTarget } }));
                // 先把卡片渲染到展示区(不阻塞在历史保存之后)
                if (window.GalleryList) GalleryList.pushNewImage(record, { _skipRender: true });
                CardProgress.update(placeholder, { status: 'complete' });
                if (placeholder.parentNode && window.GalleryCard && typeof window.GalleryCard.render === 'function') {
                    const tempContainer = document.createElement('div');
                    window.GalleryCard.render(Object.assign({ container: tempContainer, record, isNew: true }, { eagerFirstImage: true }));
                    const tempCard = tempContainer.querySelector('.masonry-item');
                    if (tempCard) {
                        tempCard.style.aspectRatio = _aspectRatio;
                        const _fullImg = tempCard.querySelector('img');
                        if (_fullImg) {
                            _fullImg.style.width = '100%';
                            _fullImg.style.height = 'auto';
                            _fullImg.style.aspectRatio = _aspectRatio;
                            _fullImg.style.objectFit = 'contain';
                            _fullImg.style.background = '#171717';
                        }
                        if (_fullImg && localUrls[0]) {
                            await CardProgress.imageReady(_fullImg, placeholder);
                            const progress = placeholder.querySelector('.card-progress');
                            if (progress) progress.remove();
                            placeholder.classList.remove('bg-gray-50', 'border-dashed', 'border-2', 'border-gray-200');
                            const _parent = placeholder.parentNode;
                            const _sibling = placeholder.nextSibling;
                            _parent?.insertBefore(tempCard, _sibling);
                            placeholder.remove();
                            forceMasonryReflow(_parent);
                            if (_fullImg.naturalWidth === 0) {
                                _fullImg.style.opacity = '0.4';
                                _fullImg.style.transition = 'opacity 0.15s ease';
                                _fullImg.addEventListener('load', function _onLoad() {
                                    _fullImg.style.opacity = '1';
                                    setTimeout(() => { _fullImg.style.transition = ''; }, 200);
                                    _fullImg.removeEventListener('load', _onLoad);
                                }, { once: true });
                            }
                        } else {
                            const _parent = placeholder.parentNode;
                            const _sibling = placeholder.nextSibling;
                            if (_parent) { _parent.insertBefore(tempCard, _sibling); placeholder.remove(); }
                        }
                    } else {
                        placeholder.remove();
                    }
                } else {
                    placeholder.remove();
                }
                // 历史保存放到后台,不再阻塞缩略图展示
                try {
                    const saving = fetch('/api/history/save', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(record)
                    });
                    if (chatTask) { const saved = await saving; if (!saved.ok) throw new Error('图片已生成，但历史保存失败'); }
                } catch(e) { if (chatTask) throw e; }
                hideProgress();
                // 自动生成完成回调
                window.__autoGenNotifyDone?.();
            } catch(e) {
                if (chatTask) { if (placeholder.parentNode) placeholder.remove(); throw e; }
                if (placeholder.parentNode) placeholder.remove();
                // 自动生成模式不弹 alert，通过回调通知
                if (window.__autoGenNotifyError) {
                    window.__autoGenNotifyError(e.message || '生成失败');
                } else {
                if (!document.body.classList.contains('chat-layout')) UIKit.toast(e.message || "生成失败", { type: 'error' });
                window.dispatchEvent(new CustomEvent('studio-gen-failed', { detail: { message: String(e.message || '生成失败').replace(/\s+/g, ' ').slice(0, 80) } }));
                }
            } finally {
                if (chatPollTimer) clearInterval(chatPollTimer);
                setTimeout(() => hideProgress(), 600);
                window.__autoGenNotifyFinally?.();
            }
        }

        /* ==================== 在线API 引擎（cloud） ==================== */
        let _cloudProviders = [];
        let _cloudCatalog = [];
        let _cloudProviderId = '';
        let _cloudModels = [];
        let _cloudModel = '';
        // 模型优先：选中的模型键（跨渠道聚合），后端按它挑渠道并在失败时自动换下一条。
        let _cloudModelKey = '';
        let _imageCatalog = [];
        let _imageCatalogPins = {};
        let _imageCatalogRoutes = {};
        let _cloudAutoRatio = false;
        let _cloudQuality = localStorage.getItem('zimage_cloud_quality') || 'medium';

        function cloudProtocol(id) {
            const p = _cloudProviders.find(function (x) { return x.id === id; });
            return (p && p.protocol) ? p.protocol : 'openai';
        }

        function cloudSize() {
            const s = getAnimaSize();
            return s.width + 'x' + s.height;
        }

        // 注：cloud 菜单已统一复用 generation-controls.js 的 toggleMenu / closeAllMenus
        // （见 cloudInitPanel 中的 GenerationControls.setMenuIds 注册），不再需要独立的 cloudToggleMenu

        async function cloudCollectRefs() {
            const out = [];
            const mgr = (typeof _refImgMgr !== 'undefined') ? _refImgMgr : null;
            if (!mgr || !mgr.getFiles) return out;
            const files = mgr.getFiles() || [];
            for (const it of files) {
                let url = it.url;
                if (url && url.startsWith('blob:')) {
                    try {
                        url = await new Promise(function (resolve) {
                            fetch(url).then(function (r) { return r.blob(); }).then(function (b) {
                                const fr = new FileReader();
                                fr.onloadend = function () { resolve(fr.result); };
                                fr.readAsDataURL(b);
                            }).catch(function () { resolve(url); });
                        });
                    } catch (e) {}
                }
                if (url) out.push({ url: url, name: it.name || '' });
            }
            return out;
        }

        function escMenuText(s) {
            return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
                return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch];
            });
        }
        function modelDisplayName(model, provider) {
            const labels = provider && provider.model_labels;
            const auto = provider && provider.model_labels_auto;
            const name = String((labels && labels[model]) || (auto && auto[model]) || '').trim();
            return name || model || '';
        }
        function cloudProviderOf(id) {
            return (_cloudCatalog || _cloudProviders || []).find(function (item) { return item.id === (id || _cloudProviderId); }) || null;
        }
        function updateUnifiedModelLabel() {
            const el = document.getElementById('unifiedModelText');
            if (!el) return;
            if (currentEngine !== 'cloud') { el.textContent = getCurrentModelMode() || '模型'; return; }
            const keyed = _cloudModelKey && (_imageCatalog.find(function (g) { return g.id === _cloudModelKey; }) || {}).label;
            el.textContent = keyed || modelDisplayName(_cloudModel, cloudProviderOf()) || '模型';
        }
        // 选模型即选一组渠道：先按后端排序落到首选渠道，其余交给失败跳过。
        function pickModelKey(key) {
            const group = (_imageCatalog || []).find(function (g) { return g.id === key; });
            const route = group && (group.preferred || (group.routes || [])[0]);
            if (!route) { UIKit.toast('该模型当前没有可用渠道', { type: 'info' }); return; }
            _cloudModelKey = key;
            _cloudProviderId = route.providerId;
            _cloudModel = route.upstreamModel;
            try {
                localStorage.setItem('zimage_cloud_provider', _cloudProviderId);
                localStorage.setItem('zimage_cloud_model', _cloudModel);
                localStorage.setItem('zimage_cloud_model_key', key);
            } catch (e) {}
            const pt = document.getElementById('cloudProviderText');
            const picked = _cloudProviders.find(function (x) { return x.id === _cloudProviderId; });
            if (pt) pt.textContent = (picked && (picked.name || picked.id)) || _cloudProviderId;
            if (currentEngine !== 'cloud') selectEngine('cloud');
            else cloudRefreshModels();
            cloudBuildProviderMenu();
            updateUnifiedModelLabel();
            closeUnifiedModelMenu();
        }
        function localWorkflowItems() {
            const seenTitles = new Set();
            const items = [];
            for (const m of (BUILTIN_WF_META || [])) {
                if (!m.has_unet || !ModelVisibility.isVisible('text:' + m.title)) continue;
                if (!String(m.name || '').startsWith('text2image/')) continue;
                if (window.ModelAvailability && !window.ModelAvailability.isWorkflowAvailable(m.name)) continue;
                if (seenTitles.has(m.title)) continue;
                seenTitles.add(m.title);
                items.push(m);
            }
            return items;
        }
        // 不过滤重复 title 的版本：多档模型（同 title、不同 -fast/-turbo 文件）
        // 要交给 ModelPicker 归并，这里提前去重会让它拿不到完整档位列表
        function localWorkflowList() {
            const items = [];
            for (const m of (BUILTIN_WF_META || [])) {
                if (!m.has_unet || !ModelVisibility.isVisible('text:' + m.title)) continue;
                if (!String(m.name || '').startsWith('text2image/')) continue;
                if (window.ModelAvailability && !window.ModelAvailability.isWorkflowAvailable(m.name)) continue;
                items.push(m);
            }
            return items;
        }
        function allLocalWorkflowItems() {
            const seenTitles = new Set();
            const items = [];
            for (const m of (BUILTIN_WF_META || [])) {
                if (!m.has_unet) continue;
                if (!String(m.name || '').startsWith('text2image/')) continue;
                if (seenTitles.has(m.title)) continue;
                seenTitles.add(m.title);
                items.push(m);
            }
            return items;
        }
        function menuProviders() {
            return (_cloudCatalog || _cloudProviders || []).filter(function (p) {
                if (!p || p.enabled === false) return false;
                if (window.ModelAvailability && !window.ModelAvailability.isProviderAvailable(p.id)) return false;
                if (p.image_models && p.image_models.length > 0) return true;
                // 内置平台没配置时不再兜底显示：modelscope 必须有 Key，jimeng 走 CLI 登录（只看启用状态）
                if (p.id === 'modelscope') return p.has_key === true;
                return p.id === 'jimeng';
            });
        }
        function syncVisibleModels() {
            if (!BUILTIN_WF_META.length) return;
            const visible = localWorkflowItems();
            const current = _wfMeta();
            if (!currentWorkflow || !visible.some(model => model.name === currentWorkflow || (current && model.title === current.title))) {
                const next = visible.length ? visible[0].name : '';
                if (next !== currentWorkflow) switchWorkflow(next);
            }
            renderModelMenu();
            renderUnifiedModelMenu();
            updateUnifiedModelLabel();
        }
        function modelsForProvider(p) {
            if (!p) return [];
            let models;
            if (p.id === _cloudProviderId && _cloudModels && _cloudModels.length) models = _cloudModels.slice();
            else if (p.image_models && p.image_models.length) models = p.image_models.slice();
            else if (p.id === 'modelscope') models = ['默认模型'];
            else if (p.id === 'jimeng') models = ['jimeng-图片2.1', 'jimeng-图片3.0'];
            else models = [];
            const av = window.ModelAvailability;
            return av ? av.filterModels('image', p.id, models) : models;
        }
        function closeUnifiedModelMenu() {
            const menu = document.getElementById('unifiedModelMenu');
            if (!menu) return;
            menu.classList.remove('force-open');
            menu.classList.remove('is-open');
            if (menu.style.display) menu.style.display = '';
        }
        function placeUnifiedModelMenu() {
            const menu = document.getElementById('unifiedModelMenu');
            const btn = document.getElementById('unifiedModelBtn');
            if (!menu || !btn) return;
            if (menu.parentElement !== document.body) document.body.appendChild(menu);
            // 与参数面板共用锚定规则：按钮正上方、右边缘对齐，按钮搬家后自动跟随
            if (menu.classList.contains('force-open')) menu.style.display = 'block';
            // 宽度与画布/对话页同一份 --mp-menu-width，不再各宿主自己定 520
            const menuW = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--mp-menu-width'), 10) || 272;
            GenerationMenuPosition.place(menu, btn, {width:menuW,preferAbove:true,align:'end'});
            menu.style.zIndex = '1100';
        }
        let _comfyReachable = null;
        let _autoFellBackToCloud = false;
        // 探测本身在 comfy-status.js 里，画布生成节点、材质重绘共用同一份；这里只管拿到状态后怎么处理。
        function applyComfyReachable(ok) {
            const changed = _comfyReachable !== ok;
            _comfyReachable = ok;
            // A canvas node must keep its saved engine; an offline local backend must not silently select a paid cloud model.
            const canAutoSwitch = new URLSearchParams(location.search).get('imageNode') !== '1';
            if (canAutoSwitch && ok === false && currentEngine === 'local') {
                _autoFellBackToCloud = true;
                switchEngine('cloud');
            } else if (canAutoSwitch && ok === true && _autoFellBackToCloud && currentEngine === 'cloud') {
                _autoFellBackToCloud = false;
                switchEngine('local');
            } else if (changed) {
                renderUnifiedModelMenu();
                renderModelMenu();
            }
            if (changed && typeof syncPromptPickerComfy === 'function') syncPromptPickerComfy();
        }
        if (window.ComfyStatus) {
            window.ComfyStatus.start();
            if (window.ComfyStatus.reachable() !== null) applyComfyReachable(window.ComfyStatus.reachable());
            window.ComfyStatus.subscribe(applyComfyReachable);
        }
        function imageModelMaxK(model) {
            // 上限判定唯一实现在 ModelPicker.maxResFor（画布也调它）
            return window.ModelPicker.maxResFor(model);
        }
        function cloudModelParams(model, provider) {
            const p = provider || cloudProviderOf();
            return p?.model_capabilities?.[model || _cloudModel]?.generation_params || null;
        }
        const _cloudWebsiteValues = {};
        function cloudWebsiteState() {
            const key = _cloudProviderId + '/' + _cloudModel;
            return _cloudWebsiteValues[key] || (_cloudWebsiteValues[key] = {});
        }
        function cloudWebsiteSchema() {
            const base = cloudModelParams();
            if (!base?.byProvider) return base;
            const provider = base.params.find(p => p.key === 'provider');
            return base.byProvider[cloudWebsiteState().provider || provider?.default] || { source: 'website', status: 'unavailable', params: [], message: '当前渠道已不可用，请重新选择' };
        }
        function cloudWebsiteRequestParams() {
            const schema = cloudWebsiteSchema();
            if (schema?.status !== 'ready') throw new Error(schema?.message || '尚未获取网站参数，请检查 WebGate 登录后刷新模型');
            const state = cloudWebsiteState();
            const result = {};
            for (const param of schema.params || []) {
                const value = state[param.key] ?? param.default;
                const option = param.options?.find(o => String(o.value) === String(value));
                if (!option) throw new Error('网站参数已变化，请重新选择：' + param.label);
                result[param.key] = option.value;
            }
            return result;
        }
        function cloudSelectWebsiteParam(key, value) {
            cloudWebsiteState()[key] = value;
            if (key === 'provider') {
                const selected = value;
                _cloudWebsiteValues[_cloudProviderId + '/' + _cloudModel] = { provider: selected };
            }
            refreshCloudResMenu();
        }
        function cloudSelectWebsiteOption(key, token) {
            const param = cloudWebsiteSchema()?.params?.find(p => p.key === key);
            let value;
            try { value = JSON.parse(decodeURIComponent(token)); } catch (e) { return; }
            const option = param?.options?.find(o => typeof o.value === typeof value && o.value === value);
            if (option) cloudSelectWebsiteParam(key, option.value);
            else refreshCloudResMenu();
        }
        function cloudWebsiteUnavailableLabel(schema) {
            return /登录/.test(schema?.message || '') ? '需登录网站' : '参数未获取';
        }
        function cloudWebsiteControlsHtml() {
            const schema = cloudWebsiteSchema();
            if (schema?.status !== 'ready') return '<span title="' + escMenuText(schema?.message || '请启动并登录工作窗口，然后刷新模型') + '">' + escMenuText(schema?.message || cloudWebsiteUnavailableLabel(schema)) + '</span>';
            const state = cloudWebsiteState();
            return (schema.params || []).filter(p => /^[a-z_]+$/.test(p.key) && p.options?.length).map(function (p) {
                let value = state[p.key] ?? p.default;
                if (!p.options.some(o => String(o.value) === String(value))) value = p.default;
                state[p.key] = value;
                const options = p.options.map(function (o, index) {
                    const pair = String(o.value).split(':').map(Number);
                    return {
                        value: encodeURIComponent(JSON.stringify(o.value)).replace(/'/g, '%27'),
                        label: p.key === 'count' ? '×' + escMenuText(o.value) : o.value === 'auto' ? '自动' : escMenuText(o.label),
                        icon: p.key === 'ratio' && pair.length === 2 && pair.every(n => n > 0) ? ratioIconHtml(pair[0], pair[1]) : ''
                    };
                });
                const id = 'cloudWebsite_' + p.key;
                return renderDropdown({
                    btnId: id + 'Btn', textId: id + 'Text', menuId: id + 'Menu', menuClass: 'cloud-menu',
                    value: encodeURIComponent(JSON.stringify(p.options.find(o => String(o.value) === String(value))?.value)).replace(/'/g, '%27'), options,
                    dataKey: 'value', onChange: "cloudSelectWebsiteOption.bind(null, '" + p.key + "')", toggleFn: 'toggleMenu',
                    iconSvg: p.key === 'ratio' ? ICON.ratio : p.key === 'size' ? ICON.res : p.key === 'quality' ? ICON.quality : '',
                    grid: p.key === 'ratio'
                });
            }).join('');
        }
        function cloudValidateWebsiteParams(schema, values, referenceCount) {
            if (schema?.status !== 'ready' || !schema.params?.length) throw new Error(schema?.message || '未获取当前模型的有效参数，请登录工作窗口后刷新');
            if (schema.byProvider) {
                const channel = values.provider ?? schema.params.find(p => p.key === 'provider')?.default;
                schema = schema.byProvider[channel];
                if (schema?.status !== 'ready') throw new Error('当前渠道已不可用，请重新选择');
            }
            for (const [key, value] of Object.entries(values)) {
                const param = schema.params?.find(p => p.key === key);
                if (!param?.options?.some(o => typeof o.value === typeof value && o.value === value)) {
                    throw new Error('模型参数已变化，请重新选择：' + (param?.label || key) + '=' + value);
                }
            }
            if (referenceCount && (!Number.isInteger(schema.max_reference_images) || referenceCount > schema.max_reference_images)) {
                throw new Error('当前模型参考图数量超限或未获取限制，请调整后重试');
            }
        }
        async function cloudPreflightWebsiteParams(body, signal) {
            if (body.protocol !== 'webai2api') return;
            const providerId = body.provider_id;
            const model = body.model;
            // 参数预检只读：复用访客可访问的状态接口，不写主机平台配置。
            const response = await fetch('/api/providers/webai2api/status?provider_id=' + encodeURIComponent(providerId) + '&refresh=true&model=' + encodeURIComponent(model), { cache: 'no-store', signal });
            if (!response.ok) throw new Error('无法更新模型参数，请检查网关连接后重试');
            const data = await response.json();
            if (!data.online) throw new Error(data.message || '模型参数更新失败，已停止提交');
            [_cloudCatalog, _cloudProviders].forEach(function (list) {
                const provider = list?.find(p => p.id === providerId);
                if (provider) provider.model_capabilities = data.model_capabilities;
            });
            const metadata = data.model_capabilities?.[model];
            try {
                if (!metadata || metadata.available === false) throw new Error('当前模型已不可用，请重新选择模型');
                if (metadata.generation_params?.source === 'website') {
                    cloudValidateWebsiteParams(metadata.generation_params, body.generation_params || {}, body.reference_images?.length || 0);
                }
            } finally {
                if (_cloudProviderId === providerId && _cloudModel === model) refreshCloudResMenu();
            }
        }
        function cloudParamValues(key, model, provider) {
            const params = cloudModelParams(model, provider);
            const item = params?.params?.find(function (p) { return p.key === key; });
            return item ? item.options.map(function (o) { return String(typeof o === 'object' ? o.value : o); }) : null;
        }
        function modelMaxResBadge(model, provider, local) {
            const p = local ? null : (provider || cloudProviderOf());
            const params = p ? cloudModelParams(model, p) : null;
            if (!local && (params || p?.protocol === 'webai2api')) {
                if (params?.status === 'unavailable') return '<span class="model-max-res" title="' + escMenuText(params.message || '参数未获取') + '">' + cloudWebsiteUnavailableLabel(params) + '</span>';
                const sizes = cloudParamValues('size', model, p);
                const label = sizes?.length ? sizes.join(' / ') : params?.size === false ? '尺寸自动' : '';
                return label ? '<span class="model-max-res" title="' + escMenuText(label) + '">' + escMenuText(label) + '</span>' : '';
            }
            const max = imageModelMaxK(model);
            return '<span class="model-max-res" title="最高 ' + max + 'K">' + max + 'K</span>';
        }
        let _hostSettingsAllowed = false;
        function refreshHostSettingsAccess() {
            const apply = (allowed) => {
                if (_hostSettingsAllowed === allowed) return;
                _hostSettingsAllowed = allowed;
                const menu = document.getElementById('unifiedModelMenu');
                if (menu && menu.classList.contains('force-open')) renderUnifiedModelMenu();
                const legacy = document.getElementById('modelSettingsBtn');
                if (legacy) legacy.hidden = !allowed;
            };
            let known = null;
            try {
                const access = window.parent && window.parent !== window && window.parent.FeatureModules && window.parent.FeatureModules.access;
                if (access && typeof access.visitor === 'boolean') known = !access.visitor;
            } catch (e) {}
            if (known !== null) { apply(known); return; }
            fetch('/api/feature-access', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (data) {
                apply(!(data && data.visitor));
            }).catch(function () { apply(false); });
        }
        refreshHostSettingsAccess();
        const _modelSettingsBtn = '<button type="button" class="model-row-settings" data-model-settings="1" title="模型设置" aria-label="模型设置"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg></button>';
        // 选中一行本地模型：档位在菜单行内直接切（ModelPicker 负责渲染切换器），
        // 这里只认 row.workflow —— 用户点的是哪一档就选哪一档，不再各自维护档位记忆。
        function pickLocalRow(row, fromTier) {
            if (fromTier) {
                // 切档不关菜单：用户常要连着对比几档，关掉就得重新点开一次
                if (currentEngine !== 'local') switchEngine('local');
                switchWorkflow(row.workflow);
                setActiveMenuItem('modelMenu', 'model-key', row.workflow);
                updateUnifiedModelLabel();
                return;
            }
            if (currentEngine !== 'local') selectEngine('local');
            selectModel(row.workflow);
        }
        // 行尾徽章纯文本（ModelPicker 负责渲染成 .mp-badge）
        function modelBadgeText(row) {
            if (row.modelKey) {
                const total = row.channels || 1;
                if (total <= 1) return '';
                return (row.readyChannels || 0) + '/' + total + ' 渠道';
            }
            if (row.kind !== 'cloud') return imageModelMaxK(row.label) + 'K';
            const p = cloudProviderOf(row.provider);
            const params = p ? cloudModelParams(row.model, p) : null;
            if (params || (p && p.protocol === 'webai2api')) {
                if (params && params.status === 'unavailable') return cloudWebsiteUnavailableLabel(params);
                const sizes = cloudParamValues('size', row.model, p);
                if (sizes && sizes.length) return sizes.join(' / ');
                return params && params.size === false ? '尺寸自动' : '';
            }
            return imageModelMaxK(row.model) + 'K';
        }
        function renderUnifiedModelMenu() {
            const menu = document.getElementById('unifiedModelMenu');
            if (!menu) return;
            if (!window.ModelPicker) return;

            // 模型列表由共享组件生成：多档模型只占一行，档位显示在行内标签上。
            // 以前这里自己拼字符串、自己判 boogu/moss/qwen 三组，和画布那份完全重复。
            const comfyOff = _comfyReachable === false;
            const rows = comfyOff ? [] : window.ModelPicker.localRows(localWorkflowList(), {
                currentWorkflow: currentEngine === 'cloud' ? '' : currentWorkflow
            });
            const groups = window.ModelPicker.cloudGroups(
                menuProviders().map(function (p) {
                    return {
                        id: p.id,
                        name: p.name || p.id,
                        models: modelsForProvider(p).map(function (m) {
                            return { id: m, label: modelDisplayName(m, p) };
                        })
                    };
                }),
                { currentProvider: _cloudProviderId, currentModel: _cloudModel, flat: true }
            );
            // 统一入口：目录与激活态由组件统一处理（模型优先，跨平台只占一行）
            window.ModelPicker.mountMenu(menu, {
                kind: 'image',
                host: 'studio',
                rows: rows,
                providers: menuProviders().map(function (p) {
                    return {
                        id: p.id,
                        name: p.name || p.id,
                        models: modelsForProvider(p).map(function (m) {
                            return { id: m, label: modelDisplayName(m, p) };
                        })
                    };
                }),
                current: function () { return { providerId: _cloudProviderId, model: _cloudModel }; },
                features: { search: false, refresh: false, localTitle: 'COMFYUI' },
                badgeOf: modelBadgeText,
                onBadge: function (row) {
                    if (row.modelKey) openChannelPanel(row.modelKey);
                },
                onPick: function (row, meta) {
                    if (row.kind === 'cloud') {
                        if (row.modelKey) { pickModelKey(row.modelKey); return; }
                        pickUnifiedModel('cloud', row.provider, row.model); return;
                    }
                    if (comfyOff) return;
                    const fromTier = Boolean(meta && meta.fromTier);
                    pickLocalRow(row, fromTier);
                    if (fromTier) return;
                    closeUnifiedModelMenu();
                    updateUnifiedModelLabel();
                },
                onSettings: _hostSettingsAllowed ? function (row) {
                    if (row.modelKey) { openChannelPanel(row.modelKey); return; }
                    if (row.kind !== 'local') return;
                    pickLocalRow(row);
                    openModelPicker();
                } : null
            });
        }
        function toggleUnifiedModelMenu(ev) {
            if (ev) ev.stopPropagation();
            const menu = document.getElementById('unifiedModelMenu');
            if (!menu) return;
            const open = menu.classList.contains('force-open');
            if (typeof closeAllMenus === 'function') closeAllMenus();
            if (open) { closeUnifiedModelMenu(); return; }
            renderUnifiedModelMenu();
            menu.classList.add('force-open');
            menu.classList.add('is-open');
            if (menu.style.display) menu.style.display = '';
            placeUnifiedModelMenu();
        }
        window.addEventListener('resize', function () {
            const menu = document.getElementById('unifiedModelMenu');
            if (menu && menu.classList.contains('force-open')) placeUnifiedModelMenu();
        });
        window.addEventListener('scroll', function (e) {
            if (e.target && e.target.id === 'unifiedModelMenu') return;
            const menu = document.getElementById('unifiedModelMenu');
            if (menu && menu.classList.contains('force-open')) placeUnifiedModelMenu();
        }, true);
        function pickUnifiedModel(kind, a, b) {
            if (kind === 'local' && _comfyReachable === false) return;
            if (kind === 'local') {
                if (currentEngine !== 'local') selectEngine('local');
                selectModel(a);
            } else {
                try {
                    localStorage.setItem('zimage_cloud_provider', a || '');
                    localStorage.setItem('zimage_cloud_model', b || '');
                    localStorage.setItem('zimage_cloud_model_key', '');
                } catch (e) {}
                _cloudProviderId = a || '';
                _cloudModel = b || '';
                _cloudModelKey = '';
                if (currentEngine !== 'cloud') selectEngine('cloud');
                else {
                    cloudSetProvider(a);
                    if (b) cloudSetModel(b);
                }
            }
            closeUnifiedModelMenu();
            updateUnifiedModelLabel();
        }
        document.addEventListener('click', function (e) {
            if (e.target.closest && (e.target.closest('#unifiedModelWrap') || e.target.closest('#unifiedModelMenu'))) return;
            closeUnifiedModelMenu();
        });

        // ===== 渠道顺序面板：一个模型挂多条 API 时，调顺序/置顶都在这里 =====
        let _channelPanel = null;

        function closeChannelPanel() {
            if (_channelPanel && _channelPanel.parentNode) _channelPanel.parentNode.removeChild(_channelPanel);
            _channelPanel = null;
        }

        function renderChannelPanel(modelKey) {
            const group = (_imageCatalog || []).find(function (g) { return g.id === modelKey; });
            if (!group) return;
            const list = group.routes || [];
            const rows = list.map(function (route, index) {
                const pinned = group.pinned === route.providerId;
                const state = pinned ? '置顶' : (route.ready ? '可用' : (route.cooldown ? '冷却 ' + Math.ceil(route.cooldown) + 's' : (route.reason || '不可用')));
                const color = pinned ? '#22d3ee' : (route.ready ? '#22c55e' : '#94a3b8');
                return '<div style="display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;background:rgba(255,255,255,.03);margin-bottom:6px">' +
                    '<span style="width:18px;color:#64748b;font-size:11px">' + (index + 1) + '</span>' +
                    '<span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' +
                        '<b style="font-weight:600">' + escMenuText(route.providerName) + '</b>' +
                        '<span style="opacity:.5;font-size:11px;margin-left:6px">' + escMenuText(route.upstreamModel) + '</span>' +
                    '</span>' +
                    '<span style="font-size:11px;color:' + color + '">' + escMenuText(state) + '</span>' +
                    '<button type="button" data-move="up" data-pid="' + escMenuText(route.providerId) + '" title="上移"' + (index === 0 ? ' disabled' : '') + ' style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border:0;border-radius:6px;background:transparent;color:inherit;font:inherit;line-height:1;cursor:pointer;opacity:' + (index === 0 ? '.3' : '.8') + '">↑</button>' +
                    '<button type="button" data-move="down" data-pid="' + escMenuText(route.providerId) + '" title="下移"' + (index === list.length - 1 ? ' disabled' : '') + ' style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border:0;border-radius:6px;background:transparent;color:inherit;font:inherit;line-height:1;cursor:pointer;opacity:' + (index === list.length - 1 ? '.3' : '.8') + '">↓</button>' +
                    '<button type="button" data-pin="1" data-pid="' + escMenuText(route.providerId) + '" title="' + (pinned ? '取消置顶' : '置顶这条') + '" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border:0;border-radius:6px;background:transparent;color:inherit;font:inherit;line-height:1;cursor:pointer;color:' + (pinned ? '#22d3ee' : '#94a3b8') + '">★</button>' +
                '</div>';
            }).join('');
            const html = '<div style="position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center" data-panel-backdrop="1" data-model-key="' + escMenuText(modelKey) + '">' +
                '<div style="width:420px;max-width:92vw;border-radius:16px;background:#111823;border:1px solid rgba(255,255,255,.08);box-shadow:0 24px 60px rgba(0,0,0,.5);padding:16px 16px 12px;color:#e2e8f0">' +
                    '<div style="display:flex;align-items:center;gap:8px;margin-bottom:4px">' +
                        '<b style="font-size:14px">' + escMenuText(group.label) + '</b>' +
                        '<span style="font-size:11px;opacity:.5">' + (group.readyCount || 0) + '/' + (group.channelCount || 0) + ' 可用</span>' +
                        '<button type="button" data-close="1" style="display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;margin-left:auto;border:0;border-radius:6px;background:transparent;color:inherit;font-size:16px;line-height:1;cursor:pointer;opacity:.6">×</button>' +
                    '</div>' +
                    '<div style="font-size:11px;opacity:.5;margin-bottom:10px">生图先试第 1 条，失败自动换下一条；★ 置顶的永远排第一</div>' +
                    rows +
                    '<div style="font-size:11px;opacity:.4;margin-top:6px">冷却中的渠道仍会作为兜底尝试，不会永久拉黑</div>' +
                '</div></div>';
            if (_channelPanel) { _channelPanel.innerHTML = html; return; }
            const host = document.createElement('div');
            host.innerHTML = html;
            _channelPanel = host.firstElementChild;
            document.body.appendChild(_channelPanel);
            _channelPanel.addEventListener('click', function (ev) {
                if (ev.target.dataset.close || ev.target.dataset.panelBackdrop) { closeChannelPanel(); return; }
                const pid = ev.target.dataset.pid;
                if (!pid) return;
                try {
                    if (ev.target.dataset.move) moveChannel(modelKey, pid, ev.target.dataset.move === 'up' ? -1 : 1);
                    else if (ev.target.dataset.pin) pinChannel(modelKey, pid);
                } catch (e) {
                    console.error('[image-channel-panel] 操作失败', e);
                }
            });
        }

        function openChannelPanel(modelKey) {
            closeUnifiedModelMenu();
            renderChannelPanel(modelKey);
        }
        window.openChannelPanel = openChannelPanel;

        async function saveImagePrefs(patch) {
            const res = await fetch('/api/image-models/prefs', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(patch)
            });
            if (!res.ok) throw new Error('保存渠道顺序失败');
            const data = await res.json();
            _imageCatalog = data.models || [];
            _imageCatalogPins = data.pins || {};
            _imageCatalogRoutes = data.routes || {};
            return data;
        }

        async function moveChannel(modelKey, providerId, delta) {
            const group = (_imageCatalog || []).find(function (g) { return g.id === modelKey; });
            if (!group) return;
            const order = (group.routes || []).map(function (route) { return route.providerId; });
            const from = order.indexOf(providerId);
            const to = from + delta;
            if (from < 0 || to < 0 || to >= order.length) return;
            order.splice(to, 0, order.splice(from, 1)[0]);
            const nextRoutes = Object.assign({}, (_imageCatalogRoutes || {}));
            nextRoutes[modelKey] = order;
            try {
                await saveImagePrefs({ routes: nextRoutes });
                renderChannelPanel(modelKey);
                updateUnifiedModelLabel();
            } catch (e) {
                if (typeof UIKit !== 'undefined') UIKit.toast(String(e.message || '调顺序失败'), { type: 'error' });
            }
        }
        window.moveChannel = moveChannel;

        async function pinChannel(modelKey, providerId) {
            const nextPins = Object.assign({}, (_imageCatalogPins || {}));
            if (nextPins[modelKey] === providerId) delete nextPins[modelKey];
            else nextPins[modelKey] = providerId;
            try {
                await saveImagePrefs({ pins: nextPins });
                renderChannelPanel(modelKey);
                updateUnifiedModelLabel();
            } catch (e) {
                console.error('[image-channel-pin]', e);
                if (typeof UIKit !== 'undefined') UIKit.toast(String(e.message || '置顶失败'), { type: 'error' });
            }
        }
        window.pinChannel = pinChannel;

        function currentModelGroup() {
            if (!_cloudModelKey) return null;
            return (_imageCatalog || []).find(function (g) { return g.id === _cloudModelKey; }) || null;
        }

        // 当前模型挂了多条渠道时，渠道菜单顶部直接给出「首选/置顶」，点一下就把这条排到最前。
        function cloudChannelSectionHtml() {
            const group = currentModelGroup();
            const routes = (group && group.routes) || [];
            if (!group || routes.length < 2) return '';
            return '<div class="anima-ctrl-menu-item" style="opacity:.55;cursor:default;font-size:11px;padding-top:2px;padding-bottom:2px"><span>' + escMenuText(group.label) + ' 的渠道（点一条置顶）</span></div>' +
                routes.map(function (route) {
                    const pinned = group.pinned === route.providerId;
                    const note = pinned ? '置顶' : (route.ready ? '可用' : (route.cooldown ? '冷却 ' + Math.ceil(route.cooldown) + 's' : (route.reason || '不可用')));
                    return '<div onclick="cloudPinChannel(\'' + String(route.providerId).replace(/'/g, "\\'") + '\')" data-channel="' + escMenuText(route.providerId) + '"' +
                        ' title="' + escMenuText(route.providerName + ' · ' + route.upstreamModel + ' · ' + note) + '"' +
                        ' class="anima-ctrl-menu-item ' + (pinned ? 'active' : '') + '" style="' + (route.ready ? '' : 'opacity:.6') + '">' +
                        '<i data-lucide="' + (pinned ? 'pin' : 'git-branch') + '" class="w-3 h-3"></i>' +
                        '<span>' + escMenuText(route.providerName) + '</span>' +
                        '<span class="mp-badge" style="margin-left:auto">' + escMenuText(note) + '</span>' +
                        '<span class="chk" style="opacity:' + (pinned ? 1 : 0) + '">✓</span></div>';
                }).join('');
        }

        function cloudBuildProviderMenu() {
            // 同一个页面里对话区和画布区各有一份渠道菜单（id 相同），只更新第一份会出现
            // 「看得见的那份没有渠道置顶」这种鬼现象，所以两份一起刷。
            const menus = Array.from(document.querySelectorAll('#cloudProviderMenu'));
            if (!menus.length) return;
            const channels = cloudChannelSectionHtml();
            const html = (channels ? channels + '<div style="height:1px;background:var(--border);margin:4px 0;opacity:.5"></div>' : '') + _cloudProviders.map(function (p) {
                return '<div onclick="cloudSetProvider(\'' + p.id + '\')" data-provider="' + p.id + '" class="anima-ctrl-menu-item ' + (p.id === _cloudProviderId ? 'active' : '') + '">' +
                    '<i data-lucide="cloud" class="w-3 h-3"></i>' +
                    '<span>' + (p.name || p.id) + (p.has_key ? ' ✓' : '') + '</span>' +
                    '<span class="chk" style="opacity:' + (p.id === _cloudProviderId ? 1 : 0) + '">✓</span></div>';
            }).join('');
            menus.forEach(function (menu) { menu.innerHTML = html; });
            if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
        }

        // 置顶/取消置顶某条渠道；同一条再点一次就是取消。
        async function cloudPinChannel(providerId) {
            const group = currentModelGroup();
            if (!group) return;
            const nextPins = Object.assign({}, (_imageCatalogPins || {}));
            if (nextPins[group.id] === providerId) delete nextPins[group.id];
            else nextPins[group.id] = providerId;
            try {
                const res = await fetch('/api/image-models/prefs', {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ pins: nextPins })
                });
                if (!res.ok) throw new Error('保存渠道顺序失败');
                const data = await res.json();
                _imageCatalog = data.models || [];
                _imageCatalogPins = data.pins || {};
                const updated = currentModelGroup();
                const route = updated && updated.preferred;
                if (route) {
                    _cloudProviderId = route.providerId;
                    _cloudModel = route.upstreamModel;
                    try {
                        localStorage.setItem('zimage_cloud_provider', _cloudProviderId);
                        localStorage.setItem('zimage_cloud_model', _cloudModel);
                    } catch (e) {}
                    const pt = document.getElementById('cloudProviderText');
                    const picked = _cloudProviders.find(function (x) { return x.id === _cloudProviderId; });
                    if (pt) pt.textContent = (picked && (picked.name || picked.id)) || _cloudProviderId;
                    cloudRefreshModels();
                }
                cloudBuildProviderMenu();
                updateUnifiedModelLabel();
                if (typeof UIKit !== 'undefined') UIKit.toast(nextPins[group.id] ? '已置顶 ' + providerId : '已取消置顶', { type: 'success' });
                const menu = document.getElementById('cloudProviderMenu');
                if (menu) { menu.classList.remove('is-open'); if (menu.style.display) menu.style.display = ''; }
            } catch (e) {
                console.error('[image-channel-pin]', e);
                if (typeof UIKit !== 'undefined') UIKit.toast(String(e.message || '置顶失败'), { type: 'error' });
            }
        }
        window.cloudPinChannel = cloudPinChannel;

        function cloudBuildModelMenu() {
            const menu = document.getElementById('cloudModelMenu');
            if (!menu) return;
            if (!_cloudModels.length) {
                menu.innerHTML = '<div class="anima-ctrl-menu-item" style="opacity:0.5"><span>该平台无模型</span></div>';
                return;
            }
            menu.innerHTML = _cloudModels.map(function (m) {
                const safe = String(m).replace(/'/g, "\\'");
                return '<div onclick="cloudSetModel(\'' + safe + '\')" data-model="' + escMenuText(m) + '" title="' + escMenuText(m) + '" class="anima-ctrl-menu-item ' + (m === _cloudModel ? 'active' : '') + '">' +
                    '<i data-lucide="cpu" class="w-3 h-3"></i><span>' + escMenuText(modelDisplayName(m, cloudProviderOf())) + '</span>' + modelMaxResBadge(m) +
                    '<span class="chk" style="opacity:' + (m === _cloudModel ? 1 : 0) + '">✓</span></div>';
            }).join('');
            if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
        }

        function cloudSetProvider(id) {
            _cloudProviderId = id;
            _cloudModelKey = '';
            try { localStorage.setItem('zimage_cloud_model_key', ''); } catch (e) {}
            const p = _cloudProviders.find(function (x) { return x.id === id; });
            const t = document.getElementById('cloudProviderText');
            if (t) t.textContent = (p && (p.name || p.id)) || id;
            cloudBuildProviderMenu();
            cloudRefreshModels();
            const menu = document.getElementById('cloudProviderMenu');
            if (menu) { menu.classList.remove('is-open'); if (menu.style.display) menu.style.display = ''; }
            try { localStorage.setItem('zimage_cloud_provider', id); } catch (e) {}
        }

        function cloudSetModel(m) {
            _cloudModel = m;
            _cloudModelKey = '';
            try { localStorage.setItem('zimage_cloud_model_key', ''); } catch (e) {}
            const t = document.getElementById('cloudModelText');
            if (t) t.textContent = modelDisplayName(m, cloudProviderOf()) || '模型';
            cloudBuildModelMenu();
            updateUnifiedModelLabel();
            refreshCloudResMenu();
            const menu = document.getElementById('cloudModelMenu');
            if (menu) { menu.classList.remove('is-open'); if (menu.style.display) menu.style.display = ''; }
            try { localStorage.setItem('zimage_cloud_model', m || ''); } catch (e) {}
        }

        // 比例/分辨率 active 态由 renderDropdown + setDropdownActive 统一管理，不再需要 cloudSyncGenUI

        function cloudSelectRatio(label) {
            _cloudAutoRatio = label === 'auto';
            const pair = String(label).split(':').map(Number);
            const r = CLOUD_RATIO_OPTIONS.find(function (x) { return x.l === label; }) || (pair.every(Number.isFinite) && pair.length === 2 ? { w: pair[0], h: pair[1] } : null);
            if (r) GenerationControls.selectRatio(label, r.w, r.h);
            setDropdownActive('cloudRatioMenu', 'cloudRatioText', label, 'ratio');
        }

        function cloudMaxRes(model) {
            return imageModelMaxK(model);
        }
        let _cloudDeclaredSize = '';
        function cloudResChoices() {
            const declared = cloudParamValues('size');
            if (declared || cloudModelParams()?.size === false) {
                if (!declared?.length) return { value: 'auto', options: [{ value: 'auto', label: '尺寸自动' }] };
                const choices = declared.map(function (v) { return { value: v, label: v.toLowerCase() === 'auto' ? '自动' : v }; });
                let value = declared.includes(_cloudDeclaredSize) ? _cloudDeclaredSize : String(GenerationControls.getState().res || 1) + 'K';
                if (!declared.includes(value)) value = declared[0];
                _cloudDeclaredSize = value;
                return { value, options: choices };
            }
            const max = cloudMaxRes(_cloudModel);
            const current = GenerationControls.getState().res || 1;
            if (current > max) {
                if (document.getElementById('resText')) GenerationControls.selectRes(max);
                else {
                    GenerationControls.setState({ res: max });
                    try { localStorage.setItem('anima_res', String(max)); } catch (e) {}
                }
            }
            const value = String(Math.min(GenerationControls.getState().res || 1, max));
            const options = [];
            for (let i = 1; i <= max; i++) options.push({ value: String(i), label: i + 'K' });
            return { value, options };
        }
        function refreshCloudResMenu() {
            const host = document.getElementById('cloudGenControls');
            if (host) host.innerHTML = cloudGenControlsHtml();
        }
        function cloudSelectRes(res) {
            const declared = cloudParamValues('size');
            if (declared) {
                if (!declared.includes(String(res))) return;
                _cloudDeclaredSize = String(res);
                if (/^\d+K$/i.test(res)) GenerationControls.selectRes(parseInt(res, 10));
                refreshCloudResMenu();
                return;
            }
            const max = cloudMaxRes(_cloudModel);
            const next = declared ? parseInt(res, 10) : Math.min(Math.max(parseInt(res, 10) || 1, 1), max);
            GenerationControls.selectRes(next);
            setDropdownActive('cloudResMenu', 'cloudResText', String(next), 'res');
        }

        function cloudSetQuality(q) {
            _cloudQuality = q;
            try { localStorage.setItem('zimage_cloud_quality', q); } catch (e) {}
            updateQualityDropdown({ menuId: 'cloudQualityMenu', textId: 'cloudQualityText', value: q, options: CLOUD_QUALITY_OPTIONS });
            const menu = document.getElementById('cloudQualityMenu');
            if (menu) { menu.classList.remove('is-open'); if (menu.style.display) menu.style.display = ''; }
        }

        // 在线API 生成控制栏（比例/质量/分辨率）统一由 renderDropdown 动态渲染
        function cloudGenControlsHtml() {
            document.documentElement.classList.toggle('website-model', cloudModelParams()?.source === 'website');
            if (cloudModelParams()?.source === 'website') return cloudWebsiteControlsHtml();
            const st = GenerationControls.getState();
            const declaredRatios = cloudParamValues('ratio');
            const ratioSource = declaredRatios ? declaredRatios.map(function (value) {
                const pair = value.split(':').map(Number);
                return { l: value, w: pair[0] || 1, h: pair[1] || 1 };
            }) : CLOUD_RATIO_OPTIONS;
            const ratioOpts = ratioSource.map(function (r) {
                if (r.l === 'auto') return { value: 'auto', label: '自动比例' };
                return { value: r.l, label: r.l, icon: ratioIconHtml(r.w, r.h) };
            });
            if (declaredRatios && !declaredRatios.includes(st.ratioW + ':' + st.ratioH)) _cloudAutoRatio = true;
            const ratioLabel = declaredRatios && _cloudAutoRatio ? 'auto' : st.ratioW + ':' + st.ratioH;
            const resChoices = cloudResChoices();
            return [
                renderDropdown({ btnId: 'cloudRatioBtn', textId: 'cloudRatioText', menuId: 'cloudRatioMenu', menuClass: 'cloud-menu', value: ratioLabel, options: ratioOpts, dataKey: 'ratio', onChange: 'cloudSelectRatio', toggleFn: 'toggleMenu', iconSvg: ICON.ratio, grid: true }),
                cloudModelParams() ? '' : renderQualityDropdown({ btnId: 'cloudQualityBtn', textId: 'cloudQualityText', menuId: 'cloudQualityMenu', menuClass: 'cloud-menu', value: _cloudQuality, options: CLOUD_QUALITY_OPTIONS, onChange: 'cloudSetQuality', toggleFn: 'toggleMenu' }),
                renderDropdown({ btnId: 'cloudResBtn', textId: 'cloudResText', menuId: 'cloudResMenu', menuClass: 'cloud-menu', value: resChoices.value, options: resChoices.options, dataKey: 'res', onChange: 'cloudSelectRes', toggleFn: 'toggleMenu', iconSvg: ICON.res })
            ].join('');
        }

        async function cloudRefreshModels() {
            const providerId = _cloudProviderId;
            if (!providerId) return;
            const configured = _cloudProviders.find(p => p.id === providerId);
            // 已保存的参数足够展示菜单；实际生图仍由 preflight 强制查询最新参数。
            const hasParams = configured?.image_models?.length && configured.image_models.every(
                model => configured.model_capabilities?.[model]?.generation_params?.status === 'ready');
            if (cloudProtocol(providerId) === 'webai2api' && !hasParams) {
                try {
                    const response = await fetch('/api/providers/webai2api/status?provider_id=' + encodeURIComponent(providerId), { cache: 'no-store' });
                    if (response.ok) {
                        const data = await response.json();
                        if (data.online) [_cloudCatalog, _cloudProviders].forEach(function (list) {
                            const item = list?.find(function (p) { return p.id === providerId; });
                            if (item) Object.assign(item, { model_capabilities: data.model_capabilities });
                        });
                    }
                } catch (e) { console.warn('模型参数同步失败', e); }
            }
            if (_cloudProviderId !== providerId) return;
            let models = [];
            const savedProvider = _cloudProviders.find(function (x) { return x.id === providerId; });
            if (savedProvider && savedProvider.image_models && savedProvider.image_models.length) {
                models = savedProvider.image_models.slice();
            }
            if (!models.length) {
                try {
                    const res = await fetch('/api/providers/models?provider_id=' + encodeURIComponent(providerId));
                    const d = await res.json();
                    if (d.image_models && d.image_models.length) models = d.image_models;
                } catch (e) {}
            }
            if (!models.length) {
                const p = _cloudProviders.find(function (x) { return x.id === providerId; });
                if (p && p.image_models && p.image_models.length) models = p.image_models;
            }
            if (!models.length) {
                if (_cloudProviderId === 'modelscope') models = ['默认模型'];
                else if (_cloudProviderId === 'jimeng') models = ['jimeng-图片2.1', 'jimeng-图片3.0'];
                else models = [];
            }
            if (_cloudProviderId !== providerId) return;
            _cloudModels = models;
            if (_cloudModels.indexOf(_cloudModel) < 0 && models.length) _cloudModel = models[0];
            const mt = document.getElementById('cloudModelText');
            if (mt) mt.textContent = modelDisplayName(_cloudModel, cloudProviderOf()) || '模型';
            cloudBuildModelMenu();
            updateUnifiedModelLabel();
            renderUnifiedModelMenu();
            refreshCloudResMenu();
        }

        function applyCloudProviders(list, persist) {
            _cloudProviders = list || [];
            if (persist) {
                try { localStorage.setItem('zimage_cloud_providers', JSON.stringify(_cloudProviders)); } catch (e) {}
            }
            if (!_cloudProviders.find(function (p) { return p.id === _cloudProviderId; }) && _cloudProviders.length) {
                _cloudProviderId = _cloudProviders[0].id;
            }
            cloudBuildProviderMenu();
            const picked = _cloudProviders.find(function (x) { return x.id === _cloudProviderId; });
            const label = document.getElementById('cloudProviderText');
            if (label && picked) label.textContent = picked.name || picked.id;
            renderUnifiedModelMenu();
        }
        // 模型优先目录：一个模型一行，渠道数与可用数由后端聚合（含 Key 缺失、上游下线、冷却中）。
        async function cloudLoadImageCatalog() {
            try {
                const res = await fetch('/api/image-models', { cache: 'no-store' });
                if (!res.ok) return;
                const data = await res.json();
                _imageCatalog = data.models || [];
                _imageCatalogPins = data.pins || {};
                _imageCatalogRoutes = data.routes || {};
                cloudBuildProviderMenu();
                if (document.getElementById('unifiedModelMenu')?.classList.contains('force-open')) renderUnifiedModelMenu();
            } catch (e) { console.warn('加载生图模型目录失败', e); }
        }

        async function cloudLoadProviders() {
            try {
                let cached = null;
                try { cached = JSON.parse(localStorage.getItem('zimage_cloud_providers') || 'null'); } catch (e) {}
                if (Array.isArray(cached) && cached.length) applyCloudProviders(cached, false);
            } catch (e) {}
            try {
                const res = await fetch('/api/providers?view=runtime');
                if (!res.ok) return;
                const data = await res.json();
                const all = data.providers || [];
                _cloudCatalog = all;
                // 与模型菜单同一套可用性判断，避免已禁用/没配 Key 的内置平台漏进渠道下拉
                applyCloudProviders(all.filter(function (p) {
                    if (!p || p.enabled === false) return false;
                    if (p.image_models && p.image_models.length > 0) return true;
                    if (p.id === 'modelscope') return p.has_key === true;
                    return p.id === 'jimeng';
                }), true);
                await cloudRefreshModels();
                cloudLoadImageCatalog();
            } catch (e) {
                console.error('[cloud] 加载平台失败:', e);
            }
        }
        try {
            const ch = new BroadcastChannel('studio-api');
            ch.onmessage = function () { cloudLoadProviders(); };
        } catch (e) {}

        async function cloudInitPanel() {
            // 统一菜单开关：把 cloud 菜单注册到 GenerationControls，复用通用 toggleMenu / closeAllMenus
            GenerationControls.setMenuIds(['batchCountMenu','modelMenu','engineMenu','ratioMenu','tierMenu','resMenu','qualityMenu','cloudProviderMenu','cloudModelMenu','cloudRatioMenu','cloudQualityMenu','cloudResMenu','unifiedModelMenu','cloudWebsite_ratioMenu','cloudWebsite_sizeMenu','cloudWebsite_qualityMenu','cloudWebsite_countMenu','cloudWebsite_providerMenu']);
            try {
                const sp = localStorage.getItem('zimage_cloud_provider');
                if (sp) _cloudProviderId = sp;
                const sm = localStorage.getItem('zimage_cloud_model');
                if (sm) _cloudModel = sm;
                const sk = localStorage.getItem('zimage_cloud_model_key');
                if (sk) _cloudModelKey = sk;
            } catch (e) {}
            const _cgc = document.getElementById('cloudGenControls');
            if (_cgc) _cgc.innerHTML = cloudGenControlsHtml();
            await cloudLoadProviders();
            const p = _cloudProviders.find(function (x) { return x.id === _cloudProviderId; });
            const t = document.getElementById('cloudProviderText');
            if (t && p) t.textContent = p.name || p.id;
            if (_cgc) _cgc.innerHTML = cloudGenControlsHtml();
        }

        // 点击外部关闭 cloud 菜单（已统一由通用 toggleMenu/closeAllMenus 管理，这里仅作双保险）
        document.addEventListener('click', function (e) {
            if (e.target.closest && e.target.closest('.anima-ctrl-wrap')) return;
            setTimeout(function () {
                document.querySelectorAll('.cloud-menu').forEach(function (m) { m.classList.remove('is-open'); if (m.style.display) m.style.display = ''; });
            }, 0);
        }, true);

        function cloudReportProgress(card, progress, startedAt, chatTask) {
            const labels = { queued: '排队中', submitted: '网站已接单', preparing: '准备请求', validating: '校验参数',
                awaiting_provider: '等待 API 返回', pending: '网站排队中', running: '网站生成中', processing: '网站处理中',
                generating: '网站生成中', archiving: '网站保存中', succeeded: '网站生成完成', downloading: '下载原图', saving: '保存图片' };
            const label = labels[progress?.stage] || (progress?.source === 'website' ? '网站处理中' : '等待 API 返回');
            if (typeof CardProgress !== 'undefined') CardProgress.update(card, { status: 'online', label, progress: progress?.progress, startedAt });
            chatTask?.setStage(label);
        }
        async function cloudRunOnlineTask(body, card, startedAt, chatTask) {
            const signal = chatTask?.controller.signal;
            const created = await fetch('/api/canvas-image-tasks', {
                signal, method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
            });
            const task = await created.json();
            if (!created.ok || !task.task_id) throw new Error(task.detail || '创建生成任务失败');
            while (true) {
                chatTask?.check();
                const response = await fetch('/api/canvas-image-tasks/' + encodeURIComponent(task.task_id), { signal });
                const state = await response.json();
                if (!response.ok) throw new Error(state.detail || '查询生成状态失败');
                if (state.status === 'failed') throw new Error(state.error || '生成失败');
                if (state.status === 'succeeded') return state.result;
                cloudReportProgress(card, state.progress, startedAt, chatTask);
                await new Promise((resolve, reject) => {
                    const abort = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); reject(new DOMException('已停止等待；远端任务可能仍在运行', 'AbortError')); };
                    const timer = setTimeout(() => { signal?.removeEventListener('abort', abort); resolve(); }, 1000);
                    signal?.addEventListener('abort', abort, { once: true });
                    if (signal?.aborted) abort();
                });
            }
        }

        async function handleRenderCloud(explicitPrompt) {
            const chatTask = window.__chatGenerationTask;
            chatTask?.check();
            const promptEl = document.getElementById('prompt');
            const prompt = String(explicitPrompt || ((promptEl && promptEl.value) || '')).trim();
            if (!prompt) { UIKit.toast('请输入提示词', { type: 'info' }); return; }
            if (!_cloudProviderId && !chatTask?.snapshot?.body) { if (chatTask) throw new Error('请先选择在线平台'); UIKit.toast('请先选择在线平台', { type: 'info' }); return; }
            const chatResultTarget = window.__chatResultTarget;
            const generationStartedAt = Date.now();
            startProgress();
            const btn = document.getElementById('mainGenBtn');
            if (btn) setLoading(true);
            const _aspectSize = getAnimaSize();
            const _aspectRatio = _aspectSize.width + ' / ' + _aspectSize.height;
            const placeholder = createStudioPlaceholder(_aspectRatio);
            const masonry = document.getElementById('masonry');
            if (masonry) {
                masonry.prepend(placeholder);
                forceMasonryReflow(masonry);
            }
            cloudReportProgress(placeholder, { stage: 'preparing', progress: null }, generationStartedAt, chatTask);
            try {
                // 锁定本次提交的模型与参数，收集参考图期间切换面板不改变任务。
                const selection = chatTask?.snapshot?.body ? null : {
                    providerId: _cloudProviderId, model: _cloudModel, protocol: cloudProtocol(_cloudProviderId),
                    size: cloudSize(), quality: _cloudQuality,
                    params: cloudModelParams()?.source === 'website' ? cloudWebsiteRequestParams() : cloudModelParams() ? {
                        ...(cloudParamValues('ratio') ? { ratio: _cloudAutoRatio ? 'auto' : GenerationControls.getState().ratioW + ':' + GenerationControls.getState().ratioH } : {}),
                        ...(cloudParamValues('size')?.length ? { size: cloudResChoices().value } : {})
                    } : {}
                };
                const queuedRefs = window.__chatRenderRefs;
                window.__chatRenderRefs = null;
                const refs = Array.isArray(queuedRefs) ? queuedRefs : await cloudCollectRefs();
                const size = chatTask?.snapshot?.body?.size || (chatTask?.snapshot?.size ? chatTask.snapshot.size.width + 'x' + chatTask.snapshot.size.height : selection.size);
                // 在线模型按模型名分目录：output/{user}/image/online-{model}/{date}/
                const _cloudFeature = chatTask?.snapshot?.body?.feature || ((window.ModelFeatures && window.ModelFeatures.featureForCloudModel)
                    ? window.ModelFeatures.featureForCloudModel(chatTask?.snapshot?.body?.model || selection?.model)
                    : 'online');
                const body = chatTask?.snapshot?.body ? ChatTasks.clone(chatTask.snapshot.body) : {
                    prompt: prompt,
                    model: selection.model || '',
                    model_key: _cloudModelKey || '',
                    size: size,
                    generation_params: selection.params,
                    protocol: selection.protocol,
                    provider_id: selection.providerId,
                    reference_images: refs,
                    quality: selection.quality,
                    image_request_mode: '',
                    feature: _cloudFeature
                };
                body.conversation_id = chatTask?.chatBind?.conversation_id || '';
                body.message_id = chatTask?.chatBind?.message_id || '';
                await cloudPreflightWebsiteParams(body, chatTask?.controller.signal);
                chatTask?.check();
                if (chatTask) {
                    if (!chatTask.snapshot.body) chatTask.snapshot.body = ChatTasks.clone(body);
                    chatTask.setStage('等待 API 返回');
                }
                const data = await cloudRunOnlineTask(body, placeholder, generationStartedAt, chatTask);
                if (typeof CardProgress !== 'undefined') CardProgress.update(placeholder, { status: 'complete' });
                chatTask?.check(); chatTask?.setStage('正在保存');
                const imgs = await ChatAssistant.composite((data.images || []).filter(Boolean), chatTask?.snapshot?.region, chatTask?.controller.signal);
                if (!imgs.length) throw new Error('未返回图片');
                const _cloudGc = (typeof GenerationControls !== 'undefined' && GenerationControls.getState) ? GenerationControls.getState() : {};
                const _cloudSz = (typeof getAnimaSize === 'function') ? getAnimaSize() : {};
                const record = {
                    timestamp: data.timestamp || Date.now(),
                    prompt: prompt,
                    images: imgs,
                    type: _cloudFeature,
                    model: (_cloudProviderId || '') + (data.model ? ' · ' + data.model : ''),
                    genParams: {
                        generation_time_ms: Date.now() - generationStartedAt,
                        edit_region: chatTask?.snapshot?.region ? ChatAssistant.region(chatTask.snapshot.region) : null,
                        engine: 'cloud',
                        provider: body.provider_id,
                        model: body.model,
                        size: size,
                        width: chatTask?.snapshot?.region?.sourceWidth || _cloudSz.width,
                        height: chatTask?.snapshot?.region?.sourceHeight || _cloudSz.height,
                        ratioW: _cloudGc.ratioW,
                        ratioH: _cloudGc.ratioH,
                        resolution: _cloudGc.res,
                        batchCount: _cloudGc.batchCount,
                        quality: _cloudQuality
                    }
                };
                window.__chatGenRecords = window.__chatGenRecords || [];
                window.__chatGenRecords.unshift(record);
                window.dispatchEvent(new CustomEvent('studio-gen-complete', { detail: { record, target: chatResultTarget } }));
                if (window.GalleryList) GalleryList.pushNewImage(record, { _skipRender: true });
                if (placeholder.parentNode && window.GalleryCard && typeof window.GalleryCard.render === 'function') {
                    const tempContainer = document.createElement('div');
                    window.GalleryCard.render(Object.assign({ container: tempContainer, record: record, isNew: true }, { eagerFirstImage: true }));
                    const tempCard = tempContainer.querySelector('.masonry-item');
                    if (tempCard) {
                        tempCard.style.aspectRatio = _aspectRatio;
                        const _fullImg = tempCard.querySelector('img');
                        if (_fullImg) {
                            _fullImg.style.width = '100%';
                            _fullImg.style.height = 'auto';
                            _fullImg.style.aspectRatio = _aspectRatio;
                            _fullImg.style.objectFit = 'contain';
                            _fullImg.style.background = '#171717';
                        }
                        if (_fullImg && imgs[0]) {
                            await CardProgress.imageReady(_fullImg, placeholder);
                            const progress = placeholder.querySelector('.card-progress');
                            if (progress) progress.remove();
                            placeholder.classList.remove('bg-gray-50', 'border-dashed', 'border-2', 'border-gray-200');
                            const _parent = placeholder.parentNode;
                            const _sibling = placeholder.nextSibling;
                            _parent?.insertBefore(tempCard, _sibling);
                            placeholder.remove();
                            forceMasonryReflow(_parent);
                        } else {
                            const _parent = placeholder.parentNode;
                            const _sibling = placeholder.nextSibling;
                            if (_parent) { _parent.insertBefore(tempCard, _sibling); placeholder.remove(); }
                        }
                    } else {
                        placeholder.remove();
                    }
                } else {
                    placeholder.remove();
                }
                try {
                    const saving = fetch('/api/history/save', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(record)
                    });
                    if (chatTask) { const saved = await saving; if (!saved.ok) throw new Error('图片已生成，但历史保存失败'); }
                } catch (e) { if (chatTask) throw e; }
                if (btn) setLoading(false);
                hideProgress();
            } catch (e) {
                if (chatTask) {
                    if (typeof CardProgress !== 'undefined') CardProgress.update(placeholder, { status: 'failed' });
                    placeholder.remove(); if (btn) setLoading(false); hideProgress(); throw e;
                }
                if (typeof CardProgress !== 'undefined') CardProgress.update(placeholder, { status: 'failed' });
                if (placeholder.parentNode) placeholder.remove();
                if (btn) setLoading(false);
                hideProgress();
                if (!document.body.classList.contains('chat-layout')) UIKit.toast(e.message || '生成失败', { type: 'error' });
                window.dispatchEvent(new CustomEvent('studio-gen-failed', { detail: { message: String(e.message || '生成失败').replace(/\s+/g, ' ').slice(0, 80) } }));
            }
        }

        // 初始化：若上次停留在线引擎，自动展开并加载平台
        if (window.GenerationControls) GenerationControls.init();
        if (typeof currentEngine !== 'undefined' && currentEngine === 'cloud') {
            switchEngine('cloud');
        } else {
            cloudLoadProviders();
            updateUnifiedModelLabel();
        }

        function setLoading(isLoading) {
            const btn = document.getElementById('mainGenBtn');
            if (!btn) return;
            btn.disabled = !!isLoading;
            const label = document.body.classList.contains('chat-layout') ? '发送' : '生成';
            if (isLoading) { btn.innerHTML = '<i data-lucide="zap" class="w-3.5 h-3.5 text-yellow-400 fill-yellow-400 animate-pulse"></i><span class="btn-text">处理中</span>'; }
            else { btn.innerHTML = '<i data-lucide="zap" class="w-3.5 h-3.5 text-yellow-400"></i><span id="btnText" class="btn-text">' + label + '</span>'; }
            try { if (window.lucide && typeof lucide.createIcons === 'function') lucide.createIcons(); } catch(e) {}
        }

        // === 批量生成数量（已移至 generation-controls.js） ===

        // === Lightbox ===
        let currentLightboxPrompt = '';
        let lightboxImages = [];
        let lightboxCurrentIndex = 0;
        let lightboxCurrentRecord = null;

        // --- Lightbox functions moved to gallery-display.js ---
        function updateLightboxFavBtn() {
            const btn = document.getElementById('lightboxFavBtn');
            if (!btn || !lightboxCurrentRecord) return;
            const imgUrl = (lightboxCurrentRecord.images && lightboxCurrentRecord.images[lightboxCurrentIndex]) || '';
            const favSet = window.__galleryFavorites || new Set();
            const isFav = favSet.has(imgUrl);
            btn.innerHTML = isFav
                ? '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="w-4 h-4 text-amber-400"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>'
                : '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="w-4 h-4"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';
        }

        function updateLightboxThumbnails() {
            const container = document.getElementById('lightboxThumbnails');
            if (!container || lightboxImages.length <= 1) {
                if (container) container.style.display = 'none';
                return;
            }
            container.style.display = 'flex';
            container.innerHTML = lightboxImages.map((url, i) =>
                `<div class="lightbox-thumb${i === lightboxCurrentIndex ? ' active' : ''}" data-index="${i}">
                    <img src="/api/media-preview?w=96&url=${encodeURIComponent(url)}" alt="缩略图 ${i + 1}" draggable="false">
                </div>`
            ).join('');
            // 滚动到当前缩略图
            const activeThumb = container.querySelector('.active');
            if (activeThumb) activeThumb.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
            // 绑定鼠标滚轮和拖动滚动
            if (!container._thumbScrollBound) {
                container._thumbScrollBound = true;
                let isDragging = false;
                let hasMoved = false;
                let startX = 0;
                let startScrollLeft = 0;
                const DRAG_THRESHOLD = 5;

                // 鼠标滚轮水平滚动
                container.addEventListener('wheel', (e) => {
                    e.preventDefault();
                    container.scrollLeft += e.deltaY * 2;
                }, { passive: false });

                // 拖动滚动
                container.addEventListener('mousedown', (e) => {
                    isDragging = true;
                    hasMoved = false;
                    startX = e.pageX;
                    startScrollLeft = container.scrollLeft;
                    container.style.cursor = 'grabbing';
                    e.preventDefault();
                });

                document.addEventListener('mousemove', (e) => {
                    if (!isDragging) return;
                    const dx = e.pageX - startX;
                    if (Math.abs(dx) > DRAG_THRESHOLD) {
                        hasMoved = true;
                    }
                    if (hasMoved) {
                        container.scrollLeft = startScrollLeft - dx;
                    }
                });

                document.addEventListener('mouseup', () => {
                    if (isDragging) {
                        isDragging = false;
                        container.style.cursor = 'grab';
                    }
                });

                // 点击缩略图切换图片（只在没有拖动时触发）
                container.addEventListener('click', (e) => {
                    if (hasMoved) return;
                    const thumb = e.target.closest('.lightbox-thumb');
                    if (thumb) {
                        const index = parseInt(thumb.dataset.index);
                        if (!isNaN(index)) switchLightboxImage(index);
                    }
                });
            }
        }

        window.switchLightboxImage = function(index) {
            if (index >= 0 && index < lightboxImages.length) {
                lightboxCurrentIndex = index;
                const img = document.getElementById('lightboxImg');
                if (img) img.src = lightboxImages[index];
                updateLightboxThumbnails();
                // 触发 ImageViewer 切换
                if (ImageViewer && typeof ImageViewer.goTo === 'function') {
                    ImageViewer.goTo(index);
                }
            }
        };

        // Lightbox functions are now in gallery-display.js

        // === 初始化（统一由 gallery-display.js 处理） ===
        async function bootZimageGallery() {
            if (!window.GalleryDisplay) {
                document.addEventListener('DOMContentLoaded', bootZimageGallery, { once: true });
                return;
            }
            // 先把后端注册表里已登记的模型并入画廊白名单：新模型零改代码也能出现在画廊
            if (window.ModelFeatures && window.ModelFeatures.syncRegistry) {
                try { await window.ModelFeatures.syncRegistry(); } catch (e) { /* 降级用 MAP + 缓存 */ }
            }
        GalleryDisplay.init({
            historyType: (window.ModelFeatures && window.ModelFeatures.historyType()) || 'zimage,anima,krea2,ideogram4,boogu',
            favoritesStorageKey: 'zimage_favorites',
            nsfwEnabled: false,
            galleryFeatures: { modelBadge: 'auto' },
            longPressToSelect: true,
            onPromptDisplay: (prompt) => {
                if (typeof loadPresetI18n === 'function' && typeof translatePromptToEn === 'function') {
                    return { en: loadPresetI18n().then(() => translatePromptToEn(prompt)) };
                }
                return { en: '' };
            },
            onUsePrompt: async (record) => {
                const p = record.genParams;
                if (!p) {
                    const el = document.getElementById('prompt');
                    if (el) { el.value = record.prompt || ''; el.dispatchEvent(new Event('input', {bubbles:true})); }
                    return;
                }
                // 1. 提示词
                const el = document.getElementById('prompt');
                if (el) { el.value = record.prompt || ''; el.dispatchEvent(new Event('input', {bubbles:true})); }
                // 1.5 解析角色和画师，设置到选择器
                if (typeof pickerSelected !== 'undefined' && typeof artistPickerSelected !== 'undefined') {
                    const tokens = splitPrompt(record.prompt);
                    // 只把「在角色数据库中真实存在」的 token 视为角色，避免将普通提示词误判为角色
                    const idx = getCharIndex();
                    const isCharToken = (t) => {
                        if (!idx.built) return false;
                        if (promptHasArtistToken(t)) return false;
                        const tl = t.toLowerCase();
                        return idx.nameSet.has(tl) || idx.triggerSet.has(tl);
                    };
                    pickerSelected = tokens.filter(isCharToken);
                    // 同步初始化「上次应用写入的角色 token 快照」，避免关闭时把非角色 token 一并清掉
                    if (typeof pickerLastAppliedTokens !== 'undefined') {
                        pickerLastAppliedTokens = new Set(pickerSelected.map(t => t.toLowerCase()));
                    }
                    artistPickerSelected = tokens.filter(t => t.startsWith('@')).map(t => t.substring(1));
                    if (typeof artistPickerLastAppliedTokens !== 'undefined') {
                        artistPickerLastAppliedTokens = new Set(
                            tokens.filter(promptHasArtistToken).map(t => t.toLowerCase())
                        );
                    }
                    if (typeof pickerRenderGrid === 'function') pickerRenderGrid();
                    if (typeof artistPickerRenderGrid === 'function') artistPickerRenderGrid();
                    if (typeof updatePickerUI === 'function') updatePickerUI();
                }
                // 2. 工作流
                if (p.workflow && typeof switchWorkflow === 'function') switchWorkflow(p.workflow);
                // 3. 比例和分辨率
                if (p.ratioW) { GenerationControls.setState({ ratioW: p.ratioW, ratioH: p.ratioH }); }
                if (p.resolution) { GenerationControls.setState({ res: p.resolution }); }
                // 4. 种子（设为固定模式）
                if (p.seed) {
                    GenerationControls.setState({ seedMode: 'fixed', fixedSeed: p.seed });
                    if (typeof updateSeedUI === 'function') updateSeedUI();
                }
                // 5. 批量数量
                if (p.batchCount) { GenerationControls.setState({ batchCount: p.batchCount }); if (typeof updateBatchCountUI === 'function') updateBatchCountUI(); }
                // 6. LoRA（过滤掉工作流内置的，避免重复注入）
                if (Array.isArray(p.loras) && p.workflow) {
                    try {
                        const wfRes = await fetch('/api/workflows/' + encodeURIComponent(p.workflow));
                        if (wfRes.ok) {
                            const wfEnv = await wfRes.json();
                            const wf = wfEnv.workflow || wfEnv;
                            // 收集工作流里已有的 LoRA 名称
                            const builtinNames = new Set();
                            for (const nid in wf) {
                                const n = wf[nid];
                                if (n && n.class_type && n.class_type.includes('LoraLoader') && n.inputs && n.inputs.lora_name) {
                                    builtinNames.add(n.inputs.lora_name);
                                }
                            }
                            loraState.active = p.loras.filter(l => !builtinNames.has(l.name));
                        } else {
                            loraState.active = p.loras;
                        }
                    } catch(_) {
                        loraState.active = p.loras;
                    }
                    // 补齐 active 中每个 LoRA 的 preview 字段(如有 loraMap)
                    if (loraState.loraMap) {
                        loraState.active.forEach(function(a) {
                            if (!a.preview && loraState.loraMap[a.name] && loraState.loraMap[a.name].preview) {
                                a.preview = loraState.loraMap[a.name].preview;
                            }
                        });
                    }
                    // 刷新 LoRA 激活栏（若 loraMap 尚在加载中,重试到可用为止）
                    if (typeof renderLoraActiveBar === 'function') renderLoraActiveBar();
                    if (!loraState.loraMap || Object.keys(loraState.loraMap).length === 0) {
                        var _loraRetry = setInterval(function() {
                            if (loraState.loraMap && Object.keys(loraState.loraMap).length > 0) {
                                clearInterval(_loraRetry);
                                loraState.active.forEach(function(a) {
                                    if (!a.preview && loraState.loraMap[a.name] && loraState.loraMap[a.name].preview) {
                                        a.preview = loraState.loraMap[a.name].preview;
                                    }
                                });
                                if (typeof renderLoraActiveBar === 'function') renderLoraActiveBar();
                            }
                        }, 200);
                        setTimeout(function() { clearInterval(_loraRetry); }, 5000);
                    }

                }
                // 7. 刷新参数面板 + 滚到顶部
                if (typeof updateParamsUI === 'function') updateParamsUI();
                // 8. 刷新按钮高亮（LoRA 数量变化等）
                if (typeof updatePickerButtonsHighlight === 'function') updatePickerButtonsHighlight();
                try { document.querySelector('main')?.scrollTo({top:0, behavior:'smooth'}); } catch(_){}
            },
        });
        // 收藏图片时自动保存到资产库；取消收藏时同步从资产库删除（仅删本功能新建的，去重命中的既有资产不删）
        (function() {
            var _favInFlight = {};   // galleryUrl -> true（请求进行中，防重复）
            var _favSavedAsset = {}; // galleryUrl -> { assetUrl, dedup }（本功能存入的资产库条目）
            function _favAssetToast(msg) {
                try {
                    var t = document.createElement('div');
                    t.textContent = msg;
                    t.style.cssText = 'position:fixed;left:50%;bottom:32px;transform:translateX(-50%);z-index:9999;' +
                        'background:rgba(23, 23, 22, .92);color:#eeede9;padding:8px 16px;border-radius:8px;' +
                        'font-size:13px;letter-spacing:.03em;box-shadow:0 4px 18px rgba(0, 0, 0, .35);pointer-events:none;';
                    document.body.appendChild(t);
                    setTimeout(function() { t.style.transition = 'opacity .4s'; t.style.opacity = '0'; }, 1600);
                    setTimeout(function() { if (t.parentNode) t.parentNode.removeChild(t); }, 2100);
                } catch (_) {}
            }
            if (window.GalleryDisplay && GalleryDisplay.Base && GalleryDisplay.Base.bus &&
                typeof GalleryDisplay.Base.bus.on === 'function') {
                function _findPromptByUrl(u) {
                    try {
                        var items = (window.GalleryList && GalleryList.allHistory) || [];
                        for (var i = 0; i < items.length; i++) {
                            var r = items[i];
                            if (r && r.images && r.images.indexOf(u) !== -1) return r.prompt || '';
                        }
                    } catch (e) {}
                    return '';
                }
                GalleryDisplay.Base.bus.on('fav:changed', function(ev) {
                    if (!ev || !ev.url) return;
                    var gUrl = ev.url;
                    var gPrompt = _findPromptByUrl(gUrl);
                    if (ev.added) {
                        // 已收藏且在同步中或已存过，跳过
                        if (_favInFlight[gUrl] || _favSavedAsset[gUrl]) return;
                        _favInFlight[gUrl] = true;
                        if (window.AssetLibrary && typeof AssetLibrary.saveFavorite === 'function') {
                            AssetLibrary.saveFavorite(gUrl, gPrompt).then(function(res) {
                                _favSavedAsset[gUrl] = { id: res.id, url: res.url, dedup: !!res.dedup };
                                console.log('[收藏] 已保存到资产库:', gUrl, 'dedup=', !!res.dedup);
                                _favAssetToast(res.dedup ? '已收藏（资产库已有该图）' : '已收藏并保存到资产库');
                                if (window.AssetLibrary && typeof AssetLibrary.invalidate === 'function') {
                                    try { AssetLibrary.invalidate(); } catch (_) {}
                                }
                            }).catch(function(e) {
                                console.warn('[收藏] 保存到资产库异常:', e);
                                _favAssetToast('收藏成功，但保存到资产库失败');
                            }).then(function() {
                                delete _favInFlight[gUrl];
                            });
                        } else {
                            delete _favInFlight[gUrl];
                        }
                    } else {
                        // 取消收藏：若本功能曾存入该图（且非去重命中），同步删除
                        var rec = _favSavedAsset[gUrl];
                        delete _favSavedAsset[gUrl];
                        delete _favInFlight[gUrl];
                        if (rec && !rec.dedup) {
                            if (window.AssetLibrary && typeof AssetLibrary.removeFavorite === 'function') {
                                AssetLibrary.removeFavorite(rec.id).then(function() {
                                    console.log('[取消收藏] 已从资产库删除:', rec.id);
                                    _favAssetToast('已取消收藏并从资产库删除');
                                    if (window.AssetLibrary && typeof AssetLibrary.invalidate === 'function') {
                                        try { AssetLibrary.invalidate(); } catch (_) {}
                                    }
                                }).catch(function(e) {
                                    console.warn('[取消收藏] 删除资产库异常:', e);
                                    _favAssetToast('已取消收藏，但资产库删除失败');
                                });
                            }
                        } else if (rec && rec.dedup) {
                            // 去重命中：该图在收藏前已存在于资产库，不删除
                            console.log('[取消收藏] 资产库原已存在该图，保留:', rec.url);
                        }
                    }
                });
            }
        })();
        }
        bootZimageGallery();
        // 长按批量管理已通过上方 GalleryDisplay.init({ longPressToSelect: true }) 接入，
        // 由 gallery-display.js 内真正的 HistoryBulkManager.attach 生效（避免重复 attach 被 return）。
        // 旧文件名 → 新相对路径(迁移 localStorage 中保存的工作流选择)
        const LEGACY_WF_MAP = {
            'Z-Image.json': 'text2image/z-image.json',
            'anima 动漫文生图.json': 'text2image/anima.json',
            'Krea2-Turbo.json': 'text2image/krea2-turbo.json',
            'Ideogram4-Structured.json': 'text2image/ideogram4-structured.json',
            'Ideogram4.json': 'text2image/ideogram4.json',
            'Boogu-Base.json': 'text2image/boogu-base.json',
            'Boogu-Turbo.json': 'text2image/boogu-turbo.json',
        };
        const savedRaw = localStorage.getItem('zimage_workflow');
        const savedWf = (savedRaw && LEGACY_WF_MAP[savedRaw]) || savedRaw;
        if (savedWf && (savedWf.startsWith('text2image/') || LEGACY_WF_MAP[savedRaw])) switchWorkflow(savedWf);
        else updateParamsUI();
        ModelVisibility.subscribe(syncVisibleModels);
        // 可用性快照是后台到的：到达后把当前已选中的不可用模型切走并重绘菜单
        if (window.ModelAvailability) window.ModelAvailability.subscribe(function () {
            syncVisibleModels();
            renderUnifiedModelMenu();
        });
        loadBuiltinWorkflowMeta();
        // 瀑布流自愈：任何路径往 #masonry 增删卡片都触发一次分栏重算（消除多列陈旧碎片导致的重叠）
        (function watchMasonryReflow() {
            const setup = () => {
                const el = document.getElementById('masonry');
                if (!el || el.dataset.reflowWatched) return;
                el.dataset.reflowWatched = '1';
                new MutationObserver(scheduleMasonryReflow).observe(el, { childList: true });
            };
            setup();
            document.addEventListener('DOMContentLoaded', setup, { once: true });
        })();

        // ============================================================
        //  LoRA 管理器（已提取为独立模块 static/modules/lora-manager.js）
        //  兼容别名定义在脚本顶部
        // ============================================================
        function bootLoraManager() {
            if (typeof LoraManager === 'undefined') {
                document.addEventListener('DOMContentLoaded', bootLoraManager, { once: true });
                return;
            }
            LoraManager.init();
            // 初始化时根据当前工作流设置 LoRA 过滤
            if (currentWorkflow) LoraManager.setWorkflowFilter(currentWorkflow);
            const _origLoraSW = switchWorkflow;
            switchWorkflow = function(name) {
                _origLoraSW(name);
                LoraManager.setWorkflowFilter(name);
                LoraManager.updateVisibility();
                // 如果 LoRA 选择器已打开，刷新数据
                const shell = document.getElementById('loraPickerShell');
                if (shell && shell.classList.contains('is-open')) {
                    setTimeout(() => {
                        if (typeof loraPickerRefreshData === 'function') loraPickerRefreshData();
                    }, 50);
                }
            };
        }
        bootLoraManager();

        function updatePickerButtonsHighlight() {
            const promptInput = document.getElementById('prompt');
            const parts = splitPrompt(promptInput ? promptInput.value : '');
            const lowerSet = new Set(parts.map(p => p.toLowerCase()));

            // ---- 角色（旧版本写法：直接 typeof + 每次重建 Set，绕开 safeDbAvailable / getCharIndex 缓存链 bug） ----
            let charCount = 0;
            try {
                if (typeof ANIMA_CHAR_DB !== 'undefined' && ANIMA_CHAR_DB && ANIMA_CHAR_DB.length > 0) {
                    const _charNameSet = new Set(ANIMA_CHAR_DB.map(c => (c.name || '').toLowerCase()).filter(Boolean));
                    const _charTriggerSet = new Set();
                    ANIMA_CHAR_DB.forEach(c => {
                        if (Array.isArray(c.triggers)) c.triggers.forEach(t => _charTriggerSet.add(String(t).toLowerCase()));
                        else if (typeof c.trigger === 'string') _charTriggerSet.add(c.trigger.toLowerCase());
                    });
                    parts.forEach(t => {
                        if (!t) return;
                        if (promptHasArtistToken(t) || t.startsWith('[')) return;
                        const tl = t.toLowerCase();
                        if (_charNameSet.has(tl) || _charTriggerSet.has(tl)) charCount++;
                    });
                }
            } catch (_) {}
            setPickerButtonState('charPickerBtn', 'charPickerBtnText', charCount, ' 角色');

            // ---- 画师（旧版本写法） ----
            let artistCount = 0;
            try {
                if (typeof ANIMA_ARTIST_DB !== 'undefined' && ANIMA_ARTIST_DB && ANIMA_ARTIST_DB.length > 0) {
                    const _artistNameSet = new Set(ANIMA_ARTIST_DB.map(a => (a.name || '').toLowerCase()).filter(Boolean));
                    parts.forEach(t => {
                        const name = extractArtistName(t);
                        if (name && _artistNameSet.has(name.toLowerCase())) artistCount++;
                    });
                }
            } catch (_) {}
            setPickerButtonState('artistPickerBtn', 'artistPickerBtnText', artistCount, ' 画师');

            // ---- 预设（旧版本写法） ----
            let presetCount = 0;
            try {
                if (typeof _flatIndex !== 'undefined' && _flatIndex && _flatIndex.length > 0) {
                    const seenKeys = new Set();
                    _flatIndex.forEach(p => {
                        if (!p) return;
                        const name = (p.name || '').toLowerCase();
                        const prompt = (p.prompt || '').toLowerCase();
                        if ((name && lowerSet.has(name)) || (prompt && lowerSet.has(prompt))) {
                            const key = (p.category_id || p.category || '') + ':' + (p.id || p.name);
                            if (!seenKeys.has(key)) { seenKeys.add(key); presetCount++; }
                        }
                    });
                }
            } catch (_) {}
            setPickerButtonState('presetPickerBtn', 'presetPickerBtnText', presetCount, ' 预设');
            setPickerButtonState('promptPickerBtn', 'promptPickerBtnText', window.GenerationPromptLibrary ? GenerationPromptLibrary.count() : charCount + artistCount + presetCount, ' 提示词');

            // ---- 参考图 ----
            var refCount = (typeof _refImgMgr !== 'undefined' && _refImgMgr) ? _refImgMgr.getCount() : 0;
            setPickerButtonState('refImageBtn', 'refImageBtnText', refCount, ' 参考图');

            // LoRA
            updateLoraSwitcherVisibility();
        }
        // 暴露到 window 供各选择器脚本调用
        window.updatePickerButtonsHighlight = updatePickerButtonsHighlight;

        function syncPickerStatesFromPrompt() {
            const promptInput = document.getElementById('prompt');
            if (!promptInput) return;
            const parts = splitPrompt(promptInput.value);
            const lowerSet = new Set(parts.map(p => p.toLowerCase()));

            // ---- 角色（旧版本写法：直接 typeof + 每次重建 Set，绕开 safeDbAvailable / getCharIndex 缓存链 bug） ----
            try {
                if (typeof pickerSelected !== 'undefined' && typeof ANIMA_CHAR_DB !== 'undefined' && ANIMA_CHAR_DB && ANIMA_CHAR_DB.length > 0) {
                    const _charNameSet = new Set(ANIMA_CHAR_DB.map(c => (c.name || '').toLowerCase()).filter(Boolean));
                    const _charTriggerSet = new Set();
                    ANIMA_CHAR_DB.forEach(c => {
                        if (Array.isArray(c.triggers)) c.triggers.forEach(t => _charTriggerSet.add(String(t).toLowerCase()));
                        else if (typeof c.trigger === 'string') _charTriggerSet.add(c.trigger.toLowerCase());
                    });
                    // 1) 移除：pickerSelected 中已不在 prompt 的项
                    let newPickerSelected = pickerSelected.filter(name => {
                        if (!name) return false;
                        const nl = name.toLowerCase();
                        if (lowerSet.has(nl)) return true;
                        const char = ANIMA_CHAR_DB.find(c => (c.name || '').toLowerCase() === nl);
                        if (!char) return false;
                        const triggers = Array.isArray(char.triggers) ? char.triggers : (char.trigger ? [char.trigger] : []);
                        return triggers.some(t => lowerSet.has(String(t || '').toLowerCase()));
                    });
                    // 2) 添加：prompt 中「确实是角色」的 token 但 pickerSelected 还没有的
                    const existing = new Set(newPickerSelected.map(n => n.toLowerCase()));
                    parts.forEach(t => {
                        if (!t) return;
                        if (promptHasArtistToken(t) || t.startsWith('[')) return;
                        const tl = t.toLowerCase();
                        if (existing.has(tl)) return;
                        if (_charNameSet.has(tl) && !_charTriggerSet.has(tl)) {
                            newPickerSelected.push(t);
                            existing.add(tl);
                        } else if (_charTriggerSet.has(tl)) {
                            // 是 trigger：从 DB 里找对应的真实 name
                            const hit = ANIMA_CHAR_DB.find(c => (c.trigger || '').toLowerCase() === tl || (Array.isArray(c.triggers) && c.triggers.some(x => String(x).toLowerCase() === tl)));
                            if (hit && !existing.has(hit.name.toLowerCase())) {
                                newPickerSelected.push(hit.name);
                                existing.add(hit.name.toLowerCase());
                            }
                        }
                    });
                    pickerSelected = newPickerSelected;
                    if (typeof pickerLastAppliedTokens !== 'undefined') {
                        pickerLastAppliedTokens = new Set(pickerSelected.map(t => t.toLowerCase()));
                    }
                }
            } catch (_) {}

            // ---- 画师（旧版本写法） ----
            try {
                if (typeof artistPickerSelected !== 'undefined' && typeof ANIMA_ARTIST_DB !== 'undefined' && ANIMA_ARTIST_DB && ANIMA_ARTIST_DB.length > 0) {
                    const _artistNameSet = new Set(ANIMA_ARTIST_DB.map(a => (a.name || '').toLowerCase()).filter(Boolean));
                    // 1) 移除
                    let newArtistSel = artistPickerSelected.filter(name => {
                        if (!name) return false;
                        const nl = name.toLowerCase();
                        return lowerSet.has('@' + nl) || lowerSet.has('by ' + nl);
                    });
                    // 2) 添加
                    const existingArtist = new Set(newArtistSel.map(n => n.toLowerCase()));
                    parts.forEach(t => {
                        if (!t) return;
                        const name = extractArtistName(t);
                        if (!name) return;
                        const nl = name.toLowerCase();
                        if (existingArtist.has(nl)) return;
                        if (_artistNameSet.has(nl)) {
                            newArtistSel.push(name);
                            existingArtist.add(nl);
                        }
                    });
                    artistPickerSelected = newArtistSel;
                    if (typeof artistPickerLastAppliedTokens !== 'undefined') {
                        // 只记录已知画师的 @ token，排除 LoRA 触发词
                        const currentArtistTokens = parts.filter(p => {
                            if (!promptHasArtistToken(p)) return false;
                            const n = extractArtistName(p);
                            return n && _artistNameSet.has(n.toLowerCase());
                        });
                        artistPickerLastAppliedTokens = new Set(currentArtistTokens.map(t => t.toLowerCase()));
                    }
                }
            } catch (_) {}

            // ---- 预设 ----
            try {
                if (typeof presetPickerSelected !== 'undefined') {
                    const pidx = getPresetIndex();
                    if (pidx.built) {
                        const matchedIds = new Set();
                        pidx.byKey.forEach(p => {
                            const k = isPresetMatched(lowerSet, p);
                            if (k) matchedIds.add(k);
                        });
                        // 1) 移除
                        let newPresetSel = presetPickerSelected.filter(p => {
                            const key = (p.category_id || p.category || '') + ':' + (p.id || p.name);
                            return matchedIds.has(key);
                        });
                        // 2) 添加：prompt 命中的预设（但 pickerSelected 中没有的）
                        const existingKeys = new Set(newPresetSel.map(p => (p.category_id || p.category || '') + ':' + (p.id || p.name)));
                        pidx.byKey.forEach(p => {
                            const key = isPresetMatched(lowerSet, p);
                            if (key && !existingKeys.has(key)) {
                                newPresetSel.push(p);
                                existingKeys.add(key);
                            }
                        });
                        presetPickerSelected = newPresetSel;
                        if (typeof presetPickerLastAppliedTokens !== 'undefined') {
                            const newSet = new Set();
                            pidx.byKey.forEach(p => {
                                const key = isPresetMatched(lowerSet, p);
                                if (key) {
                                    const t = (p.prompt || p.name || p.id || '').trim().toLowerCase();
                                    if (t) newSet.add(t);
                                }
                            });
                            presetPickerLastAppliedTokens = newSet;
                        }
                    }
                }
            } catch (_) {}

            // ---- LoRA：自动按触发词/文件名匹配的功能已移除 ----
            // 现在 LoRA 仅由用户在 LoRA 选择器中手动勾选，勾选结果记入图片生成参数。
            // 不再根据提示词文本自动增删 loraState.active（避免写实提示词里的通用词
            // 如 detailed/photorealistic/sharp 被误挂上对应 LoRA）。

            // ---- 刷新按钮高亮/角标 ----
            if (typeof updatePickerButtonsHighlight === 'function') {
                updatePickerButtonsHighlight();
            }
        }
        // 暴露到 window，方便其他模块/调试调用
        window.syncPickerStatesFromPrompt = syncPickerStatesFromPrompt;

        // 监听 prompt 输入变化：用户手动修改或清空时，反向同步选择器状态
        document.addEventListener('DOMContentLoaded', () => {
            const promptEl = document.getElementById('prompt');
            if (promptEl) {
                // 打字时的同步由 schedulePromptSync 合并，避免每个字都扫描角色库和重绘标签
                promptEl.addEventListener('input', () => {
                    if (promptEl._composing) return;
                    if (typeof window.schedulePromptSync === 'function') window.schedulePromptSync();
                });
                // 额外保底：paste 事件
                promptEl.addEventListener('paste', () => {
                    // 需等 paste 完成后 value 才更新，microtask 够了
                    Promise.resolve().then(() => {
                        if (typeof syncPickerStatesFromPrompt === 'function') {
                            syncPickerStatesFromPrompt();
                        }
                        if (typeof PromptTranslateUI !== 'undefined' && typeof PromptTranslateUI.updateVisibility === 'function') {
                            PromptTranslateUI.updateVisibility();
                        }
                    });
                });
                // Shift+Enter 触发生成
                promptEl.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter' && e.shiftKey) {
                        e.preventDefault();
                        const btn = document.getElementById('mainGenBtn');
                        if (btn && !btn.disabled) btn.click();
                    }
                });
            }
        });

        document.addEventListener('DOMContentLoaded', () => {
            if (window.lucide && typeof lucide.createIcons === 'function') {
                try { lucide.createIcons(); } catch (e) {}
            }
            if (typeof window.updatePromptTags === 'function') updatePromptTags();
            if (typeof spPickerInit === 'function') spPickerInit();
            if (typeof spmInit === 'function') spmInit();

            // 初始化翻译 Toggle
            if (typeof PromptTranslateUI !== 'undefined') {
                const promptEl = document.getElementById('prompt');
                // 读取提示词: 兼容 textarea (value) 和 contenteditable div (innerText)
                function readPromptText() {
                    if (!promptEl) return '';
                    // contenteditable div 没有 .value, 用 innerText
                    return promptEl.innerText || promptEl.textContent || promptEl.value || '';
                }
                PromptTranslateUI.init('translateBtnContainer', {
                    getText: readPromptText,
                    onApply: function(text) {
                        if (promptEl) {
                            // contenteditable 模式: 替换文本节点内容,保留 ref-chip
                            Array.from(promptEl.childNodes).forEach(node => {
                                if (!(node.nodeType === 1 && node.classList && node.classList.contains('ref-chip'))) {
                                    promptEl.removeChild(node);
                                }
                            });
                            // 追加新文本
                            promptEl.appendChild(document.createTextNode(text));
                            promptEl.dispatchEvent(new Event('input', { bubbles: true }));
                        }
                    },
                    onLangChange: function(mode) {
                        window.PROMPT_TAGS_LANG_MODE = mode;
                        localStorage.setItem('prompt_tags_lang_mode', mode);
                        if (typeof updatePromptTags === 'function') updatePromptTags();
                    }
                });
            }

            // 初始化智能提示词组件。prompt-module.js 是 defer 的，这段可能在它之前就跑，
            // 所以挂到 DOMContentLoaded 再重试几次，避免「角色技能」按钮整块没挂上。
            function initSmartPromptOnce() {
                if (typeof SmartPrompt === 'undefined') return false;
                const host = document.getElementById('smartPromptContainer');
                if (!host || host.dataset.spReady === '1') return !!host;
                const promptEl = document.getElementById('prompt');
                SmartPrompt.init('smartPromptContainer', {
                    getText: () => promptEl ? promptEl.value : '',
                    setText: function(text) {
                        if (promptEl) {
                            promptEl.value = text;
                            promptEl.dispatchEvent(new Event('input'));
                        }
                    },
                    isIdeogram4Mode: function() {
                        return typeof currentWorkflow !== 'undefined' && currentWorkflow.toLowerCase().includes('ideogram4');
                    },
                    setIdeogram4Json: function(json) {
                        ideogram4JsonPrompt = json || '';
                    },
                    syncPicker: function() {
                        if (typeof syncPickerStatesFromPrompt === 'function') syncPickerStatesFromPrompt();
                    },
                    onPromptUpdate: function() {
                        if (typeof updatePromptTags === 'function') updatePromptTags();
                    },
                    onLongPress: function() {
                        if (typeof spPickerOpen === 'function') spPickerOpen();
                    }
                });
                host.dataset.spReady = '1';
                return true;
            }
            window.__initSmartPrompt = initSmartPromptOnce;
            [0, 120, 400, 900, 1800].forEach(delay => setTimeout(initSmartPromptOnce, delay));
            document.addEventListener('DOMContentLoaded', initSmartPromptOnce);
            window.addEventListener('load', initSmartPromptOnce);

            // 初始化提示词方案组件
            if (typeof RandomPrompt !== 'undefined') {
                RandomPrompt.init('randomPromptContainer', {
                    onApply: function(result) {
                        // 将随机结果覆盖到提示词框
                        const promptEl = document.getElementById('prompt');
                        if (promptEl && result.positive) {
                            promptEl.value = result.positive;
                            promptEl.dispatchEvent(new Event('input'));
                        }

                        // 如果有负向提示词，应用到负向框
                        if (result.negative) {
                            const negEl = document.getElementById('negativePrompt');
                            if (negEl) {
                                negEl.value = result.negative;
                            }
                        }
                    }
                });
            }

            // === 「⚡ 生成」按钮长按 → 启动/停止自动生成 ===
            (function bindMainGenLongPress() {
                const btn = document.getElementById('mainGenBtn');
                if (!btn || document.body.classList.contains('chat-layout')) return;
                btn.title = '单击生成 | 长按自动生成';

                let pressTimer = null;
                let longPressFired = false;
                const LONG_PRESS_MS = 600;

                function startPress(e) {
                    longPressFired = false;
                    btn.classList.add('btn-render-longpress');
                    pressTimer = setTimeout(() => {
                        longPressFired = true;
                        pressTimer = null;
                        btn.classList.remove('btn-render-longpress');
                        // 调用 RandomPrompt 的自动生成 API
                        if (typeof RandomPrompt !== 'undefined' && RandomPrompt.toggleAutoGen) {
                            RandomPrompt.toggleAutoGen();
                        }
                        // 防止 long-press 之后 mouseup 意外触发原生 onclick
                        setTimeout(() => { longPressFired = false; }, 100);
                    }, LONG_PRESS_MS);
                }
                function endPress() {
                    btn.classList.remove('btn-render-longpress');
                    if (pressTimer) {
                        clearTimeout(pressTimer);
                        pressTimer = null;
                    }
                    // 短按不拦截（让原生 onclick 继续处理生成）
                }
                function cancelPress() {
                    btn.classList.remove('btn-render-longpress');
                    if (pressTimer) {
                        clearTimeout(pressTimer);
                        pressTimer = null;
                    }
                }

                btn.addEventListener('mousedown', startPress);
                btn.addEventListener('mouseup', endPress);
                btn.addEventListener('mouseleave', cancelPress);
                btn.addEventListener('touchstart', startPress, { passive: true });
                btn.addEventListener('touchend', endPress);
                btn.addEventListener('touchcancel', cancelPress);

                // 拦截 long-press 之后的 click，避免双触发
                btn.addEventListener('click', (e) => {
                    if (longPressFired) {
                        e.stopImmediatePropagation();
                        e.preventDefault();
                        longPressFired = false;
                    }
                }, true);

                // === 自动生成状态同步：轮询快照 → 按钮上显示计数/倒计时 + 动效 ===
                const btnIcon = document.getElementById('btnIcon');
                const btnText = document.getElementById('btnText');
                const btnBadge = document.getElementById('btnAutoBadge');
                const origIconHTML = btnIcon ? btnIcon.outerHTML : '';
                const origText = btnText ? btnText.textContent : '生成';

                function fmtCountdown(ms) {
                    const total = Math.ceil(ms / 1000);
                    const m = Math.floor(total / 60);
                    const s = total % 60;
                    return (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
                }

                function applyAutoGenVisual(snap) {
                    if (snap.running) {
                        btn.classList.add('btn-render-autogen');
                        if (btnText) btnText.textContent = '自动';
                        if (btnIcon) btnIcon.outerHTML = '<i data-lucide="loader" id="btnIcon" class="w-3.5 h-3.5" style="animation:spin 1s linear infinite"></i>';
                        if (btnBadge) {
                            btnBadge.style.display = 'inline-block';
                            if (snap.mode === 'count') {
                                const cur = snap.currentCount || 0;
                                const tot = snap.totalCount || 0;
                                btnBadge.textContent = cur + '/' + tot;
                            } else {
                                btnBadge.textContent = snap.remainingMs > 0 ? fmtCountdown(snap.remainingMs) : '00:00';
                            }
                        }
                    } else {
                        btn.classList.remove('btn-render-autogen');
                        if (btnText) btnText.textContent = origText;
                        // 复原 zap 图标
                        const cur = document.getElementById('btnIcon');
                        if (cur && !cur.getAttribute('data-lucide')) {
                            cur.outerHTML = origIconHTML;
                        } else if (cur && cur.getAttribute('data-lucide') !== 'zap') {
                            cur.outerHTML = origIconHTML;
                        }
                        if (btnBadge) {
                            btnBadge.style.display = 'none';
                            btnBadge.textContent = '00:00';
                        }
                    }
                }

                // 补一个 spin 动画
                if (!document.getElementById('btn-render-spin-style')) {
                    const st = document.createElement('style');
                    st.id = 'btn-render-spin-style';
                    st.textContent = '@keyframes spin { from{transform:rotate(0)} to{transform:rotate(360deg)} }';
                    document.head.appendChild(st);
                }

                // 隐藏页暂停展示刷新，自动生成任务仍继续运行。
                PageLifecycle.poll(() => {
                    if (typeof RandomPrompt === 'undefined' || !RandomPrompt.getAutoGenSnapshot) return;
                    const snap = RandomPrompt.getAutoGenSnapshot();
                    applyAutoGenVisual(snap);
                }, 250);
            })();

            // 时间轴：复用画廊模块（timeline.js）GalleryTimeline，挂载到 #masonry（自带 MutationObserver + 轮询兜底）
            // [已暂时停用] 时间轴功能暂不稳定，先不接入使用；保留模块与脚本，需要时取消下一行注释即可恢复。
            // if (window.GalleryTimeline) GalleryTimeline.attach({ container: '#masonry' });

        });
    