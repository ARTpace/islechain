        /* ==================== 在线API 引擎（cloud） ==================== */
        let _cloudProviders = [];
        let _cloudCatalog = [];
let _imageCatalogModels = [];
        let _cloudProviderId = '';
        let _cloudModels = [];
        let _cloudModel = '';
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
            if (el) el.textContent = currentEngine === 'cloud' ? (modelDisplayName(_cloudModel, cloudProviderOf()) || '模型') : (getCurrentModelMode() || '模型');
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
            // 统一入口：目录（模型优先、按「模型与 API 顺序」排）由组件统一取，这里只给当前值和回调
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
                onPick: function (row, meta) {
                    if (row.kind === 'cloud') { pickUnifiedModel('cloud', row.provider, row.model); return; }
                    if (comfyOff) return;
                    const fromTier = Boolean(meta && meta.fromTier);
                    pickLocalRow(row, fromTier);
                    if (fromTier) return;
                    closeUnifiedModelMenu();
                    updateUnifiedModelLabel();
                },
                onSettings: _hostSettingsAllowed ? function (row) {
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
            cloudLoadImageCatalog();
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
                } catch (e) {}
                _cloudProviderId = a || '';
                _cloudModel = b || '';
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

        function cloudBuildProviderMenu() {
            const menu = document.getElementById('cloudProviderMenu');
            if (!menu) return;
            menu.innerHTML = _cloudProviders.map(function (p) {
                return '<div onclick="cloudSetProvider(\'' + p.id + '\')" data-provider="' + p.id + '" class="anima-ctrl-menu-item ' + (p.id === _cloudProviderId ? 'active' : '') + '">' +
                    '<i data-lucide="cloud" class="w-3 h-3"></i>' +
                    '<span>' + (p.name || p.id) + (p.has_key ? ' ✓' : '') + '</span>' +
                    '<span class="chk" style="opacity:' + (p.id === _cloudProviderId ? 1 : 0) + '">✓</span></div>';
            }).join('');
            if (window.lucide && typeof window.lucide.createIcons === 'function') window.lucide.createIcons();
        }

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
            } catch (e) {
                console.error('[cloud] 加载平台失败:', e);
            }
        }
        // 统一模型目录：菜单以它为准（模型优先、跨平台合并、按「模型与 API 顺序」排）
        async function cloudLoadImageCatalog() {
            try {
                const res = await fetch('/api/image-models', { cache: 'no-store' });
                if (!res.ok) return;
                const data = await res.json();
                _imageCatalogModels = data.models || [];
                const menu = document.getElementById('unifiedModelMenu');
                if (menu && (menu.classList.contains('force-open') || menu.classList.contains('is-open'))) renderUnifiedModelMenu();
            } catch (e) { console.warn('[cloud] 加载模型目录失败', e); }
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
            } catch (e) {}
            const _cgc = document.getElementById('cloudGenControls');
            if (_cgc) _cgc.innerHTML = cloudGenControlsHtml();
            await cloudLoadProviders();
            cloudLoadImageCatalog();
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
            cloudLoadImageCatalog();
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

