// Last-resort matting in the browser: server backends dead, internet still up.
// Loaded on demand by image-cutout-client.js; nothing here runs at page load.
(function (global) {
    const CDN = 'https://cdn.jsdelivr.net/npm/@imgly/background-removal@1.7.0/+esm';
    let modulePromise = null;

    function load() {
        if (!modulePromise) {
            modulePromise = import(CDN).catch(error => {
                modulePromise = null;
                throw new Error('浏览器端抠图组件加载失败（需要联网）：' + (error?.message || error));
            });
        }
        return modulePromise;
    }

    async function remove(blob, onProgress) {
        const mod = await load();
        return mod.removeBackground(blob, {
            model: 'isnet_quint8',           // ~30 MB，首次会下载并缓存
            output: { format: 'image/png' },
            progress: (key, current, total) => {
                if (!total) return;
                onProgress?.(Math.min(100, Math.round(current / total * 100)) + '%');
            }
        });
    }

    global.CutoutLocal = { remove, cdn: CDN };
})(window);
