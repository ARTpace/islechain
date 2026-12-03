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
    