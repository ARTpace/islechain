// Shared by gallery and canvas; the backend owns model selection and task caching.
(function (global) {
    const requiresTarget = model => ['SAM3', 'segment-anything-ultra-v2', 'segment-anything-ultra-v3',
        'auto-sdmatte', 'transparent-material-sdmatte'].includes(model);
    async function cutoutRequest(url, options) {
        const response = await fetch(url, { ...options, signal: AbortSignal.timeout(90000) });
        const data = await response.json();
        if (response.status === 404 && url === '/api/image-cutout/models') throw new Error('模型列表接口未生效，请重启工具后端');
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '抠图请求失败');
        return data;
    }

    async function runCutout(imageUrl, prompt, options = {}) {
        try {
            return await runServerCutout(imageUrl, prompt, options);
        } catch (error) {
            if (options.local === false || !backendDown(error)) throw error;
            return browserFallback(imageUrl, options, error);
        }
    }

    function backendDown(error) {
        const text = String(error?.message || error || '');
        return /抠图后端都不可用|请先启动并配置 ComfyUI|ComfyUI|未配置|Failed to fetch|NetworkError|状态码 50[234]|502|503/.test(text);
    }

    function ensureLocalEngine() {
        if (global.CutoutLocal) return Promise.resolve(global.CutoutLocal);
        if (!global.__cutoutLocalLoader) {
            global.__cutoutLocalLoader = new Promise(resolve => {
                const script = document.createElement('script');
                script.src = '/static/js/cutout-local.js';
                script.onload = () => resolve(global.CutoutLocal || null);
                script.onerror = () => resolve(null);
                document.head.appendChild(script);
            });
        }
        return global.__cutoutLocalLoader;
    }

    // ComfyUI / ONNX / cloud all failed: cut out locally in the browser, then persist the PNG.
    async function browserFallback(imageUrl, options, error) {
        const engine = await ensureLocalEngine();
        if (!engine) throw error;
        options.onProgress?.({ label: '服务端抠图不可用，改用浏览器本地抠图（首次需下载模型）…', stage: 'submitting' });
        const source = await fetch(imageUrl);
        if (!source.ok) throw error;
        const png = await engine.remove(await source.blob(), percent => options.onProgress?.({ label: `浏览器端抠图：${percent}`, stage: 'running' }));
        options.onProgress?.({ label: '正在保存抠图结果…', stage: 'processing' });
        const form = new FormData();
        form.append('file', png, 'cutout.png');
        form.append('model', '浏览器端抠图（ISNet / WASM）');
        const saved = await cutoutRequest('/api/image-cutout/save', { method: 'POST', body: form });
        return { ...saved, fallback: true, note: `服务端抠图不可用（${String(error?.message || error)}），已在浏览器本地完成` };
    }

    async function runServerCutout(imageUrl, prompt, options = {}) {
        if(typeof WebSocket === 'undefined') return pollCutout(imageUrl, prompt, options);
        const clientId = global.crypto?.randomUUID?.() || `cutout-${Date.now()}-${Math.random().toString(36).slice(2)}`;
        let socket, taskId, numerical = false;
        try {
            // Reuse the existing proxy; percentages come only from this task's ComfyUI events.
            await new Promise(resolve => {
                const timer = setTimeout(resolve, 3000);
                try {
                    socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/api/comfyui/ws?client_id=${clientId}`);
                    socket.onerror = () => { clearTimeout(timer); resolve(); };
                    socket.onmessage = event => {
                        if(typeof event.data !== 'string') return;
                        let message;
                        try { message = JSON.parse(event.data); } catch { return; }
                        clearTimeout(timer); resolve();
                        const data = message.data || {};
                        if(!taskId || data.prompt_id !== taskId) return;
                        if(message.type === 'executing') numerical = false;
                        if(message.type !== 'progress' || !Number.isFinite(data.value) || !Number.isFinite(data.max) || data.max <= 0) return;
                        numerical = true;
                        const value = Math.max(0, Math.min(100, data.value / data.max * 100));
                        options.onProgress?.({value,stage:'running',label:`抠图推理：${data.value} / ${data.max}（${Math.floor(value)}%）`});
                    };
                } catch { clearTimeout(timer); resolve(); }
            });
            return await pollCutout(imageUrl, prompt, {...options, clientId,
                onTask: id => { taskId = id; },
                onProgress: state => { if(!numerical || state.stage === 'done') options.onProgress?.(state); }
            });
        } finally { socket?.close(); }
    }

    // The page has no key of its own: the user's click is the consent, and the server
    // still mints a one-shot grant bound to this job before anything leaves the machine.
    async function approveCloudUpload(result, onProgress) {
        const approved = global.confirm(
            `${result.error || '本机后端不可用'}\n\n继续会把这张原图上传到云端抠图服务（可能按张计费）。是否继续？`);
        if (!approved) throw new Error('已取消，没有上传任何图片');
        onProgress?.({ label: '已授权，正在上传并抠图…', stage: 'running' });
        await cutoutRequest('/api/image-cutout/grant', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ job_id: result.job_id, granted: true })
        });
        return pollJob(result.job_id, job => onProgress?.(job.progress || { label: '云端抠图中…', stage: 'running' }));
    }

    async function pollJob(jobId, onProgress) {
        const deadline = Date.now() + 31 * 60 * 1000;
        let job = await cutoutRequest('/api/image-cutout/job/' + encodeURIComponent(jobId));
        onProgress?.(job.progress || { label: '云端抠图中…', stage: 'running' });
        while (['processing', 'submitting', 'queued'].includes(job.status)) {
            if (Date.now() > deadline) throw new Error('抠图等待超时，再次点击可查询已有任务');
            await new Promise(resolve => setTimeout(resolve, 1500));
            job = await cutoutRequest('/api/image-cutout/job/' + encodeURIComponent(jobId));
            onProgress?.(job.progress || { label: '云端抠图中…', stage: 'running' });
        }
        if (job.status !== 'done' || !job.artifacts?.length) throw new Error(job.error || '抠图未成功，请重试');
        return { id: jobId, status: 'done', url: job.artifacts[0].url, backend: job.backend,
                 model: job.engine, attempt: job.attempt, progress: job.progress };
    }

    async function pollCutout(imageUrl, prompt, options = {}) {
        options.onProgress?.({ label: '正在读取原图并提交任务…', stage: 'submitting' });
        const submit = retry => cutoutRequest('/api/image-cutout', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: imageUrl, prompt: String(prompt).slice(0, 20000), model: options.model || 'auto', retry, client_id: options.clientId, target: String(options.target || '').slice(0, 2000) })
        });
        let result = await submit(!!options.retry);
        if (result.status === 'needs_approval') return approveCloudUpload(result, options.onProgress);
        const differs = state => !state || state.selection === 'fallback' ? false : (options.model && options.model !== 'auto' && (state.model !== options.model || (requiresTarget(options.model) && String(state.target || '').trim() !== String(options.target || '').trim())));
        // The backend caches by source image. A different model/target needs a new attempt, not that cached PNG.
        if (!options.retry && result.status === 'done' && (differs(result) || (options.model === 'auto' && result.selection === 'manual'))) {
            result = await submit(true);
            if (!result.attempt) throw new Error('工具后端尚未更新换模功能，请重启工具后端后重试');
        }
        if (result.status === 'processing' && differs(result)) throw new Error('这张图片正在使用其他模型或主体抠图，请等待当前任务完成后再切换');
        if (options.retry && !result.attempt) throw new Error('工具后端尚未更新换模功能，请重启工具后端后重试');
        if (options.model && options.model !== 'auto' && result.model !== options.model && result.selection !== 'fallback') throw new Error('后端未使用所选模型，请重启工具后端后重试');
        const deadline = Date.now() + 31 * 60 * 1000;
        options.onTask?.(result.prompt_id);
        const notify = () => options.onProgress?.(result.status === 'done' ? { value: 100, label: '抠图完成', stage: 'done' } : result.progress || { label: '正在抠图…' });
        notify();
        while (result.status === 'processing') {
            if (Date.now() > deadline) throw new Error('抠图等待超时，再次点击可查询已有任务');
            await new Promise(resolve => setTimeout(resolve, 2000));
            result = await cutoutRequest('/api/image-cutout/' + result.id);
            notify();
        }
        if (result.status !== 'done' || !result.url) throw new Error(result.error || '抠图未成功，请重试');
        if (differs(result)) throw new Error('抠图结果与所选模型或主体不一致，请重新识别');
        return result;
    }
    global.ImageCutoutClient = {
        request: cutoutRequest, run: runCutout, requiresTarget,
        runLocal: (url, options = {}) => browserFallback(url, options, new Error('ComfyUI 上传失败'))
    };
})(window);
