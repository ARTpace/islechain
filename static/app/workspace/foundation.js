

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
