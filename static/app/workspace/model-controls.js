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
