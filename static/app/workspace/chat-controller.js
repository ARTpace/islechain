
        if (new URLSearchParams(location.search).get('chat') === '1') {
            const textAssistant = new URLSearchParams(location.search).get('assistant') === '1';
            document.body.classList.add('chat-layout');
            document.body.classList.toggle('text-assistant', textAssistant);
            if (textAssistant) document.title = '文字助手';
            // 输入栏排版：工具键移到底栏左侧，模型紧邻发送键，参数留在模型左边
            (() => {
                const composer = document.getElementById('generationComposer');
                const bar = composer?.querySelector('.control-bar');
                const tools = composer?.querySelector('.prompt-row');
                const model = document.getElementById('unifiedModelWrap');
                const send = document.getElementById('mainGenBtn');
                if (!bar || !tools || !model || !send) return;
                bar.prepend(tools);
                send.parentElement.insertBefore(model, send);
            })();
            const topbar = document.getElementById('chatTopbar');
            const thread = document.createElement('div');
            thread.id = 'chatThread';
            if (topbar) topbar.after(thread);
            else document.body.insertBefore(thread, document.body.firstChild);
            window.ChatOutline.mount(thread);
            const drawer = document.createElement('div');
            drawer.className = 'chat-drawer';
            drawer.innerHTML = '<div class="chat-drawer-header"></div><div class="chat-drawer-body"></div>';
            const drawerBody = drawer.querySelector('.chat-drawer-body');
            const toolbar = document.getElementById('toolbarFixed');
            const gallery = document.querySelector('main');
            function parkGalleryChrome(el) {
                if (!el) return;
                const pinTop = el.classList && el.classList.contains('history-bulk-toolbar');
                if (pinTop) {
                    if (el.parentElement !== drawerBody || drawerBody.firstElementChild !== el) drawerBody.insertBefore(el, drawerBody.firstChild);
                    return;
                }
                if (el.parentElement !== drawerBody) drawerBody.appendChild(el);
            }
            parkGalleryChrome(toolbar);
            parkGalleryChrome(gallery);
            parkGalleryChrome(document.querySelector('.history-bulk-toolbar'));
            parkGalleryChrome(document.getElementById('galleryScrollToTop'));
            document.body.appendChild(drawer);
            new MutationObserver(() => {
                parkGalleryChrome(document.querySelector('.history-bulk-toolbar'));
                parkGalleryChrome(document.getElementById('galleryScrollToTop'));
                syncGalleryDrawer();
            }).observe(document.body, { childList: true });
            const galleryBtn = document.getElementById('chatGalleryBtn');
            function syncGalleryDrawer() {
                if (!galleryBtn) return;
                const open = drawer.classList.contains('open');
                const host = open ? drawer.querySelector('.history-bulk-toolbar') || drawer.querySelector('.chat-drawer-header') : topbar;
                if (host && galleryBtn.parentElement !== host) host.appendChild(galleryBtn);
                galleryBtn.classList.toggle('active', open);
                galleryBtn.title = open ? '收起生成图' : '生成图';
                galleryBtn.setAttribute('aria-label', galleryBtn.title);
                galleryBtn.setAttribute('aria-expanded', String(open));
            }
            new MutationObserver(syncGalleryDrawer).observe(drawer, { attributes: true, attributeFilter: ['class'] });
            syncGalleryDrawer();
            if (galleryBtn) galleryBtn.onclick = () => {
                drawer.classList.toggle('open');
                syncGalleryDrawer();
            };
            const seen = new Set();
            let armed = false;
            let conversationId = '';
            let chatBusy = false;
            let assistantPersona;
            if (textAssistant) {
                assistantPersona = window.ChatPersonaPicker.create({
                    container: document.getElementById('assistantPersona'),
                    getHeaders: chatHeaders,
                    onSelect(id) {
                        if (chatBusy) { UIKit.toast('请先停止当前任务', {type:'info'}); return; }
                        if (conversationId && id !== assistantPersona.getValue()) startNewChat();
                        assistantPersona.setValue(id);
                    },
                });
            }
            let selectedChatImage = null;
            let selectedChatRegion = null;
            let lastChatError = '';
            let referenceRevision = 0, sentReferenceRevision = -1;
            window.addEventListener('chat-reference-upload-changed', () => { referenceRevision++; selectChatImage(null); });
            // 引用改成「单轮上下文」：只保留选中状态与图片高亮，不再渲染操作条。
            // 修改意图统一由 sendChat 现算，选中状态发完即清，不用手动取消引用。
            function selectChatImage(src, card) {
                if (selectedChatImage !== src) selectedChatRegion = null;
                selectedChatImage = src;
                thread.querySelectorAll('.is-reference').forEach(node => node.classList.remove('is-reference'));
                if (card && src) card.classList.add('is-reference');
            }
            function recentChatImages(limit) {
                return Array.from(thread.querySelectorAll('.chat-image-content')).slice(-(limit || 10))
                    .map(node => ({ url:node.dataset.originalSrc || node.src, name:'会话中的图片' }))
                    .filter(item => item.url);
            }
            function pickSpokenChatImage(text) {
                const images = recentChatImages();
                if (!images.length) return null;
                const value = String(text || '');
                if (/上一张|上张|上面(那|这|的)?张|刚才(那|这)?张|最后(一|那|这)?张|上一幅|上一轮(的)?图|刚才(那|这)?图/.test(value)) return images.at(-1);
                const match = value.match(/(?:倒数第|第)\s*(\d+|[一二三四五六七八九十])\s*张/);
                if (match) {
                    const cn = '一二三四五六七八九十'.indexOf(match[1]) + 1;
                    const index = cn > 0 ? cn : Number(match[1]);
                    if (Number.isInteger(index) && index > 0) return images.at(-index) || null;
                }
                return null;
            }
            function chatUserId() {
                try {
                    const user = JSON.parse(localStorage.getItem('xy_auth_user') || 'null');
                    if (user && user.username) return String(user.username);
                } catch (e) {}
                return 'anonymous';
            }
            const CID_KEY = (textAssistant ? 'studio_assistant_cid:' : 'studio_chat_cid:') + chatUserId();
            function chatHeaders() {
                // HTTP 头只允许 ISO-8859-1，中文用户名直接塞进去会让 fetch 抛
                // "String contains non ISO-8859-1 code point"。后端归属由 token 决定，
                // 这里统一做百分号编码，保证任何用户名都不会炸。
                let uid = 'anonymous';
                try { uid = encodeURIComponent(chatUserId()); } catch (e) {}
                return { 'Content-Type': 'application/json', 'X-User-ID': uid };
            }
            // 角色技能抽屉、小队选择器在别的 <script> 里，需要这份头
            window.chatHeaders = chatHeaders;
            function leaveLegacyHistory() {
                const url = new URL(location.href);
                if (url.searchParams.has('legacy_chat_history')) {
                    url.searchParams.delete('legacy_chat_history');
                    window.history.replaceState(window.history.state, '', url);
                }
            }
            function rememberConversation(id) {
                if (!id) return;
                leaveLegacyHistory();
                conversationId = id;
                localStorage.setItem(CID_KEY, id);
                // 顶部「上下文」入口需要知道当前会话：只读暴露，不参与对话逻辑
                window.chatCurrentConversationId = id;
                window.ChatTodos?.switchTo(id);
                window.ChatLongTask?.switchTo({ id: id });
                window.ChatRunCards?.switchTo(id);
            }
            const AGENT_GUIDE = '你是创作助手，用中文和用户聊天。用户消息里如果带了参考图，你能直接看到这些图片，要根据画面内容来写提示词，不要说自己看不到图。只有用户明确要求画图、出图、改图或生成图片时，才在回复最后单独一行输出 IMAGE {"prompt":"给绘图模型的完整画面描述"}。不要输出代码块。普通聊天不要输出 IMAGE，也不要声称图片已经生成。参数修改严格遵循后附的当前设置与白名单。参考图会由页面在出图时一并提交。请同时遵循后附的参数控制规则。';
            const promptBox = document.getElementById('prompt');
            if (promptBox) promptBox.dataset.placeholder = '和 AI 对话，Enter 发送。要出图时直接说';
            document.addEventListener('click', event => {
                if (!event.target.closest?.('#chatAdvancedBtn')) return;
                const panel = document.getElementById('chatAdvancedPanel');
                if (!panel || panel.querySelector('[data-region-control]')) return;
                const regionButton = document.createElement('button'); regionButton.type = 'button';
                regionButton.dataset.regionControl = '1'; regionButton.className = 'anima-ctrl';
                regionButton.textContent = '框选图片修改区域';
                regionButton.title = '使用选中的图片；未选择时使用第一张上传参考图或最后生成图';
                regionButton.onclick = async () => {
                    if (chatBusy) return;
                    try {
                        const uploads = selectedChatImage ? [] : await cloudCollectRefs();
                        const latest = Array.from(thread.querySelectorAll('.chat-image-content')).at(-1);
                        const src = selectedChatImage || uploads[0]?.url || latest?.dataset.originalSrc || latest?.src;
                        if (!src) { UIKit.toast('请先添加参考图，或在生成图片上右键选择“局部修改图片”', { type: 'info' }); return; }
                        const selection = await ChatAssistant.chooseRegion(src, selectedChatRegion);
                        if (selection) { selectChatImage(src); selectedChatRegion = selection; selectChatImage(src); promptBox.focus(); }
                    } catch (error) { UIKit.toast(error.message, { type: 'error' }); }
                };
                panel.appendChild(regionButton);
            });
            const CHAT_PICK_KEY = 'studio_chat_target';
            let chatProviders = [];
            function savedChatTarget() {
                try { return JSON.parse(localStorage.getItem(CHAT_PICK_KEY) || '{}'); } catch (e) { return {}; }
            }
            function chatTargetValue(providerId, model) {
                return String(providerId || '') + '\t' + String(model || '');
            }
            function readChatTarget() {
                const raw = document.getElementById('chatTargetPick')?.value || '';
                const splitAt = raw.indexOf('\t');
                if (splitAt < 0) return { provider: raw || 'comfly', model: '' };
                return { provider: raw.slice(0, splitAt) || 'comfly', model: raw.slice(splitAt + 1) };
            }
            function renderChatTarget(list) {
                const pick = document.getElementById('chatTargetPick');
                if (!pick) return;
                const saved = savedChatTarget();
                const escAttr = value => String(value == null ? '' : value).replace(/[&<>"]/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));
                pick.innerHTML = (list || []).map(item => {
                    const models = item.models || [];
                    const options = models.map(model => {
                        const shown = String((item.labels && item.labels[model]) || '').trim() || model;
                        return '<option value="' + escAttr(chatTargetValue(item.id, model)) + '" title="' + escAttr(model) + '">' + escAttr((item.name || item.id) + ' · ' + shown) + '</option>';
                    }).join('');
                    return '<optgroup label="' + escAttr(item.name || item.id) + '">' + options + '</optgroup>';
                }).join('');
                const wanted = chatTargetValue(saved.provider, saved.model);
                if ([...pick.options].some(opt => opt.value === wanted)) pick.value = wanted;
                syncChatModelMenu();
            }
            const modelToggle = document.getElementById('chatModelToggle');
            const modelMenu = document.getElementById('chatModelMenu');
            function closeChatModelMenu() {
                modelMenu.hidden = true;
                modelToggle.setAttribute('aria-expanded', 'false');
            }
            function syncChatModelMenu() {
                const pick = document.getElementById('chatTargetPick');
                modelToggle.querySelector('span').textContent = pick.selectedOptions[0]?.textContent || '选择对话模型';
                modelToggle.title = modelToggle.querySelector('span').textContent;
                modelMenu.replaceChildren();
                for (const child of pick.children) {
                    if (child.tagName === 'OPTGROUP') {
                        const label = document.createElement('div');
                        label.className = 'unified-model-group';
                        const name = document.createElement('span');
                        name.textContent = child.label;
                        label.appendChild(name);
                        modelMenu.appendChild(label);
                    }
                    for (const option of child.tagName === 'OPTGROUP' ? child.children : [child]) {
                        const full = option.textContent || '';
                        const mark = full.indexOf(' · ');
                        const button = document.createElement('button');
                        button.type = 'button';
                        button.className = 'anima-ctrl-menu-item' + (option.selected ? ' active' : '');
                        button.title = option.title || full;
                        button.setAttribute('role', 'option');
                        button.setAttribute('aria-selected', String(option.selected));
                        const name = document.createElement('span');
                        name.textContent = mark >= 0 ? full.slice(mark + 3) : full;
                        const chk = document.createElement('span');
                        chk.className = 'chk';
                        chk.textContent = '✓';
                        chk.style.opacity = option.selected ? '1' : '0';
                        button.append(name, chk);
                        button.onclick = () => {
                            pick.value = option.value;
                            pick.dispatchEvent(new Event('change', { bubbles:true }));
                            closeChatModelMenu();
                            modelToggle.focus();
                        };
                        modelMenu.appendChild(button);
                    }
                }
            }
            modelToggle.onclick = () => {
                modelMenu.hidden = !modelMenu.hidden;
                modelToggle.setAttribute('aria-expanded', String(!modelMenu.hidden));
            };
            modelMenu.addEventListener('keydown', event => {
                if (event.key === 'Escape') { closeChatModelMenu(); modelToggle.focus(); }
                if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                    event.preventDefault();
                    const buttons = [...modelMenu.querySelectorAll('button')];
                    const index = buttons.indexOf(document.activeElement);
                    buttons[(index + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length]?.focus();
                }
            });
            document.addEventListener('click', event => {
                if (!event.composedPath().includes(modelToggle.parentElement)) closeChatModelMenu();
            });
            document.getElementById('chatTargetPick').addEventListener('change', syncChatModelMenu);
            function rememberChatTarget() {
                const target = readChatTarget();
                if (!target.provider) return;
                localStorage.setItem(CHAT_PICK_KEY, JSON.stringify(target));
            }
            const runChatRead = RequestControl.gate();
            function loadChatModels() { return runChatRead('models', performLoadChatModels); }
            async function performLoadChatModels() {
                const pick = document.getElementById('chatTargetPick');
                if (!pick) return;
                try {
                    const response = await fetch('/api/config');
                    if (!response.ok) throw new Error('读取对话模型失败');
                    const data = await response.json();
                    const list = [];
                    (data.api_providers || []).forEach(item => {
                        if (item.enabled === false || !(item.chat_models || []).length) return;
                        const av = window.ModelAvailability;
                        if (av && !av.isProviderAvailable(item.id)) return;
                        const chatModels = av ? av.filterModels('chat', item.id, item.chat_models) : item.chat_models.slice();
                        if (!chatModels.length) return;
                        list.push({ id: item.id, name: item.name || item.id, models: chatModels, labels: Object.assign({}, item.model_labels_auto || {}, item.model_labels || {}), primary: !!item.primary });
                    });
                    chatProviders = list;
                    try { localStorage.setItem('studio_chat_providers', JSON.stringify(list)); } catch (e) {}
                    const saved = savedChatTarget();
                    const savedOk = list.some(item => item.id === saved.provider && (item.models || []).indexOf(saved.model) >= 0);
                    if (!savedOk) {
                        const preferred = list.find(item => item.primary) || list[0];
                        if (preferred) localStorage.setItem(CHAT_PICK_KEY, JSON.stringify({ provider: preferred.id, model: (preferred.models || [])[0] || '' }));
                        else localStorage.removeItem(CHAT_PICK_KEY);
                    }
                    renderChatTarget(list);
                    rememberChatTarget();
                } catch (e) {
                    pick.innerHTML = '';
                    syncChatModelMenu();
                }
            }
            document.getElementById('chatTargetPick')?.addEventListener('change', rememberChatTarget);
            loadChatModels();
            if (window.ModelAvailability) window.ModelAvailability.subscribe(() => loadChatModels());
            try {
                const chatApiUpdates = new BroadcastChannel('studio-api');
                chatApiUpdates.onmessage = () => loadChatModels();
            } catch (_) {}
            // 预设注入曾经依赖 window.spPickerPresets / spPickerSelectedId，但选择器拆分到
            // modules/prompt-picker.js 之后这两个全局就没有来源了，预设规则一直没进 system_prompt。
            // 这里改为页面自己拉 /api/prompt-module；宿主仍可用 studioPresetInject === false 显式关闭。
            let chatPresetState = { presets: [], selectedId: 'default', loaded: 0 };
            async function loadChatPresetState(force) {
                if (!force && Date.now() - chatPresetState.loaded < 5000) return chatPresetState;
                try {
                    const [presetsRes, selectedRes] = await Promise.all([
                        fetch('/api/prompt-module/presets').then(r => r.json()),
                        fetch('/api/prompt-module/selected-preset').then(r => r.json())
                    ]);
                    chatPresetState = {
                        presets: presetsRes.presets || [],
                        selectedId: selectedRes.preset_id || 'default',
                        loaded: Date.now()
                    };
                } catch (e) {
                    chatPresetState.loaded = Date.now();
                }
                return chatPresetState;
            }
            function selectedChatPreset() {
                // 「无设定」时 studio_ai_setting 存的是空串，绝不能回退到服务端 selected-preset：
                // 切换 Ideogram4 等工作流会自动把后者改成 ideogram4，导致空状态徽标、
                // 输入占位文案、system_prompt 都误显示/误注入用户的预设。对话只认 AI 设定。
                let settingId = '';
                try { settingId = localStorage.getItem('studio_ai_setting') || ''; } catch (e) {}
                if (!settingId || settingId === 'default') return null;
                return (window.spPickerPresets || []).find(item => item.id === settingId) || (chatPresetState.presets || []).find(item => item.id === settingId) || null;
            }
            let chatSampling = {};
            let chatSamplingModel = null;
            function chatParameterContext() {
                const modelKey = currentEngine + ':' + (currentEngine === 'local' ? currentWorkflow : _cloudModel);
                if (chatSamplingModel !== modelKey) {
                    chatSampling = {}; chatSamplingModel = modelKey;
                    document.querySelector('[data-chat-sampling]')?.remove();
                }
                const workflow = currentEngine === 'local' ? window._wfCache?.[currentWorkflow] : null;
                const allowedSampling = ChatParameters.samplingFields(workflow);
                return {
                    engine:currentEngine, model:currentEngine === 'local' ? currentWorkflow : _cloudModel,
                    protocol:currentEngine === 'cloud' ? cloudProtocol(_cloudProviderId) : '',
                    controls:{ ...GenerationControls.getState() }, size:getAnimaSize(),
                    negative:document.getElementById('extraNegativePrompt')?.value || '',
                    sampling:{ ...allowedSampling, ...chatSampling }, allowedSampling,
                    loras:currentEngine === 'local' ? loraState.active.map(l => ({ name:l.name, strength:l.strength })) : []
                };
            }
            function applyChatParameters(spec, bubble, context) {
                if (!Object.prototype.hasOwnProperty.call(spec, 'params')) return;
                const current = chatParameterContext();
                if (context && (current.engine !== context.engine || current.model !== context.model)) throw new Error('生图模型已切换，请按当前模型重新发送要求');
                const result = ChatParameters.plan(spec.params, { ...current, sampling:chatSampling });
                const gc = GenerationControls;
                gc.setState(result.controls);
                if (current.engine === 'cloud') {
                    cloudSelectRatio(result.controls.ratioW + ':' + result.controls.ratioH);
                    cloudSelectRes(result.controls.res);
                } else {
                    gc.selectRatio(result.controls.ratioW + ':' + result.controls.ratioH, result.controls.ratioW, result.controls.ratioH);
                    gc.selectRes(result.controls.res);
                }
                gc.updateBatchCountUI(); gc.updateSeedUI();
                document.getElementById('extraNegativePrompt').value = result.negative;
                chatSampling = result.sampling;
                const advanced = document.getElementById('chatAdvancedPanel');
                if (advanced) {
                    let summary = advanced.querySelector('[data-chat-sampling]');
                    if (!summary) { summary = document.createElement('p'); summary.dataset.chatSampling = '1'; advanced.appendChild(summary); }
                    summary.textContent = '当前采样参数：' + Object.entries({ ...current.allowedSampling, ...chatSampling }).map(([key, value]) => key + ' ' + value).join(' · ');
                }
                if (!result.labels.length) return;
                // 参数说明不再单独占一行，交给图片卡片下方的执行信息行合并展示
                bubble._chatParamLabels = (bubble._chatParamLabels || []).concat(result.labels);
            }
            // 没有参考图时必须显式说清，否则提示词里「你能看到参考图、不要说自己看不到图」
            // 会让模型凭空编造一张图（曾出现「我看到你上传了一张 Blender 默认场景的截图」）
            function chatNoRefRule(hasRefs) {
                return hasRefs ? '' : '\n\n【本轮事实】用户这条消息没有附带任何图片或参考图。不要声称看到、收到或分析过图片，不要描述或猜测画面内容，也不要问「你想用这张图做什么」。确实需要图片才能完成时，请用户先添加参考图。';
            }
            function chatSystemPrompt(hasRefs) {
                const preset = selectedChatPreset();
                const rules = preset && preset.system_prompt ? String(preset.system_prompt).trim() : '';
                if (window.studioPresetInject === false || !rules) return AGENT_GUIDE + chatNoRefRule(hasRefs);
                const imageRule = hasRefs
                    ? '用户消息里如果带了参考图，你能直接看到这些图片，要根据画面来写提示词，不要说自己看不到图。'
                    : '本轮用户没有提供参考图，不要提及参考图，直接按文字描述写提示词。';
                return rules + '\n\n你同时在和用户对话。用中文简短回应。' + imageRule + '用户描述想画的画面时，按上面的预设规则写出完整绘图提示词，并在回复最后单独一行输出 IMAGE {"prompt":"完整提示词"}。不要使用代码块。普通闲聊不要输出 IMAGE，也不要声称图片已经生成。参数修改严格遵循后附的当前设置与白名单。参考图会由页面在出图时一并提交。' + chatNoRefRule(hasRefs);
            }
            window.refreshChatPresetHint = function () {
                const preset = selectedChatPreset();
                if (!promptBox) return;
                promptBox.dataset.placeholder = preset
                    ? (preset.guide?.example || '描述主体、效果与需要保留的部分；也可以先询问怎么使用')
                    : '和 AI 对话，Enter 发送。AI设定默认无设定，用模型自己';
                const empty = thread.querySelector('.chat-empty');
                if (empty && !thread.querySelector('.chat-row')) paintEmpty();
                refreshPresetGuide();
            };
            function refreshPresetGuide() {
                window.ChatPresetGuide?.mount(thread, selectedChatPreset(), promptBox, window._refImgMgr?.getFiles() || [], !!thread.querySelector('.chat-row'));
            }
            window.addEventListener('chat-reference-upload-changed', refreshPresetGuide);
            function paintEmpty() {
                if (thread.querySelector('.chat-row')) return;
                const preset = selectedChatPreset();
                thread.innerHTML = '<div class="chat-empty chat-empty--minimal">'
                    + '<div class="chat-empty__mark" aria-hidden="true"><span class="chat-empty__ring"></span><span class="chat-empty__dot"></span></div>'
                    + '<div class="chat-empty__label">描述你想生成的画面</div>'
                    + '<div class="chat-empty__preset" hidden></div>'
                    + '</div>';
                const badge = thread.querySelector('.chat-empty__preset');
                if (preset) { badge.textContent = '预设 · ' + preset.name; badge.hidden = false; }
                refreshPresetGuide();
            }
            loadChatPresetState().then(() => window.refreshChatPresetHint());
            let scrollFrame = 0;
            function scrollThread() {
                // ponytail: 恢复长对话时合并同一帧的滚动，避免逐条读取布局。
                if (scrollFrame) return;
                scrollFrame = requestAnimationFrame(() => {
                    scrollFrame = 0;
                    if (thread.dataset.readingHistory !== '1') thread.scrollTop = thread.scrollHeight;
                });
            }
            const transcript = window.ChatTranscript.create({
                thread, previewSrc: chatPreviewSrc,
                onUser: row => ensureUserActions(row),
                onAssistant: bubble => ensureChatActions(bubble, ''),
                onAppend: scrollThread
            });
            function stampChatTime(host, ts) { window.ChatTranscript.stampChatTime(host, ts); }
            function addUser(text, msgId, ts, attachments) { return transcript.addUser(text, msgId, ts, attachments); }
            function addAssistant(msgId, ts) { return transcript.addAssistant(msgId, ts); }
            function chatControlSuffix(raw, partial = false) { return window.ChatImageGeneration.chatControlSuffix(raw, partial); }
            function visibleReply(raw, streaming = false) {
                const text = String(raw || '');
                const control = chatControlSuffix(text, streaming);
                if (!control) return text.trim();
                const reply = text.slice(0, control.index).trim();
                if (reply) return reply;
                if (!control.value) return '';
                if (control.kind === 'PREFS') return '创作偏好设置';
                if (control.kind === 'PARAMS') return '参数设置：' + Object.entries(control.value.params || {}).map(([key, value]) => key + '：' + value).join(' · ');
                return '';
            }
            function splitChatReply(raw, streaming = false) {
                const spec = readImageSpec(raw);
                return { reply:visibleReply(raw, streaming), prompt:spec && spec.prompt ? String(spec.prompt).trim() : '' };
            }
            // 思考过程：默认折叠，点标题展开；只对支持 reasoning 的模型出现
            function paintThinking(bubble, text) { window.ChatTranscript.paintThinking(bubble, text); }
            // 心里话：后端剥出来的 <mood>/<pulse>/<reflect> 内容，独立折叠块，标题随手性变
            function paintInner(bubble, tag, text) { window.ChatTranscript.paintInner(bubble, tag, text); }
            function chatReplySegments(text) { return window.StudioContentPreview.segments(text); }
            function chatPartialJson(text) { return window.StudioContentPreview.partialJson(text); }
            function chatJsonPreview(value, key, depth) { return window.StudioContentPreview.jsonPreview(value, key, depth); }
            function renderChatReply(host, text) { window.StudioContentPreview.render(host, text); }
            function createChatReplyStream(bubble) {
                return window.ChatTranscript.createReplyStream({
                    paint: (text, streaming) => paintAssistant(bubble, text, streaming),
                    onUpdate: scrollThread
                });
            }
            function paintAssistant(bubble, raw, streaming = false) {
                window.ChatTranscript.paintReply(bubble, splitChatReply(raw, streaming), {
                    render: renderChatReply, onActions: ensureChatActions
                });
            }
            async function filesFromChatRefs(refs) {
                const files = [];
                for (const ref of (refs || [])) {
                    if (!ref || !ref.url) continue;
                    try {
                        const res = await fetch(ref.url);
                        const blob = await res.blob();
                        if (!blob || !blob.size) continue;
                        const type = blob.type && blob.type.indexOf('image/') === 0 ? blob.type : 'image/png';
                        files.push(new File([blob], ref.name || '参考图.png', { type }));
                    } catch (err) {}
                }
                return files;
            }
            async function deleteChatTurn(bubble) {
                const row = bubble.closest('.chat-row');
                if (!row) return;
                const prev = row.previousElementSibling;
                const userRow = !row.dataset.groupMember && prev && prev.classList.contains('user') ? prev : null;
                const ids = [row.dataset.msgId, userRow && userRow.dataset.msgId].filter(Boolean);
                const id = conversationId;
                if (!(await conversationPersistence.removeMessages(id, ids))) return;
                // A delayed deletion must not clear or repaint a different conversation.
                if (id !== conversationId || !row.isConnected) return;
                if (window.PromptPanel) PromptPanel.close();
                row.remove();
                if (userRow) userRow.remove();
                if (!thread.querySelector('.chat-row')) paintEmpty();
            }
            const messageActions = window.ChatActions.create({
                thread, onResend: options => sendChat(options),
                async onToInput(row) {
                    if (promptBox) {
                        promptBox.value = row.dataset.chatText || '';
                        promptBox.dispatchEvent(new Event('input', { bubbles: true }));
                        promptBox.focus();
                    }
                    if (typeof initRefImageManager === 'function') initRefImageManager();
                    const mgr = window._refImgMgr;
                    const files = await filesFromChatRefs(row._chatRefs);
                    if (mgr) {
                        mgr.clear();
                        if (files.length) mgr.addFiles(files);
                    }
                },
                onViewPrompt(bubble, text, toggle, e) {
                        const record = bubble._genRecord || chatRecordForBubble(bubble);
                        const shown = record ? Object.assign({}, record) : { prompt: text };
                        if (!shown.prompt) shown.prompt = text;
                        if (window.GalleryActions && typeof GalleryActions.viewPrompt === 'function') {
                            GalleryActions.viewPrompt(shown, e);
                        } else if (window.PromptPanel) {
                            PromptPanel.open({
                                cn: shown.prompt,
                                negative: shown.negative_prompt || '',
                                genParams: shown.genParams || null,
                                recordMeta: { type: shown.type, model: shown.model, seed: shown.seed },
                                anchor: toggle
                            });
                        }
                },
                onDelete: bubble => deleteChatTurn(bubble),
                async onBranch(row) {
                    const cid = conversationId;
                    const messageId = row?.dataset?.msgId || '';
                    if (!cid) { UIKit.toast('先发一句再分支', { type: 'info' }); return; }
                    try {
                        const response = await fetch('/api/conversations/' + encodeURIComponent(cid) + '/fork', {
                            method: 'POST', headers: { ...chatHeaders(), 'Content-Type': 'application/json' },
                            body: JSON.stringify({ message_id: messageId }),
                        });
                        const data = await response.json().catch(() => ({}));
                        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '创建分支失败');
                        const forked = data.conversation || {};
                        invalidateHistory();
                        await loadConversation(forked.id);
                        UIKit.toast('已从这里分支（第 ' + (Number(data.branch_at || 0) + 1) + ' 轮），原对话未改动', { type: 'success' });
                    } catch (error) {
                        UIKit.toast(error.message || '创建分支失败', { type: 'error' });
                    }
                },
                isPromptOpen: () => window.PromptPanel && PromptPanel.isOpen()
            });
            function ensureUserActions(row) { return messageActions.ensureUserActions(row); }
            function ensureChatActions(bubble, promptText) { return messageActions.ensureChatActions(bubble, promptText); }
            function chatActionBox(bubble) { return messageActions.chatActionBox(bubble); }
            function conversationCopyText() { return messageActions.conversationCopyText(); }
            function mediaPath(url) {
                const raw = String(url || '');
                try {
                    const parsed = new URL(raw, location.origin);
                    const inner = parsed.searchParams.get('url') || parsed.searchParams.get('filename') || '';
                    if (inner && (parsed.pathname === '/api/media-preview' || parsed.pathname === '/api/comfyui/view')) return mediaPath(inner);
                    return decodeURIComponent(parsed.pathname);
                } catch (e) {
                    return raw.split('?')[0];
                }
            }
            function chatRecordForBubble(bubble) {
                if (bubble._genRecord) return bubble._genRecord;
                const paths = [...bubble.querySelectorAll('img:not(.member-avatar img)')].map(img => mediaPath(img.getAttribute('data-original-src') || img.getAttribute('src') || '')).filter(Boolean);
                const history = []
                    .concat(window.__chatGenRecords || [])
                    .concat((window.GalleryList && GalleryList.allHistory) || []);
                if (!paths.length) return null;
                return history.find(rec => (rec.images || []).some(url => paths.includes(mediaPath(url)))) || null;
            }
            function readImageSpec(raw, request = '') { return window.ChatImageGeneration.readImageSpec(raw, request); }
            function offerChatImageGeneration(bubble, spec, refs, context) {
                const actions = document.createElement('div'); actions.className = 'chat-description-actions';
                const label = document.createElement('span'); label.textContent = '要按这个描述生成图片吗？';
                const yes = document.createElement('button'); yes.type = 'button'; yes.textContent = '生成图片';
                const no = document.createElement('button'); no.type = 'button'; no.textContent = '暂不生成';
                no.onclick = () => actions.remove();
                yes.onclick = async () => {
                    if (chatBusy) return;
                    conversationLoader.cancel();
                    chatBusy = true; yes.disabled = true; no.disabled = true;
                    try {
                        const current = chatParameterContext();
                        if (current.engine !== context.engine || current.model !== context.model) throw new Error('生图模型已切换，请按当前模型重新发送要求');
                        applyChatParameters(spec, bubble, context);
                        showPending(bubble);
                        actions.remove();
                        await drawWithConsole(spec, refs);
                    } catch (error) {
                        label.textContent = error.message || '生成失败'; yes.disabled = false; no.disabled = false;
                    } finally { chatBusy = false; }
                };
                actions.append(label, yes, no); bubble.appendChild(actions);
            }
            function imageKey(imgOrSrc) {
                const src = typeof imgOrSrc === 'string'
                    ? imgOrSrc
                    : (imgOrSrc.getAttribute('data-original-src') || imgOrSrc.currentSrc || imgOrSrc.src || '');
                return mediaPath(src) || src;
            }
            function markExistingImages() {
                document.getElementById('masonry')?.querySelectorAll('img').forEach(img => {
                    const key = imageKey(img);
                    if (key && !key.startsWith('data:')) seen.add(key);
                });
            }
            function mirrorChatProgress() {
                if (typeof CardProgress === 'undefined' || CardProgress.__chatMirror) return;
                const orig = CardProgress.update;
                CardProgress.update = function (card, status) {
                    orig(card, status);
                    (window.__chatGenerationTask?.progressCards || window.__chatPendingCards || []).forEach(function (mirror) {
                        if (mirror && mirror !== card && mirror.isConnected && !mirror.dataset.imageLoading) orig(mirror, status);
                    });
                };
                CardProgress.__chatMirror = true;
            }
            function chatBatchCount() {
                if (currentEngine === 'cloud' && cloudWebsiteSchema()?.source === 'website') {
                    return Number(cloudWebsiteRequestParams().count) || 1;
                }
                const state = window.GenerationControls && GenerationControls.getState && GenerationControls.getState();
                const n = Math.round(Number(state && state.batchCount) || 1);
                return Math.min(4, Math.max(1, n));
            }
            function showPending(host) {
                window.__chatResultTarget = host;
                mirrorChatProgress();
                const count = chatBatchCount();
                const row = document.createElement('div');
                row.className = 'chat-imgs';
                const ratio = chatImageRatio();
                const cards = [];
                for (let i = 0; i < count; i++) {
                    const box = typeof createStudioPlaceholder === 'function' ? createStudioPlaceholder(ratio) : document.createElement('div');
                    box.classList.add('chat-pending', 'chat-gen-media');
                    box.dataset.pending = '1';
                    if (typeof CardProgress !== 'undefined') CardProgress.update(box, { status: 'started' });
                    row.appendChild(box);
                    cards.push(box);
                }
                host.appendChild(row);
                window.__chatPendingCards = cards;
                scrollThread();
            }
            function chatPreviewSrc(src) {
                return window.GalleryCard?.thumbUrl ? GalleryCard.thumbUrl(src, 768) : src;
            }
            function rememberImage(src) { return conversationPersistence.saveImage(src); }
            function chatImageRatio() {
                if (typeof getAnimaSize !== 'function') return '1 / 1';
                const size = getAnimaSize() || {};
                const w = Number(size.width) || 1;
                const h = Number(size.height) || 1;
                return w + ' / ' + h;
            }
            function mountChatImage(parent, src, ratio) {
                const {card, img} = window.ChatMedia.mountImage(parent, {
                    src, ratio, previewSrc: chatPreviewSrc, progress: CardProgress,
                    onView: src => { if (src && typeof window.openLightbox === 'function') window.openLightbox(src); },
                    onReady: slot => {
                        window.__chatPendingCards = (window.__chatPendingCards || []).filter(item => item !== slot && item.isConnected);
                        scrollThread();
                    }
                });
                const record = chatRecordForBubble(parent);
                if (record) parent._genRecord = record;
                ensureChatActions(parent, (record && record.prompt) || '');
                const getImageRecord = function () {
                    const history = [].concat(window.__chatGenRecords || [], (window.GalleryList && GalleryList.allHistory) || []);
                    const exact = history.find(item => (item.images || []).some(url => mediaPath(url) === mediaPath(src)));
                    const fallback = chatRecordForBubble(parent);
                    const matching = fallback && (fallback.images || []).some(url => mediaPath(url) === mediaPath(src));
                    return exact || (matching ? fallback : null) || { images: [src], prompt: chatActionBox(parent)?.querySelector('.chat-prompt-body')?.textContent || '' };
                };
                GalleryCard.mountImageActions(card, getImageRecord, src);
                card.addEventListener('contextmenu', event => {
                    event.preventDefault();
                    event.stopPropagation();
                    const record = Object.assign({}, getImageRecord(), { images:[src] });
                    GalleryContextMenu.show(event.clientX, event.clientY, record, {
                        openFolder:true, usePrompt:true, copyPrompt:true, favorite:true, download:true,
                        viewImage: () => img.click(),
                        editImage: () => { selectChatImage(src, card); promptBox.focus(); },
                        regionEdit: async () => {
                            if (chatBusy) return;
                            try {
                                const selection = await ChatAssistant.chooseRegion(src);
                                if (selection) { selectChatImage(src, card); selectedChatRegion = selection; selectChatImage(src, card); promptBox.focus(); }
                            } catch (error) { UIKit.toast(error.message, { type: 'error' }); }
                        },
                        extractPrompt: () => {
                            if (chatBusy) { UIKit.toast('请等待当前回复完成后再提取图片提示词', { type: 'info' }); return; }
                            sendChat({ text:'请提取这张图片的详细提示词', refs:[{ url:src, name:'待描述图片' }] });
                        }
                    });
                });
                return img;
            }
            function addImage(src, target) {
                const key = imageKey(src);
                if (!key || key.startsWith('data:') || seen.has(key)) return;
                seen.add(key);
                if (!target || !target.isConnected || !thread.contains(target)) return;
                const image = mountChatImage(target, src, chatImageRatio());
                const task = window.__chatGenerationTask;
                // 不再把新生成图锁成引用：后续改图由 sendChat 按文字意图现算，避免显式引用状态常驻
                const saving = rememberImage(src).catch(error => { if (task) task.saveError = error; });
                if (task) (task.saves ||= []).push(saving);
                scrollThread();
            }
            function mountDescriptionActions(bubble, text, refs) {
                if (textAssistant) return;
                bubble.querySelector('.chat-description-actions')?.remove();
                if (!text.trim()) return;
                const actions = document.createElement('div');
                actions.className = 'chat-description-actions';
                const add = (label, action) => {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.textContent = label;
                    button.onclick = action;
                    actions.appendChild(button);
                };
                add('填入输入框', () => {
                    promptBox.value = visibleReply(text).trim();
                    promptBox.dispatchEvent(new Event('input', { bubbles:true }));
                    promptBox.focus();
                });
                add('复制', async () => {
                    try { await navigator.clipboard.writeText(visibleReply(text).trim()); }
                    catch (_) { UIKit.toast('复制失败，请手动选择文字复制', { type: 'error' }); }
                });
                add('用此生图', async () => {
                    if (chatBusy) return;
                    conversationLoader.cancel();
                    chatBusy = true;
                    const target = addAssistant();
                    try {
                        target.textContent = '按图片描述生成';
                        showPending(target);
                        await drawWithConsole({ prompt:visibleReply(text).trim() }, refs);
                    } catch (error) {
                        target.querySelectorAll('[data-pending]').forEach(node => node.remove());
                        target.appendChild(document.createTextNode('生成失败：' + (error.message || String(error))));
                    } finally { chatBusy = false; }
                });
                bubble.appendChild(actions);
            }
            let appBootId = '';
            const pendingWatchers = new Set();
            function chatGenIds() {
                const host = window.__chatResultTarget;
                const row = host && host.closest ? host.closest('.chat-row') : null;
                return { conversation_id: conversationId || '', message_id: (row && row.dataset.msgId) || '' };
            }
            async function markChatPending(messageId) {
                const data = await conversationPersistence.markPending(messageId);
                if (data && data.boot_id) appBootId = data.boot_id;
            }
            function showGenerationNote(bubble, text) {
                bubble.querySelectorAll('[data-pending]').forEach(node => node.remove());
                let note = bubble.querySelector('.chat-gen-fail');
                if (!note) {
                    note = document.createElement('div');
                    note.className = 'chat-gen-fail';
                    bubble.appendChild(note);
                }
                note.textContent = text;
            }
            async function watchChatGeneration(bubble, messageId, cid) {
                if (!messageId || pendingWatchers.has(messageId)) return;
                pendingWatchers.add(messageId);
                try {
                    for (let i = 0; i < 450; i++) {
                        await new Promise(resolve => setTimeout(resolve, 2000));
                        if (!bubble.isConnected || conversationId !== cid) return;
                        const res = await fetch('/api/conversations/' + encodeURIComponent(cid), { headers: chatHeaders() });
                        if (!res.ok) continue;
                        const data = await res.json();
                        if (data.boot_id) appBootId = data.boot_id;
                        const msg = ((data.conversation || {}).messages || []).find(item => item.id === messageId);
                        if (!msg) return;
                        const urls = msg.image_urls || [], videoUrls = msg.video_urls || [];
                        if (urls.length || videoUrls.length) {
                            bubble.querySelectorAll('[data-pending], .chat-video-pending, .chat-gen-fail').forEach(node => node.remove());
                            videoUrls.forEach(src => ChatVideo.mountVideo(bubble, src));
                            urls.forEach(src => {
                                const key = imageKey(src);
                                if (!key || seen.has(key)) return;
                                seen.add(key);
                                mountChatImage(bubble, src);
                            });
                            scrollThread();
                            return;
                        }
                        if (msg.generation_error) { showGenerationNote(bubble, msg.generation_error); return; }
                        const pending = msg.pending_generation;
                        if (pending && data.boot_id && pending.boot_id && pending.boot_id !== data.boot_id) {
                            showGenerationNote(bubble, '生成已中断');
                            fetch('/api/conversations/' + encodeURIComponent(cid) + '/pending', {
                                method: 'POST', headers: chatHeaders(),
                                body: JSON.stringify({ message_id: messageId, clear: true })
                            });
                            return;
                        }
                    }
                    showGenerationNote(bubble, '生成超时，重新打开对话可再查看');
                } finally {
                    pendingWatchers.delete(messageId);
                }
            }
            function addMemberMessage(msg) {
                const bubble = addAssistant(msg.id, msg.created_at);
                bubble.closest('.chat-row').dataset.groupMember = msg.speaker.name || '助手';
                if (msg.reasoning) paintThinking(bubble, msg.reasoning);
                if (msg.inner) paintInner(bubble, msg.inner_tag, msg.inner);
                return bubble;
            }
            function finishMemberMessage(bubble, msg, question, refs) {
                paintAssistant(bubble, msg.content || '');
                window.ChatPartyRun.decorateSpeaker(bubble, msg.speaker);
                if (ChatComposer.isDescription(question)) mountDescriptionActions(bubble, msg.content || '', refs);
                return bubble;
            }
            function renderMemberMessage(msg, question, refs) {
                return finishMemberMessage(addMemberMessage(msg), msg, question, refs);
            }
            async function animateMemberMessage(msg, question, refs) {
                const bubble = addMemberMessage(msg);
                const stream = createChatReplyStream(bubble);
                stream.push(msg.content || '');
                await stream.finish();
                finishMemberMessage(bubble, msg, question, refs);
            }
            function renderSavedMessages(messages, bootId, personaId) {
                thread.innerHTML = '';
                let previousUser = null;
                (messages || []).forEach(msg => {
                    if (msg.role === 'user') {
                        previousUser = msg;
                        const row = addUser(msg.content || '', msg.id, msg.created_at, msg.attachments || []);
                        if (msg.documents && msg.documents.length) window.ChatAttachments?.renderInto(row?.querySelector?.('.chat-user'), msg.documents);
                        return;
                    }
                    if (msg.role !== 'assistant') return;
                    const bubble = msg.speaker
                        ? renderMemberMessage(msg, previousUser?.content, previousUser?.attachments || [])
                        : addAssistant(msg.id, msg.created_at);
                    if (!msg.speaker) {
                        paintAssistant(bubble, msg.content || '');
                        if (!msg.party) decorateSoloSpeaker(bubble, personaId);
                    }
                    if (msg.party && window.ChatPartyRun) window.ChatPartyRun.renderSaved(bubble, msg, renderChatReply, mountChatImage);
                    if (msg.reasoning) paintThinking(bubble, msg.reasoning);
                    if (msg.inner) paintInner(bubble, msg.inner_tag, msg.inner);
                    if (msg.file_edits) window.ChatFileEdits?.attach(bubble.closest('.chat-row'), msg.file_edits);
                    if (!msg.speaker && previousUser && ChatComposer.isDescription(previousUser.content)) mountDescriptionActions(bubble, msg.content || '', previousUser.attachments || []);
                    (msg.image_urls || []).forEach(src => {
                        const key = imageKey(src);
                        if (!key || seen.has(key)) return;
                        seen.add(key);
                        mountChatImage(bubble, src);
                    });
                    (msg.video_urls || []).forEach(src => ChatVideo.mountVideo(bubble, src));
                    if (!(msg.image_urls || []).length && !(msg.video_urls || []).length && msg.generation_error) showGenerationNote(bubble, msg.generation_error);
                    else if (!(msg.image_urls || []).length && !(msg.video_urls || []).length && msg.pending_generation) {
                        const savedBoot = msg.pending_generation.boot_id || '';
                        if (bootId && savedBoot && savedBoot !== bootId) showGenerationNote(bubble, '生成已中断');
                        else {
                            if (msg.pending_generation.kind === 'video') ChatVideo.pending(bubble);
                            else showPending(bubble);
                            watchChatGeneration(bubble, msg.id, conversationId);
                        }
                    }
                });
                if (!thread.querySelector('.chat-row')) paintEmpty();
                else {
                    thread.querySelectorAll('img').forEach(img => {
                        if (!img.complete) img.addEventListener('load', () => {
                            if (thread.scrollHeight - thread.scrollTop - thread.clientHeight < 160) scrollThread();
                        }, { once: true });
                    });
                    scrollThread();
                }
            }
            function escapeChat(text) {
                return String(text || '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
            }
            function startNewChat() {
                if (chatBusy) { UIKit.toast('请先停止当前任务', { type: 'info' }); return; }
                conversationLoader.cancel();
                selectChatImage(null);
                conversationId = '';
                window.chatCurrentConversationId = '';
                window.ChatTodos?.switchTo('');
                window.ChatLongTask?.switchTo({ id: '' });
                window.ChatRunCards?.switchTo('');
                window.ChatAskForm?.reset();
                lastChatError = '';
                localStorage.removeItem(CID_KEY);
                leaveLegacyHistory();
                seen.clear();
                markExistingImages();
                thread.innerHTML = '';
                paintEmpty();
                document.getElementById('chatHistory')?.classList.remove('open');
            }
            window.chatBeforeSoloSelect = id => {
                if (chatBusy) {
                    UIKit.toast('请先停止当前任务', { type: 'info' });
                    return false;
                }
                if (conversationId && (window.ChatPartyRun?.getParty() || id !== window.chatActivePersonaId)) startNewChat();
                return true;
            };
            function decorateSoloSpeaker(bubble, id) {
                const picker = id && assistantPersona;
                window.ChatPartyRun?.decorateSpeaker(bubble, { owner: id },
                    picker ? { find: () => picker.getPersonas().find(item => item.id === id), ready: picker.load() } : null);
            }
            window.PageLifecycle.register({
                canDispose: () => !chatBusy && !String(promptBox?.value || '').trim()
                    && !(window._refImgMgr?.getFiles() || []).length,
                dispose: () => { conversationLoader.cancel(); messageActions.dispose(); }
            });
            const history = window.ChatConversations.create({
                document, fetch: (...args) => fetch(...args),
                includeRoles: true,
                getOwner: chatUserId, getHeaders: chatHeaders,
                getConversationId: () => conversationId,
                onLoad: id => loadConversation(id).catch(error => { UIKit.toast(error.message || '对话读取失败', { type: 'error' }); }),
                onNew: startNewChat, confirm: text => window.StudioConfirm.ask(text),
                onError: msg => UIKit.toast(msg, { type: 'error' }), escapeChat,
                preview: text => splitChatReply(text).reply || visibleReply(text)
            });
            const conversationPersistence = window.ChatConversations.createPersistence({
                fetch: (...args) => fetch(...args), getHeaders: chatHeaders, getOwner: chatUserId,
                getConversationId: () => conversationId,
                onRemember: rememberConversation, onInvalidate: () => invalidateHistory()
            });
            function invalidateHistory() { history.invalidate(); }
            function openHistory(append) { return history.open(append); }
            const conversationLoader = window.ChatConversations.createLoader({
                fetch: (...args) => fetch(...args), getHeaders: chatHeaders,
                getOwner: chatUserId, isBusy: () => chatBusy,
                onLoaded(data, id) {
                    const conv = data.conversation || {};
                    if (data.boot_id) appBootId = data.boot_id;
                    rememberConversation(conv.id || id);
                    window.ChatLongTask?.switchTo(conv);
                    // 会话绑过小队就跟着切过去，避免同会话中途换队被 409 拦
                    if (textAssistant) assistantPersona.setValue(conv.persona_id || '');
                    else window.chatSyncPartyFromConversation?.(conv);
                    seen.clear();
                    const renderStarted = performance.now();
                    renderSavedMessages(conv.messages || [], data.boot_id || '', conv.persona_id || '');
                    markExistingImages();
                    window.ArtLoadLog?.measure('conversation:render', renderStarted, {images: thread.querySelectorAll('img').length});
                    document.getElementById('chatHistory')?.classList.remove('open');
                }
            });
            async function loadConversation(id) {
                if (!id || chatBusy) return;
                const loadStarted = performance.now();
                lastChatError = '';
                selectChatImage(null);
                await conversationLoader.load(id);
                window.ArtLoadLog?.measure('conversation:fetch+render', loadStarted);
            }

            document.addEventListener('click', event => {
                if (!event.composedPath().some(el => el.classList?.contains('chat-history-control'))) document.getElementById('chatHistory')?.classList.remove('open');
            });
            document.getElementById('chatNewBtn')?.addEventListener('click', startNewChat);
            document.getElementById('chatHistoryBtn')?.addEventListener('click', openHistory);
            function restoreLegacyImageChat() {
                if (textAssistant || new URLSearchParams(location.search).get('legacy_chat_history') !== '1') return false;
                let items;
                try {
                    const user = JSON.parse(localStorage.getItem('xy_auth_user') || 'null');
                    const key = 'chat_gen_thread:' + (user?.username || user?.name || 'guest');
                    items = JSON.parse(localStorage.getItem(key) || '[]');
                } catch {
                    return false;
                }
                if (!Array.isArray(items) || !items.length) return false;
                const mediaUrls = values => Array.isArray(values)
                    ? values.filter(url => typeof url === 'string' && /^(\/[^/\\]|https?:\/\/)/i.test(url))
                    : [];
                const messages = [];
                for (const item of items.slice(-40)) {
                    if (item?.role === 'user') {
                        messages.push({role:'user', content:typeof item.text === 'string' ? item.text : '',
                            attachments:mediaUrls(item.refs).map(url => ({url}))});
                    } else if (item?.role === 'assistant') {
                        messages.push({role:'assistant', content:'', image_urls:mediaUrls(item.images),
                            generation_error:item.pending ? '生成已中断' : typeof item.error === 'string' ? item.error : ''});
                    }
                }
                if (!messages.length) return false;
                renderSavedMessages(messages);
                return true;
            }
            async function restoreChat() {
                if (restoreLegacyImageChat()) return;
                const requestedId = new URLSearchParams(location.search).get('conversation_id');
                const id = requestedId || localStorage.getItem(CID_KEY);
                if (!id) { paintEmpty(); return; }
                try {
                    await loadConversation(id);
                    if (!thread.querySelector('.chat-row')) paintEmpty();
                } catch (e) {
                    console.error('[Chat] 恢复对话失败:', e);
                    if (requestedId) UIKit.toast(e.message || '对话读取失败', { type: 'error' });
                    paintEmpty();
                }
            }
            async function drawWithConsole(spec, refs, existingTask) {
                if (textAssistant) throw new Error('文字助手仅发送文字对话');
                if (!promptBox) return;
                const target = existingTask?.host || window.__chatResultTarget;
                const task = existingTask || ChatTasks.create(target);
                task.engine = task.snapshot?.engine || currentEngine;
                if (!task.snapshot) task.snapshot = {
                    engine:task.engine, controls:ChatTasks.clone(GenerationControls.getState()),
                    size:getAnimaSize(), lockedWorkflow:currentWorkflow, unet:selectedUnetModel,
                    negative:document.getElementById('extraNegativePrompt')?.value?.trim() || '',
                    sampling:ChatTasks.clone(chatSampling),
                    region:ChatTasks.clone(task.region || null),
                    loras:ChatTasks.clone(loraState.active)
                };
                if (task.snapshot.region) {
                    const area = task.snapshot.region;
                    const longest = ({ 1: 1024, 2: 2048, 3: 3072, 4: 4096 })[task.snapshot.controls.res] || 1024;
                    const scale = longest / Math.max(area.sourceWidth, area.sourceHeight);
                    task.snapshot.size = { width:Math.max(8,Math.round(area.sourceWidth*scale/8)*8), height:Math.max(8,Math.round(area.sourceHeight*scale/8)*8) };
                }
                if (task.engine === 'local' && task.snapshot.seed == null) {
                    const controls = task.snapshot.controls;
                    task.snapshot.seed = controls.seedMode === 'fixed' && controls.fixedSeed >= 0 ? controls.fixedSeed : Math.floor(Math.random() * 10**15);
                }
                task.chatBind = chatGenIds();
                if (task.chatBind.conversation_id && task.chatBind.message_id) await markChatPending(task.chatBind.message_id);
                if (!target.contains(task.bar)) target.appendChild(task.bar);
                task.spec = spec; task.refs = ChatTasks.clone(refs || []);
                let plan = target.querySelector('.chat-execution-plan');
                if (!plan) { plan = document.createElement('div'); plan.className = 'chat-execution-plan chat-task-bar'; target.appendChild(plan); }
                const appliedLabels = target._chatParamLabels || [];
                target._chatParamLabels = null;
                plan.textContent = (task.snapshot.region ? '局部编辑 · 框外保留原图' : task.refs.length ? '参考图编辑' : '文生图') + ' · ' + task.snapshot.controls.batchCount + ' 张 · ' + task.snapshot.size.width + ' × ' + task.snapshot.size.height + (appliedLabels.length ? ' · 已应用：' + appliedLabels.join(' · ') : '');
                task.rerun = async () => {
                    if (chatBusy) return;
                    conversationLoader.cancel();
                    chatBusy = true;
                    target.querySelectorAll('[data-pending], .chat-task-bar, .chat-gen-fail').forEach(node => node.remove());
                    const next = ChatTasks.create(target); next.snapshot = ChatTasks.clone(task.snapshot); next.answerAgain = task.answerAgain;
                    showPending(target);
                    try { await drawWithConsole(spec, task.refs, next); }
                    finally { chatBusy = false; }
                };
                window.__chatRenderPrompt = spec.prompt || '';
                window.__chatRenderRefs = task.refs;
                window.__chatGenerationTask = task;
                window.__chatResultTarget = target;
                armed = true; markExistingImages();
                try {
                    task.setStage('正在准备'); task.check();
                    // 普通 API 每次提交一张；网站模型保留自身 count 参数，避免重复批量。
                    await window.ChatImageGeneration.run(task, {
                        website: task.engine === 'cloud' && cloudWebsiteSchema()?.source === 'website',
                        beforeRound(rounds) {
                            task.progressCards = rounds > 1 ? (window.__chatPendingCards || []).filter(card => card.isConnected && !card.dataset.imageLoading).slice(0, 1) : null;
                            window.__chatRenderPrompt = spec.prompt || '';
                            window.__chatRenderRefs = task.refs;
                        },
                        async render() {
                            if (task.engine === 'cloud') await handleRenderCloud(spec.prompt);
                            else if (typeof handleRender === 'function') await handleRender();
                        }
                    });
                    lastChatError = ''; task.finish();
                } catch (error) { if (!task.cancelled) lastChatError = error.message; task.finish(error); }
                finally {
                    target.querySelectorAll('[data-pending]').forEach(node => node.remove());
                    if (window.__chatGenerationTask === task) window.__chatGenerationTask = null;
                }
            }
            async function chatReferencePayload() {
                if (!selectedChatImage && referenceRevision === sentReferenceRevision) return [];
                const refs = selectedChatImage ? [{ url:selectedChatImage, name:'选中的图片' }] : (typeof cloudCollectRefs === 'function' ? await cloudCollectRefs() : []);
                const shrunk = [];
                for (const ref of refs) {
                    shrunk.push({ url: ref.url, name: ref.name || '' });
                }
                return shrunk.filter(item => item.url);
            }
            function shrinkChatImage(url) {
                if (!url || !String(url).startsWith('data:image')) return Promise.resolve(url || '');
                return new Promise(resolve => {
                    const img = new Image();
                    img.onload = () => {
                        const max = 1024;
                        let w = img.naturalWidth || img.width;
                        let h = img.naturalHeight || img.height;
                        if (!w || !h || (w <= max && h <= max)) { resolve(url); return; }
                        const scale = max / Math.max(w, h);
                        w = Math.max(1, Math.round(w * scale));
                        h = Math.max(1, Math.round(h * scale));
                        const canvas = document.createElement('canvas');
                        canvas.width = w;
                        canvas.height = h;
                        canvas.getContext('2d').drawImage(img, 0, 0, w, h);
                        resolve(canvas.toDataURL('image/jpeg', 0.85));
                    };
                    img.onerror = () => resolve(url);
                    img.src = url;
                });
            }
            // 发送/出图后把输入栏恢复成空白：文字 + 参考图胶囊一起清，并把光标留在输入框
            function resetChatInput() {
                if (promptBox) {
                    promptBox.value = '';
                    promptBox.dispatchEvent(new Event('input', { bubbles: true }));
                }
                try {
                    const mgr = window._refImgMgr;
                    if (mgr && typeof mgr.clear === 'function') mgr.clear();
                } catch (_) {}
                try { window.ChatAttachments?.clear(); } catch (_) {}
                if (typeof updatePromptTags === 'function') updatePromptTags();
                if (promptBox) promptBox.focus();
            }
            async function sendChat(override) {
                if (chatBusy) return;
                const preset = !!(override && typeof override === 'object' && !override.target);
                const input = preset ? String(override.text || '').trim() : ((promptBox && promptBox.value) || '').trim();
                const modeCommand = /^\/(ask|plan|execute|verify)(?:\s+|$)/.exec(input);
                const typed = modeCommand ? input.slice(modeCommand[0].length).trim() : input;
                const assistantMode = textAssistant ? document.getElementById('assistantToolMode')?.value || 'ask' : 'execute';
                const toolMode = modeCommand?.[1] || override?.toolMode || assistantMode;
                const readOnlyTurn = textAssistant || toolMode !== 'execute';
                if (modeCommand && !typed) return;
                let refs = [];
                if (preset) {
                    for (const ref of (override.refs || [])) {
                        if (!ref || !ref.url) continue;
                        refs.push({ url: ref.url, name: ref.name || '' });
                    }
                    refs = refs.filter(item => item.url);
                } else {
                    refs = await chatReferencePayload();
                }
                if (!preset && selectedChatImage && ChatTasks.isEdit(typed)) refs = [{ url:selectedChatImage, name:'选中的图片' }];
                const spokenRef = !preset && !refs.length ? pickSpokenChatImage(typed) : null;
                if (spokenRef) refs = [spokenRef];
                else if (!preset && referenceRevision === sentReferenceRevision) {
                    const previousRefs = Array.from(thread.querySelectorAll('.chat-row.user')).at(-1)?._chatRefs || [];
                    refs = ChatTasks.numberedReferences(typed, previousRefs) || refs;
                }
                if (!refs.length && ChatTasks.isEdit(typed)) {
                    if (selectedChatImage) refs = [{ url:selectedChatImage, name:'选中的图片' }];
                    else {
                        const previousRefs = Array.from(thread.querySelectorAll('.chat-row.user')).at(-1)?._chatRefs || [];
                        const numbered = /图\s*(?:\d+|[一二三四五六七八九十])/.test(typed);
                        const lastReply = Array.from(thread.querySelectorAll('.chat-asst')).at(-1);
                        const images = numbered && previousRefs.length ? [] : (lastReply?.querySelectorAll('.chat-image-content') || []);
                        const latest = images[images.length - 1];
                        if (latest) refs = [{ url:latest.dataset.originalSrc || latest.src, name:'上一轮生成图' }];
                        else refs = previousRefs;
                    }
                }
                refs = window.ChatPresetGuide?.annotate(refs, selectedChatImage ? [] : (window._refImgMgr?.getFiles() || [])) || refs;
                const videoRequested = !readOnlyTurn && !ChatComposer.isDescription(typed) && ChatVideo.wants(typed);
                if (videoRequested && !refs.length && ChatVideo.needsReference(typed)) {
                    const latest = Array.from(thread.querySelectorAll('.chat-image-content')).at(-1);
                    if (latest) refs = [{ url:latest.dataset.originalSrc || latest.src, name:'上一张生成图' }];
                }
                // 文档附件在 resetChatInput 里会被清空，先取快照（preset / 重发不带文档）
                const sentDocs = (!preset && window.ChatAttachments) ? window.ChatAttachments.collect() : [];
                const missingInput = !readOnlyTurn && !sentDocs.length && window.ChatPresetGuide?.missing(selectedChatPreset(), typed, refs);
                if (missingInput) { window.ChatPresetGuide.showMissing(thread, missingInput); return; }
                refs = refs.map((ref, index) => ({ ...ref, name:'图 ' + (index + 1) + ' · ' + (ref.name || '参考图') }));
                if (!typed && !refs.length && !sentDocs.length) return;
                if (chatBusy) {
                    // 小队跑到一半再发一句＝插话：直接送进正在执行的那一步，不另起一轮
                    if (!preset && !readOnlyTurn && window.ChatPartyRun && window.ChatPartyRun.busy()) {
                        const sent = await window.ChatPartyRun.interject(typed);
                        if (sent !== false) resetChatInput();
                    }
                    return;
                }
                const text = modeCommand ? input : (typed || (refs.length ? '已添加图片，请先询问我想描述、反推还是编辑这张图片，不要自动生图。' : '我上传了一些文件，请先读一遍再问我要做什么。'));
                // 绑了小队就走队长派工：队员各自带技能执行，成品图回到对话里
                if (!preset && !readOnlyTurn && window.ChatPartyRun && window.ChatPartyRun.getParty()) {
                    const target = readChatTarget();
                    conversationLoader.cancel();
                    chatBusy = true;
                    const partySendBtn = document.getElementById('mainGenBtn');
                    if (partySendBtn) partySendBtn.disabled = true;
                    resetChatInput();
                    sentReferenceRevision = referenceRevision;
                    window.ChatPartyRun.send({
                        text: text,
                        refs: refs,
                        provider: target.provider || 'comfly',
                        model: target.provider === 'modelscope' ? '' : target.model,
                        imageModel: '',
                        size: '1024x1024',
                        quality: 'medium',
                        conversationId: () => conversationId,
                        owner: chatUserId(),
                        headers: chatHeaders,
                        onConversation: id => rememberConversation(id),
                        addUser: addUser,
                        addAssistant: addAssistant,
                        animateMember: animateMemberMessage,
                        renderArtifact: mountChatImage,
                        syncUser(row, message) {
                            row.dataset.msgId = message.id;
                            stampChatTime(row.querySelector('.chat-bubble-wrap'), message.created_at);
                            invalidateHistory();
                        },
                        scroll: scrollThread,
                        memberName: id => {
                            const rows = (window.__chatPartyPicker && window.__chatPartyPicker.state.personae) || [];
                            const row = rows.find(item => (item.id || item.name) === id);
                            return row ? (row.name || row.displayName || id) : id;
                        },
                        onDone: () => { invalidateHistory(); },
                        release: () => {
                            chatBusy = false;
                            if (partySendBtn) partySendBtn.disabled = false;
                        }
                    });
                    return;
                }
                if (!preset && typeof window.closePromptPicker === 'function') {
                    window.__promptPickerSkipApply = true;
                    try { window.closePromptPicker(); } finally { window.__promptPickerSkipApply = false; }
                }
                const descriptionOnly = ChatComposer.isDescription(typed);
                conversationLoader.cancel();
                chatBusy = true;
                const sendBtn = document.getElementById('mainGenBtn');
                if (sendBtn) sendBtn.disabled = true;
                if (!preset) {
                    resetChatInput();
                    // 清参考图会触发 revision 自增，这里重新对齐，避免下一条消息误判为「新增参考图」
                    sentReferenceRevision = referenceRevision;
                }
                const userRow = addUser(text, null, null, refs);
                if (sentDocs.length) window.ChatAttachments?.renderInto(userRow.querySelector('.chat-user'), sentDocs);
                refreshPresetGuide();
                const bubble = addAssistant();
                const soloPersonaId = (textAssistant ? assistantPersona.getValue() : window.chatActivePersonaId) || '';
                decorateSoloSpeaker(bubble, soloPersonaId);
                const responseTask = ChatTasks.create(bubble);
                const replyStream = createChatReplyStream(bubble);
                responseTask.controller.signal.addEventListener('abort', replyStream.stop, { once:true });
                // 等待反馈：状态条显示动态省略点 + 实时秒数；2 分钟没有任何 SSE 进展就自动停止，避免无限空等。
                const waitTimer = document.createElement('span');
                waitTimer.className = 'chat-task-timer';
                responseTask.bar.appendChild(waitTimer);
                const waitMonitor = window.ChatSession.createWaitMonitor({
                    controller: responseTask.controller,
                    onWait(sec) {
                        waitTimer.textContent = sec == null || sec < 2 ? '' : '已等待 ' + sec + 's' + (sec >= 15 ? ' · 响应较慢，仍在等待模型' : '');
                    }
                });
                const requestedRegion = !preset ? ChatTasks.clone(selectedChatRegion) : override.region || null;
                if (!preset) selectChatImage(null);  // 单轮引用，用完即弃，不留下需要手动取消的状态
                responseTask.rerun = responseTask.answerAgain = () => sendChat({ text, refs, region:requestedRegion, toolMode });
                let handedToImage = false;
                let full = '';
                let thinking = '';
                let innerVoice = '';
                let innerTag = '';
                try {
                    if (!readOnlyTurn && currentEngine === 'local' && !videoRequested) await ensureWorkflowCached();
                    if (videoRequested) { ChatVideo.setMode('video'); await ChatVideo.load(); }
                    const videoContext = ChatVideo.context();
                    if (videoRequested && ChatVideo.needsReference(typed) && !refs.length) throw new Error('请先添加参考图，或先生成一张图片，再让它动起来');
                    if (!readOnlyTurn) await loadChatPresetState(true);
                    const parameterContext = chatParameterContext();
                    const regionSelection = requestedRegion && refs.some(ref => ref.url === requestedRegion.source) ? ChatTasks.clone(requestedRegion) : null;
                    const systemPrompt = readOnlyTurn
                        ? '根据请求给出文字结果。读取参考图时只分析图像内容。' + ChatTasks.referenceGuide(refs)
                        : chatSystemPrompt(refs.length > 0) + ChatParameters.guide(parameterContext) + ChatAssistant.guide(parameterContext, refs, regionSelection, lastChatError) + ChatTasks.referenceGuide(refs) + (descriptionOnly ? '\n\n' + ChatComposer.descriptionGuide() : (refs.length ? '\n仅上传图片且未说明用途时，询问用户用途，不自动生图。' : '')) + ChatVideo.guide(videoRequested);
                    // 上下文环要算上系统提示：它不进会话记录，但也占窗口
                    window.chatContextSystemChars = systemPrompt.length;
                    // 对话模型不可用（无可用渠道/未配置 Key）时不再报错，交给下面的 catch 走「直接出图」降级
                    const blocked = typed ? chatUnavailableReason() : '';
                    if (blocked) throw chatUnavailableError(blocked);
                    const target = readChatTarget();
                    const res = await window.ChatSession.request({
                        fetch, signal: responseTask.controller.signal, headers: chatHeaders(),
                        unavailableError: chatUnavailableError,
                        payload: {
                            conversation_id: conversationId,
                            message: text,
                            mode: 'chat',
                            ...(modeCommand || textAssistant ? {tool_mode: toolMode} : {}),
                            persona_id: soloPersonaId,
                            reference_images: await Promise.all(refs.map(async ref => ({ ...ref, url:await shrinkChatImage(ref.url) }))),
                            ...(sentDocs.length ? { documents: sentDocs } : {}),
                            provider: target.provider || 'comfly',
                            model: target.provider === 'modelscope' ? '' : target.model,
                            ms_model: target.provider === 'modelscope' ? target.model : '',
                            system_prompt: systemPrompt,
                            image_protocol: systemPrompt,
                            ...(window.DeskControl?.armed() && !soloPersonaId ? {desktop: true} : {})
                        }
                    });
                    window.ChatRunCards?.begin();
                    for await (const event of window.ChatSession.readEvents(res, responseTask.controller.signal)) {
                            waitMonitor.activity();
                            if (event.type === 'meta' && event.conversation) {
                                if (textAssistant) assistantPersona.setValue(event.conversation.persona_id || '');
                                decorateSoloSpeaker(bubble, event.conversation.persona_id || soloPersonaId);
                                invalidateHistory();
                                rememberConversation(event.conversation.id || conversationId);
                                const savedUser = [...(event.conversation.messages || [])].reverse().find(item => item.role === 'user');
                                if (savedUser && savedUser.id) userRow.dataset.msgId = savedUser.id;
                                if (savedUser && savedUser.created_at) stampChatTime(userRow.querySelector('.chat-bubble-wrap'), savedUser.created_at);
                            }
                            if (event.type === 'reasoning' && event.delta) {
                                thinking += event.delta;
                                paintThinking(bubble, thinking);
                                scrollThread();
                            }
                            if (event.type === 'inner' && event.delta) {
                                innerVoice += event.delta;
                                if (event.tag) innerTag = event.tag;
                                paintInner(bubble, innerTag, innerVoice);
                                scrollThread();
                            }
                            if (event.type === 'delta') {
                                full += event.delta || '';
                                replyStream.push(full);
                            }
                            if (event.type === 'progress' && event.message) {
                                responseTask.setStage(event.message);
                                window.ChatRunCards?.progress(event.message);
                            }
                            if (event.type === 'tool' && event.name) {
                                const state = event.status === 'running' ? '调用工具 ' : event.status === 'failed' ? '工具不可用 ' : '完成 ';
                                responseTask.setStage(state + event.name);
                                window.ChatRunCards?.tool(event);
                            }
                            if (event.type === 'todo' && Array.isArray(event.items)) {
                                window.ChatTodos?.apply(event.items);
                            }
                            if (event.type === 'long_task') {
                                window.ChatLongTask?.apply(event);
                            }
                            if (event.type === 'ask_form' && event.form) {
                                window.ChatAskForm?.open(event.form);
                            }
                            if (event.type === 'browse') {
                                window.ChatBrowseCard?.paint(bubble.closest('.chat-row'), event);
                                scrollThread();
                            }
                            if (event.type === 'file_edits') {
                                window.ChatFileEdits?.attach(bubble.closest('.chat-row'), event);
                                scrollThread();
                            }
                            if (event.type === 'error') throw chatUnavailableError(event.detail || '对话失败');
                            if (event.type === 'done' && event.conversation) {
                                invalidateHistory();
                                rememberConversation(event.conversation.id || conversationId);
                                const last = (event.conversation.messages || []).slice(-1)[0];
                                if (last && last.content) full = last.content;
                                if (last && last.reasoning) thinking = last.reasoning;
                                if (last && last.inner) { innerVoice = last.inner; innerTag = last.inner_tag || innerTag; }
                                if (last && last.id) bubble.closest('.chat-row').dataset.msgId = last.id;
                                if (last && last.created_at) stampChatTime(bubble.parentElement, last.created_at);
                            }
                    }
                    // SSE 结束（后面可能进入生图阶段），撤掉等待监控，避免误中断出图任务。
                    waitMonitor.stop();
                    document.dispatchEvent(new CustomEvent('xy:chat-done'));
                    responseTask.check();
                    if (thinking) paintThinking(bubble, thinking);
                    if (innerVoice) paintInner(bubble, innerTag, innerVoice);
                    replyStream.push(full || '好的。');
                    await replyStream.finish();
                    responseTask.check();
                    if (readOnlyTurn) return;
                    if (descriptionOnly) mountDescriptionActions(bubble, full, userRow._chatRefs || []);
                    const videoSpec = !descriptionOnly && videoRequested ? ChatVideo.readSpec(full, videoRequested, chatControlSuffix(full)) : null;
                    if (videoRequested && !videoSpec) throw new Error('对话模型未返回有效的视频生成指令，请点重新回答重试');
                    const spec = descriptionOnly ? null : videoRequested ? null : readImageSpec(full, typed);
                    const settingsOnly = !descriptionOnly && String(full).match(/PARAMS\s*(\{[\s\S]*\})\s*$/i);
                    if (videoSpec) {
                        window.__chatResultTarget = bubble;
                        const binding = chatGenIds();
                        responseTask.engine = 'cloud';
                        responseTask.videoBody = ChatVideo.validate(videoSpec, videoContext);
                        handedToImage = true;
                        responseTask.snapshot = { engine:'video' };
                        responseTask.rerun = async () => {
                            if (chatBusy) return;
                            conversationLoader.cancel();
                            chatBusy = true;
                            const next = ChatTasks.create(bubble); next.engine = 'cloud'; next.videoBody = responseTask.videoBody; next.snapshot = responseTask.snapshot; next.rerun = responseTask.rerun; next.answerAgain = responseTask.answerAgain;
                            try { await ChatVideo.generate(bubble, videoSpec, refs, next, binding, scrollThread); }
                            catch (error) { next.finish(error); }
                            finally { chatBusy = false; }
                        };
                        await ChatVideo.generate(bubble, videoSpec, refs, responseTask, binding, scrollThread);
                    }
                    else if (spec) {
                        const caps = ChatAssistant.capabilities(parameterContext.engine, parameterContext.model, parameterContext.protocol);
                        if (refs.length && caps.edit === false) throw new Error('当前模型不支持参考图编辑，请选择 Qwen 2.1、MOSS、FLUX.3 Klein 或 Krea2');
                        if (Number.isInteger(caps.maxReferences) && refs.length > caps.maxReferences) throw new Error('当前模型最多支持 ' + caps.maxReferences + ' 张参考图');
                        if (spec.region || regionSelection) {
                            const area = regionSelection || ChatAssistant.region(spec.region);
                            const source = regionSelection?.source || refs[area.image - 1]?.url;
                            if (!source) throw new Error('区域修改需要对应的参考图，请先添加或选择图片');
                            responseTask.setStage('等待确认修改区域');
                            responseTask.region = regionSelection || await ChatAssistant.chooseRegion(source, area, responseTask.controller.signal);
                            responseTask.check();
                            if (!responseTask.region) throw new Error('已取消区域修改，未提交生图');
                            const confirmed = responseTask.region;
                            spec.prompt += '\n以图 ' + confirmed.image + ' 为底图；仅编辑以下矩形范围：左侧 ' + (confirmed.x*100).toFixed(1) + '%、顶部 ' + (confirmed.y*100).toFixed(1) + '%、宽度 ' + (confirmed.width*100).toFixed(1) + '%、高度 ' + (confirmed.height*100).toFixed(1) + '%。保持参考图整体构图、镜头、画幅和位置完全一致，其他内容不变，不要裁剪、放大或画出区域边框。';
                        }
                        if (currentEngine !== parameterContext.engine || (currentEngine === 'local' ? currentWorkflow : _cloudModel) !== parameterContext.model) throw new Error('模型已切换，请按当前模型重新发送要求');
                        applyChatParameters(spec, bubble, parameterContext);
                    }
                    else if (settingsOnly && !videoRequested) {
                        try {
                            applyChatParameters(JSON.parse(settingsOnly[1]), bubble, parameterContext);
                        } catch (e) {
                            throw new Error('对话返回的 PARAMS 参数块不是合法 JSON（多为模型输出被截断），请重新发送');
                        }
                    }
                    const preferenceOnly = !descriptionOnly && !spec && !settingsOnly && String(full).match(/PREFS\s*(\{[\s\S]*\})\s*$/i);
                    if (preferenceOnly) {
                        if (!ChatAssistant.isPreferenceRequest(typed)) throw new Error('请明确说“记住偏好”或“清除偏好”后再保存');
                        const preference = JSON.parse(preferenceOnly[1]);
                        ChatAssistant.savePreferences(preference.text);
                        const status = document.createElement('div'); status.className = 'chat-task-bar';
                        status.textContent = preference.text.trim() ? '创作偏好已保存，可在高级参数中查看或清除' : '创作偏好已清除';
                        bubble.appendChild(status);
                    }
                    if (spec) {
                        const before = thread.querySelectorAll('.chat-imgs img').length;
                        showPending(bubble);
                        handedToImage = true;
                        await drawWithConsole(spec, userRow._chatRefs || [], responseTask);
                        clearSparePending(before);
                    } else if (!videoRequested && !descriptionOnly && !settingsOnly && !preferenceOnly && !/(?:不要|别|不需要|无需|不用|只.{0,4}(?:文本|文字|提示词)|解释|代码|示例|JSON|markdown)|\b(?:don't|do not)\b/i.test(typed)) {
                        const candidate = readImageSpec(full, '生图');
                        if (candidate) offerChatImageGeneration(bubble, candidate, userRow._chatRefs || [], parameterContext);
                    }
                } catch (err) {
                    // 降级生图前结束对话监控，不能让旧 watchdog 中断后续生成。
                    waitMonitor.stop();
                    replyStream.stop();
                    const failure = waitMonitor.timedOut
                        ? new Error('超过 2 分钟没有收到模型响应，已自动停止等待，可点「重新回答」重试')
                        : err;
                    if (videoRequested) responseTask.finish(failure);
                    // 对话模型压根用不了：不弹错误，改成和「右键直接出图」一样，把提示词直接交给生图模型
                    if (!readOnlyTurn && failure && failure.chatUnavailable && !videoRequested && !waitMonitor.timedOut && !responseTask.cancelled && typed) {
                        handedToImage = true;
                        try {
                            await fallBackToDirectImage(typed, refs, bubble, responseTask, failure.message);
                        } catch (fallbackError) {
                            responseTask.error = fallbackError;
                            lastChatError = fallbackError.message;
                            paintAssistant(bubble, fallbackError.message || '生成失败');
                        }
                    } else {
                        responseTask.error = failure;
                        if (!responseTask.cancelled) lastChatError = failure.message;
                        if (!responseTask.cancelled) paintAssistant(bubble, failure.message || '对话失败');
                    }
                } finally {
                    window.ChatRunCards?.settle();
                    window.ChatAskForm?.expire();
                    replyStream.stop();
                    responseTask.controller.signal.removeEventListener('abort', replyStream.stop);
                    waitMonitor.stop();
                    if (!handedToImage) responseTask.finish(responseTask.error);
                    chatBusy = false;
                    if (sendBtn) sendBtn.disabled = false;
                }
            }
            // 对话模型不可用的统一降级：不弹错误，改成「右键直接出图」那条路径，把提示词原样交给生图模型
            function chatUnavailableError(message) {
                const err = new Error(message || '对话模型不可用');
                err.chatUnavailable = true;
                return err;
            }
            // 左键发送前先判断当前对话目标能不能用；没有检测结果/已强制显示一律放行（绝不误杀）
            function chatUnavailableReason() {
                const av = window.ModelAvailability;
                if (!av || typeof av.isProviderAvailable !== 'function' || !av.ready || !av.ready()) return '';
                const target = readChatTarget();
                const provider = target.provider || 'comfly';
                const model = target.model || '';
                const keyOf = av.keys || {};
                if (!av.isProviderAvailable(provider)) {
                    return av.reason(keyOf.provider ? keyOf.provider(provider) : 'provider:' + provider) || '对话渠道不可用';
                }
                if (model && !av.isModelAvailable('chat', provider, model)) {
                    return av.reason(keyOf.model ? keyOf.model('chat', provider, model) : 'chat:' + provider + '/' + model) || '对话模型不可用';
                }
                // 整张对话模型列表都被筛空 = 一个能用的对话渠道都没有
                if (!chatProviders.length) return '当前没有可用的对话模型';
                return '';
            }
            // 后端给的原因是给开发者看的（含「请在 API/.env 中填写」这类指引），展示前收拾成人话
            function friendlyChatReason(raw) {
                let text = String(raw || '').trim();
                text = text.replace(/[,，;；]?\s*请在?\s*API\s*[\/\\]?\s*\.?env[^。]*。?\s*$/i, '');
                text = text.replace(/\s+/g, ' ').replace(/[,，:：]$/, '');
                if (text.length > 40) text = text.slice(0, 40) + '…';
                return text || '未配置可用渠道';
            }
            async function fallBackToDirectImage(text, refs, bubble, existingTask, reason) {
                const why = friendlyChatReason(reason);
                // 原因本身已经点明「对话模型」时不再套一层括号，避免读成「对话模型不可用（对话模型不可用）」
                const note = (/对话模型|对话渠道/.test(why) ? why : '对话模型不可用（' + why + '）') + '，已跳过对话，直接用当前生图模型生成';
                paintAssistant(bubble, note);
                if (existingTask) {
                    existingTask.error = null;
                    if (typeof existingTask.setStage === 'function') existingTask.setStage('对话模型不可用，改为直接出图');
                }
                const before = thread.querySelectorAll('.chat-imgs img').length;
                showPending(bubble);
                try {
                    await drawWithConsole({ prompt: text }, refs || [], existingTask);
                } finally {
                    clearSparePending(before);
                }
            }
            const genBtn = document.getElementById('mainGenBtn');
            const genLabel = document.getElementById('btnText');
            if (genLabel) genLabel.textContent = '发送';
            async function drawChatDirect() {
                const text = ((promptBox && promptBox.value) || '').trim();
                if (!text || chatBusy) return;
                conversationLoader.cancel();
                chatBusy = true;
                if (genBtn) genBtn.disabled = true;
                const bubble = addAssistant();
                bubble.textContent = '按当前设置直接出图';
                const before = thread.querySelectorAll('.chat-imgs img').length;
                showPending(bubble);
                armed = true;
                markExistingImages();
                try {
                    const refs = await chatReferencePayload(); sentReferenceRevision = referenceRevision;
                    await drawWithConsole({ prompt:text }, refs);
                }
                finally {
                    // 出图流程要读输入框内容，所以等结束后再清；若期间用户已重新输入则不覆盖
                    if (((promptBox && promptBox.value) || '').trim() === text) resetChatInput();
                    sentReferenceRevision = referenceRevision;
                    chatBusy = false; if (genBtn) genBtn.disabled = false;
                }
                clearSparePending(before);
            }
            if (genBtn) {
                genBtn.title = textAssistant ? '发送文字对话' : '左键发送，右键按当前提示词直接出图（对话模型不可用时左键会自动改为直接出图）';
                genBtn.addEventListener('click', (e) => {
                    e.preventDefault();
                    e.stopImmediatePropagation();
                    sendChat();
                }, true);
                genBtn.addEventListener('contextmenu', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    if (!textAssistant) drawChatDirect();
                });
            }
            if (promptBox) {
                promptBox.addEventListener('keydown', (e) => {
                    if (e.isComposing || e.keyCode === 229) return;
                    if (e.key !== 'Enter') return;
                    if (e.shiftKey) {
                        e.stopPropagation();
                        return;
                    }
                    e.preventDefault();
                    e.stopPropagation();
                    sendChat();
                }, true);
            }
            // 只接收真实生成结果；画廊的历史加载、筛选和重绘不属于新生成。
            window.addEventListener('studio-gen-complete', (event) => {
                const { record, target } = event.detail || {};
                if (!armed || !target || !target.isConnected || !thread.contains(target)) return;
                (record && record.images || []).forEach(src => addImage(src, target));
            });
            function clearSparePending(beforeCount) {
                if (thread.querySelectorAll('.chat-imgs img').length <= beforeCount) return;
                thread.querySelectorAll('[data-pending]:not([data-image-loading])').forEach(node => node.remove());
                window.__chatPendingCards = (window.__chatPendingCards || []).filter(card => card.isConnected);
            }
            window.addEventListener('studio-gen-failed', (event) => {
                const message = (event.detail && event.detail.message) || '生成失败';
                const hosts = new Set();
                thread.querySelectorAll('[data-pending]').forEach(pending => {
                    const host = pending.closest('.chat-asst');
                    if (host) hosts.add(host);
                    const row = pending.parentElement;
                    pending.remove();
                    if (row && row.classList.contains('chat-imgs') && !row.querySelector('img, [data-pending]')) row.remove();
                });
                window.__chatPendingCards = [];
                hosts.forEach(host => {
                    if (host.querySelector('img')) return;
                    let note = host.querySelector('.chat-gen-fail');
                    if (!note) {
                        note = document.createElement('div');
                        note.className = 'chat-gen-fail';
                        host.appendChild(note);
                    }
                    note.textContent = message;
                });
            });
            // 等待 defer 加载的画廊组件就绪，避免历史图片恢复中途报错。
            if (document.readyState === 'loading') {
                document.addEventListener('DOMContentLoaded', restoreChat, { once: true });
            } else {
                restoreChat();
            }
        }
    
