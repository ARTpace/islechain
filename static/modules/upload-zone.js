/* 只绑定通用单图输入事件，校验、上传与预览仍由页面处理。 */
(function (global) {
    'use strict';
    function bindClear(zone, input, onClear, options = {}) {
        if (!document.getElementById('upload-clear-style')) {
            const style = document.createElement('style');
            style.id = 'upload-clear-style';
            style.textContent = '.upload-clear-host{position:relative}.upload-clear-button{position:absolute;top:8px;right:8px;z-index:5;display:flex;align-items:center;justify-content:center;width:34px;height:34px;padding:0;border:0;background:transparent;color:var(--ui-text,currentColor);cursor:pointer;transition:transform .15s,color .15s}.upload-clear-button[hidden]{display:none}.upload-clear-button svg{width:18px;height:18px;pointer-events:none}.upload-clear-button:hover{color:var(--ui-accent);transform:scale(1.1)}.upload-clear-button:active{transform:scale(.95)}.upload-clear-button:disabled{opacity:.4;cursor:wait}@media(prefers-reduced-motion:reduce){.upload-clear-button{transition:none}}';
            document.head.appendChild(style);
        }
        zone.classList.add('upload-clear-host');
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'upload-clear-button';
        button.title = '清除图片';
        button.setAttribute('aria-label', '清除图片');
        button.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m18 6-12 12M6 6l12 12"/></svg>';
        const preview = options.preview || zone.querySelector('img');
        const sync = () => {
            button.hidden = !preview?.getAttribute('src');
            button.disabled = !!options.isBusy?.();
        };
        button.addEventListener('click', event => {
            event.preventDefault(); event.stopPropagation();
            if (options.isBusy?.()) return;
            onClear();
            input.value = '';
            sync();
        });
        zone.appendChild(button);
        if (preview) new MutationObserver(sync).observe(preview, {attributes:true, attributeFilter:['src','class']});
        sync();
        return sync;
    }
    function bind(zone, input, onFile, options = {}) {
        let busy = false;
        const sync = options.onClear ? bindClear(options.clearHost || zone, input, options.onClear, {
            preview: options.preview, isBusy: () => busy || options.isBusy?.()
        }) : () => {};
        const upload = async file => {
            busy = true; sync();
            try { await onFile(file); } finally { busy = false; sync(); }
        };
        zone.addEventListener('click', () => input.click());
        zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('dragover'); });
        zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
        zone.addEventListener('drop', e => {
            e.preventDefault();
            zone.classList.remove('dragover');
            if (e.dataTransfer.files.length) upload(e.dataTransfer.files[0]);
        });
        input.addEventListener('change', e => {
            if (e.target.files.length) upload(e.target.files[0]);
        });
        document.addEventListener('paste', e => {
            const items = e.clipboardData?.items;
            if (!items) return;
            for (const item of items) {
                if (!item.type.startsWith('image/')) continue;
                const file = item.getAsFile();
                if (file) { e.preventDefault(); upload(file); return; }
            }
        });
    }
    // Single-image uploads share cancellation and stale-response protection.
    // The page retains its preview styling, status text and input state.
    function createImageUploader(options) {
        let version = 0, controller = null, reader = null;
        function cancel() {
            version++;
            controller?.abort(); reader?.abort();
            controller = reader = null;
        }
        async function upload(file) {
            if (!file.type.startsWith('image/')) {
                global.UIKit.toast('请上传图片文件', {type:'info'}); return;
            }
            cancel();
            const current = version;
            const request = controller = new AbortController();
            options.onChange(null);
            options.onStart?.();
            reader = new FileReader();
            reader.onload = event => {
                if (current !== version) return;
                options.preview.src = event.target.result;
                options.preview.classList.add('active');
            };
            reader.readAsDataURL(file);
            const body = new FormData(); body.append('files', file);
            try {
                const response = await fetch('/api/upload', {method:'POST', body, signal:request.signal});
                if (!response.ok) throw new Error('上传失败: ' + response.status);
                const data = await response.json();
                if (current !== version) return;
                const name = data.files?.[0]?.comfy_name;
                if (!name) throw new Error('上传返回空结果');
                options.onChange(name);
                options.onUploaded?.(name);
            } catch (error) {
                if (current === version && error.name !== 'AbortError') options.onError(error);
            }
        }
        upload.cancel = cancel;
        return upload;
    }
    global.UploadZone = { bind, bindClear, createImageUploader };
})(window);
