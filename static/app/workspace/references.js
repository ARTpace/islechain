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

