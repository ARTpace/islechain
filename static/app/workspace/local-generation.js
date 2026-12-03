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

